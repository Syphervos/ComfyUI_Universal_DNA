import os
import re
import json
import urllib.request
import urllib.error

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

SYSTEM_PROMPT = """You are a procedural genetics schema architect for ComfyUI.
Output ONLY valid raw JSON (no markdown fences, no commentary, no explanations).
Follow this exact structure and rules:
{
  "schema_name": "Human Readable Title",
  "base_subject": "core subject noun phrase (e.g. steampunk cyber-insect creature)",
  "style_prefix": "photorealistic concept art of a",
  "style_suffix": "dramatic rim lighting, intricate mechanical and organic textures, sharp focus, 8k resolution",
  "negative_prompt": "cartoon, anime, blurry, deformed, extra limbs, text, watermark, cropped, low quality",
  "epistasis_rules": [
    {
      "trigger_locus": "EPI",
      "trigger_genotype": "zz",
      "masks_loci": ["LOC2", "LOC3"],
      "forced_prompt": "dramatic full-body override visual state when zz triggers"
    }
  ],
  "loci": {
    "LOC1": {
      "type": "codominant",
      "linkage_group": "primary_morphology",
      "default": "AB",
      "alleles": {
        "AA": "pure trait A visual description",
        "BB": "pure trait B visual description",
        "AB": "blended codominant hybrid of trait A and trait B visual description"
      }
    },
    "LOC2": {
      "type": "mendelian",
      "linkage_group": "primary_morphology",
      "default": "Dd",
      "dominant_allele": "D",
      "dominant_label": "Short Dominant Name",
      "dominant_prompt": "concrete visual description for dominant trait",
      "recessive_label": "Short Recessive Name",
      "recessive_prompt": "concrete visual description for recessive trait"
    },
    "LOC3": {
      "type": "polygenic",
      "linkage_group": "scale_proportions",
      "min": 0.5,
      "max": 2.0,
      "decimals": 2,
      "default": "1.00",
      "tiers": [
        { "max_val": 0.85, "label": "Compact", "prompt": "compact miniature proportions, dense low-profile build" },
        { "max_val": 1.40, "label": "Standard", "prompt": "balanced standard anatomical proportions" },
        { "max_val": 2.00, "label": "Colossal", "prompt": "towering massive hulking frame, heavy broad build" }
      ]
    },
    "LOC4": {
      "type": "lookup",
      "default": "none",
      "options": {
        "none": "",
        "opt_one": "concrete visual accessory or mutation 1",
        "opt_two": "concrete visual accessory or mutation 2",
        "opt_three": "concrete visual accessory or mutation 3"
      }
    }
  }
}

Strict Rules:
1. Create the exact number of loci requested by the user using 3-to-4 uppercase letter codes (e.g., WNG, SHL, CORE, SCL, MUT).
2. Include at least one 'codominant' locus (with AA, BB, and AB hybrid blend), one 'mendelian' locus, one 'polygenic' locus (with min, max, decimals, default, and 3 ascending tiers), and one 'lookup' locus with a "none": "" option.
3. Assign a shared "linkage_group" string to anatomically or structurally related loci so they co-inherit coherently.
4. Make every prompt string strictly concrete, physical, and visual—never abstract.
5. Ensure 'masks_loci' in 'epistasis_rules' only references real locus codes defined in 'loci'."""


def sanitize_filename(name: str) -> str:
    base = re.sub(r"\.json$", "", name.strip(), flags=re.IGNORECASE)
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", base.lower()).strip("_")
    if not clean:
        clean = "custom_theme"
    return f"{clean}.json"


def extract_json_object(raw_text: str) -> dict:
    # Strip <think>...</think> or <thought>...</thought> blocks if reasoning/thinking is enabled
    cleaned = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", raw_text, flags=re.DOTALL | re.IGNORECASE).strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"LLM response truncated or missing a valid JSON object:\n{cleaned[:1000]}")

    return json.loads(cleaned[start:end + 1])


def build_starter_dna(schema: dict) -> str:
    segments = []
    for locus, cfg in schema.get("loci", {}).items():
        default_val = str(cfg.get("default", "")).strip()
        if not default_val:
            t = cfg.get("type", "mendelian")
            if t == "polygenic":
                min_v = float(cfg.get("min", 0.0))
                max_v = float(cfg.get("max", 100.0))
                decimals = int(cfg.get("decimals", 2))
                mid = (min_v + max_v) / 2.0
                default_val = f"{mid:.{decimals}f}" if decimals > 0 else str(int(round(mid)))
            elif t == "codominant":
                keys = list(cfg.get("alleles", {}).keys())
                default_val = keys[-1] if keys else "AA"
            elif t == "mendelian":
                dom = cfg.get("dominant_allele", "A")
                default_val = f"{dom}{dom.lower()}"
            elif t == "lookup":
                opts = list(cfg.get("options", {}).keys())
                default_val = opts[0] if opts else "none"
        segments.append(f"{locus}:{default_val}")
    return "|".join(segments)


def normalize_api_url(url: str) -> str:
    u = url.strip().rstrip("/")
    if not u.endswith("/chat/completions"):
        if u.endswith("/v1"):
            u += "/chat/completions"
        else:
            u += "/v1/chat/completions"
    return u

def _build_card_metadata(schema_name: str, base_subject: str) -> tuple[dict, dict]:
    """Generates domain-matched 'card_naming' and 'card_lore' pools for newly built schemas."""
    subj = (schema_name + " " + base_subject).lower()

    if any(k in subj for k in ("weapon", "sword", "blade", "axe", "hammer", "bow", "staff", "dagger", "spear", "rifle", "cannon")):
        naming = {
            "joiner": "",
            "prefixes": ["Ash", "Cinder", "Frost", "Void", "Solar", "Iron", "Blood", "Storm", "Star", "Dread", "Gilded", "Obsidian", "Rift", "Oath", "Runic", "Chrono"],
            "roots": ["cleaver", "fang", "reaver", "edge", "brand", "spite", "breaker", "talon", "shard", "bane", "mourne", "spire", "thorn", "rend", "weaver", "forged"],
            "epithets": {
                "COMMON": ["of the Guard", "of Iron", "of the Foundry", "of Sparks"],
                "UNCOMMON": ["of Ruin", "of the Vanguard", "of Ember", "of Storms"],
                "RARE": ["of the Eclipse", "of Sovereign Wrath", "of the Abyss", "of Starfire"],
                "MYTHIC": ["World-Sunderer", "Cataclysm Reliquary", "Crown of Ash", "Astral Sovereign"],
            },
        }
        lore = {
            "templates": [
                "Tempered with {t1}, {title} leaves trails of {t2} with every decisive strike.",
                "Wielders of {title} swear its {t1} thirsts for battle, blazing with {t2}.",
                "Crafted from {t1} and bound by {t2}, few shields survive a single blow.",
                "Legends record that {title} sang of {t2} long before its {t1} ever tasted steel.",
            ]
        }
        return naming, lore

    if any(k in subj for k in ("plant", "flora", "tree", "flower", "botanical", "fungus", "mushroom", "vine", "herb")):
        naming = {
            "joiner": "",
            "prefixes": ["Gloom", "Sun", "Frost", "Briar", "Mire", "Spore", "Thorn", "Moon", "Nectar", "Amber", "Mist", "Silver", "Blight", "Velvet", "Viper", "Dawn"],
            "roots": ["bloom", "root", "fern", "cap", "vine", "frond", "lotus", "thistle", "moss", "orchid", "briar", "shade", "blossom", "reed", "stalk", "crown"],
            "epithets": {
                "COMMON": ["Sprout", "Wildling", "Creeping Flora", "Canopy Herb"],
                "UNCOMMON": ["Briar", "Night-Bloomer", "Spore-Weaver", "Deepwood Specimen"],
                "RARE": ["Elder Bloom", "Venom-Heart", "Starlight Canopy", "Ancient Flora"],
                "MYTHIC": ["World-Root", "Primordial Bloom", "Astral Parasite", "Sovereign Flora"],
            },
        }
        lore = {
            "templates": [
                "Rooted in shadowed soil, {title} unfurls {t1} and releases drifting {t2} at dusk.",
                "Herbalists risk everything to harvest {title}, drawn by its {t1} and potent {t2}.",
                "Thriving where lesser flora wither, {title} weaves {t1} into living {t2}.",
                "Beneath the canopy, {title} pulses softly with {t2} along its {t1}.",
            ]
        }
        return naming, lore

    if any(k in subj for k in ("relic", "artifact", "talisman", "orb", "crown", "scroll", "idol", "totem", "monolith", "orrery", "chest", "potion", "ring")):
        naming = {
            "joiner": " ",
            "prefixes": ["Astral", "Eldritch", "Solar", "Void", "Jade", "Obsidian", "Runic", "Gilded", "Chrono", "Aether", "Cinder", "Starlight", "Ancient", "Sovereign", "Ocular", "Arcane"],
            "roots": ["Orrery", "Monolith", "Reliquary", "Crown", "Diadem", "Obelisk", "Codex", "Astrolabe", "Censer", "Idol", "Beacon", "Prism", "Chalice", "Sigil", "Altar", "Scepter"],
            "epithets": {
                "COMMON": ["of the Sanctuary", "of Whispered Stone", "of the Archive", "of Brass"],
                "UNCOMMON": ["of the Watchers", "of Emerald Resonance", "of the Outer Gate", "of Starlight"],
                "RARE": ["of the Astral Conclave", "of Unbroken Wards", "of the Abyssal Rift", "of Eternity"],
                "MYTHIC": ["Heart of the Cosmos", "Sovereign World-Engine", "Crown of First Light", "Apex Reliquary"],
            },
        }
        lore = {
            "templates": [
                "Forged around {t1}, {title} hums with {t2} whenever starlight strikes its seals.",
                "Archivists speak in hushed tones of {title}, whose {t1} still echoes with {t2}.",
                "Bound in {t2}, this relic channels {t1}—a silent witness to forgotten epochs.",
                "No lock holds forever once {title} awakens its {t1} and {t2}.",
            ]
        }
        return naming, lore

    if any(k in subj for k in ("vehicle", "mech", "ship", "airship", "walker", "tank", "craft", "rover", "armor", "suit")):
        naming = {
            "joiner": " ",
            "prefixes": ["Vanguard", "Aegis", "Titan", "Valkyrie", "Ironclad", "Aether", "Tempest", "Bastion", "Goliath", "Apex", "Solaris", "Dreadnought", "Helios", "Obsidian", "Strider", "mk-IV"],
            "roots": ["Frame", "Chassis", "Juggernaut", "Interceptor", "Colossus", "Sentinel", "Bulwark", "Cruiser", "Dreadnought", "Valkyrie", "Warden", "Harbinger"],
            "epithets": {
                "COMMON": ["Pattern-I", "Line Unit", "Foundry Issue", "Recon Spec"],
                "UNCOMMON": ["Siege Spec", "Vanguard Refit", "Heavy Escort", "Storm Frame"],
                "RARE": ["Command Prototype", "Aether-Core Edition", "Eclipse Pattern", "Sovereign Rig"],
                "MYTHIC": ["Omega Cataclysm", "World-Breaker Prime", "Astral Leviathan", "Apex Prototype"],
            },
        }
        lore = {
            "templates": [
                "Engineered around {t1}, {title} vents {t2} across the proving grounds at full throttle.",
                "Field mechanics revere {title} for pairing {t1} with battle-tested {t2}.",
                "Built to endure siege fire, {title} anchors its {t1} with reinforced {t2}.",
                "Telemetry logs confirm {title} peaks in output when {t1} synchronizes with {t2}.",
            ]
        }
        return naming, lore

    naming = {
        "prefixes": ["Vyr", "Kael", "Drak", "Morg", "Zeph", "Thal", "Kor", "Nyx", "Mal", "Vor", "Skar", "Aeth", "Brim", "Grim", "Syl", "Xar"],
        "mids": ["a", "o", "u", "ae", "or", "an", "ul", "ith", "ar", "en", "os", "ir"],
        "suffixes": ["thor", "vash", "dris", "gorn", "rax", "mourn", "fang", "scale", "krag", "vok", "zhar", "lith", "drax", "wyn", "nak", "ros"],
        "epithets": {
            "COMMON": ["Hatchling", "Stalker", "Prowler", "Lurker"],
            "UNCOMMON": ["Ravager", "Scale-Fiend", "Dread-Hunter", "Iron-Hide"],
            "RARE": ["Apex Predator", "Abyssal Lord", "Cinder-Tyrant", "Storm-Drake"],
            "MYTHIC": ["Cataclysm Wyrm", "Primordial Sovereign", "World-Eater", "Astral Behemoth"],
        },
    }
    lore = {
        "templates": [
            "Stalking the borderlands with {t1}, {title} marks its territory through {t2}.",
            "Trackers rarely glimpse {title} before its {t1} and {t2} emerge from the gloom.",
            "Bred through harsh generations, {title} pairs {t1} with an untamed aura of {t2}.",
            "Even apex predators yield ground when {title} flares its {t1} and {t2}.",
        ]
    }
    return naming, lore

class DNASchemaBuilder:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "schema_filename": ("STRING", {
                    "multiline": False,
                    "default": "cyber_insects.json"
                }),
                "theme_description": ("STRING", {
                    "multiline": True,
                    "default": "Steampunk cyber-insects with brass clockwork carapaces, glowing neon plasma wings, and alchemical acid stingers"
                }),
                "num_loci": ("INT", {
                    "default": 5,
                    "min": 3,
                    "max": 10
                }),
                "asset_framing": (["Character / Creature Portrait", "Isolated 3D Asset (TRELLIS.2)"],),
                "api_url": ("STRING", {
                    "multiline": False,
                    "default": "http://127.0.0.1:1234"
                }),
                "model_name": ("STRING", {
                    "multiline": False,
                    "default": "google/gemma-4-12b-qat"
                }),
                "temperature": ("FLOAT", {
                    "default": 0.4,
                    "min": 0.0,
                    "max": 1.5,
                    "step": 0.05
                }),
                "seed": ("INT", {
                    "default": 42,
                    "min": 0,
                    "max": 2147483647
                }),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("saved_schema_file", "starter_dna", "generated_json_preview")
    FUNCTION = "build_schema"
    CATEGORY = "ProceduralDNA"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("NaN")

    def build_schema(self, schema_filename, theme_description, num_loci, asset_framing, api_url, model_name, temperature, seed):
        if not os.path.exists(SCHEMA_DIR):
            os.makedirs(SCHEMA_DIR)

        endpoint = normalize_api_url(api_url)

        framing_instruction = (
            "Frame style_prefix and style_suffix for a single isolated 3D game asset on a solid neutral light-gray background with even studio lighting and no ground/base."
            if "3D" in asset_framing
            else "Frame style_prefix and style_suffix for photorealistic dark-fantasy/sci-fi concept art with dramatic rim lighting and atmospheric depth."
        )

        combined_prompt = (
            f"{SYSTEM_PROMPT}\n\n"
            f"--- TASK ---\n"
            f"Create a procedural DNA JSON schema for this theme: {theme_description.strip()}\n"
            f"Number of gene loci required: {num_loci}\n"
            f"{framing_instruction}"
        )

        payload = {
            "model": model_name,
            "messages": [
                {"role": "user", "content": combined_prompt}
            ],
            "temperature": temperature,
            "max_tokens": 16384,
            "seed": seed,
            "stream": False
        }

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )

        try:
            with urllib.request.urlopen(req, timeout=240) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            return ("ERROR", "", f"HTTP {e.code} from {endpoint}:\n{body}")
        except urllib.error.URLError as e:
            return ("ERROR", "", f"Connection Error to {endpoint}: {e}")
        except Exception as e:
            return ("ERROR", "", f"Request Failed ({endpoint}): {e}")

        try:
            raw_content = resp_data["choices"][0]["message"]["content"]
            schema_obj = extract_json_object(raw_content)

            if "loci" not in schema_obj or not isinstance(schema_obj["loci"], dict) or not schema_obj["loci"]:
                raise ValueError("Generated JSON is missing a valid 'loci' dictionary.")

            # Populate domain-matched card_naming and card_lore if the LLM didn't already include them
            s_name = str(schema_obj.get("schema_name", theme_description))
            s_subj = str(schema_obj.get("base_subject", theme_description))
            default_naming, default_lore = _build_card_metadata(s_name, s_subj)
            if "card_naming" not in schema_obj or not isinstance(schema_obj["card_naming"], dict):
                schema_obj["card_naming"] = default_naming
            if "card_lore" not in schema_obj or not isinstance(schema_obj["card_lore"], dict):
                schema_obj["card_lore"] = default_lore

            safe_name = sanitize_filename(schema_filename)
            out_path = os.path.join(SCHEMA_DIR, safe_name)
            formatted_json = json.dumps(schema_obj, indent=2, ensure_ascii=False)

            with open(out_path, "w", encoding="utf-8") as f:
                f.write(formatted_json)

            starter_dna = build_starter_dna(schema_obj)
            return (safe_name, starter_dna, formatted_json)

        except Exception as e:
            return ("ERROR", "", f"Schema Parse/Validation Failed: {e}\n\nRaw LLM Output:\n{json.dumps(resp_data, indent=2)}")
