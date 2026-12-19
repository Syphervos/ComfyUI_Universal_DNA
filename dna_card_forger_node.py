import os
import re
import json
import math
import hashlib
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

def get_available_schemas():
    if not os.path.exists(SCHEMA_DIR):
        os.makedirs(SCHEMA_DIR)
    files = sorted([f for f in os.listdir(SCHEMA_DIR) if f.endswith(".json")])
    return files if files else ["none_found.json"]

def _load_font(size: int, bold: bool = False, italic: bool = False):
    candidates = []
    if bold and italic:
        candidates += ["georgiaz.ttf", "timesbi.ttf", "arialbi.ttf", "DejaVuSerif-BoldItalic.ttf"]
    elif bold:
        candidates += ["georgiab.ttf", "timesbd.ttf", "arialbd.ttf", "DejaVuSerif-Bold.ttf", "DejaVuSans-Bold.ttf"]
    elif italic:
        candidates += ["georgiai.ttf", "timesi.ttf", "ariali.ttf", "DejaVuSerif-Italic.ttf"]
    else:
        candidates += ["georgia.ttf", "times.ttf", "arial.ttf", "DejaVuSerif.ttf", "DejaVuSans.ttf"]

    win_fonts = os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")
    linux_fonts = "/usr/share/fonts/truetype/dejavu"

    for name in candidates:
        for folder in (win_fonts, linux_fonts, "."):
            path = os.path.join(folder, name)
            if os.path.exists(path):
                try:
                    return ImageFont.truetype(path, size)
                except Exception:
                    pass
    return ImageFont.load_default()

def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int):
    lines = []
    for paragraph in text.split("\n"):
        words = paragraph.split(" ")
        if not words:
            lines.append("")
            continue
        current = words[0]
        for w in words[1:]:
            test = current + " " + w
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = test
            else:
                lines.append(current)
                current = w
        lines.append(current)
    return lines

def _parse_dna_genes(active_dna: str) -> dict:
    genes = {}
    segments = re.split(r'\|(?=(?:[^"]*"[^"]*")*[^"]*$)', active_dna.strip())
    for seg in segments:
        if ":" not in seg:
            continue
        locus, raw = seg.split(":", 1)
        locus = locus.strip()
        raw = raw.strip()
        locked = raw.endswith("!")
        if locked:
            raw = raw[:-1].strip()
        override = None
        if raw.startswith("~"):
            txt = raw[1:].strip()
            if len(txt) >= 2 and txt.startswith('"') and txt.endswith('"'):
                txt = txt[1:-1]
            override = txt
        genes[locus] = {"value": raw, "locked": locked, "override": override}
    return genes

def _truncate_words(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0].rstrip(",;:")
    return (cut if cut else text[:max_chars]) + "…"

def _derive_card_stats(schema: dict, active_dna: str):
    """Deterministically derives original TCG/TTRPG stats, rarity, and trait summary from DNA."""
    gene_map = _parse_dna_genes(active_dna)
    loci = schema.get("loci", {})

    poly_ratios = []
    trait_bullets = []
    epistasis_active = []

    for rule in schema.get("epistasis_rules", []):
        trig = rule.get("trigger_locus", "")
        entry = gene_map.get(trig)
        if entry and entry["value"] == rule.get("trigger_genotype"):
            epistasis_active.append(rule.get("forced_prompt", "Awakened Anomaly"))

    for locus, cfg in loci.items():
        entry = gene_map.get(locus)
        val = entry["value"] if entry else str(cfg.get("default", ""))
        t = cfg.get("type", "mendelian")

        if entry and entry["override"] is not None and entry["override"].strip():
            trait_bullets.append(f"• {locus}: {_truncate_words(entry['override'], 74)}")
            poly_ratios.append(0.75)
            continue

        if t == "polygenic":
            min_v = float(cfg.get("min", 0.0))
            max_v = float(cfg.get("max", 100.0))
            try:
                num = float(val)
            except Exception:
                num = (min_v + max_v) / 2.0
            ratio = max(0.0, min(1.0, (num - min_v) / max(1e-6, (max_v - min_v))))
            poly_ratios.append(ratio)

            tiers = sorted(cfg.get("tiers", []), key=lambda x: float(x.get("max_val", max_v)))
            tier_label = str(val)
            for tier in tiers:
                if num <= float(tier.get("max_val", max_v)):
                    tier_label = tier.get("label", tier_label)
                    break
            trait_bullets.append(f"• {locus} ({val}): {tier_label}")

        elif t == "mendelian":
            dom = cfg.get("dominant_allele", "A")
            is_dom = dom in val
            lbl = cfg.get("dominant_label", "Dominant") if is_dom else cfg.get("recessive_label", "Recessive")
            trait_bullets.append(f"• {locus} [{val}]: {lbl}")
            poly_ratios.append(0.65 if is_dom else 0.45)

        elif t == "codominant":
            alleles = cfg.get("alleles", {})
            desc = alleles.get(val) or alleles.get(val[::-1], val)
            short = _truncate_words(desc.split(",")[0], 62)
            trait_bullets.append(f"• {locus} [{val}]: {short}")
            poly_ratios.append(0.6)

        elif t == "lookup":
            options = cfg.get("options", {})
            desc = options.get(val, val)
            short = _truncate_words(desc.split(",")[0], 62)
            trait_bullets.append(f"• {locus}: {short}")
            poly_ratios.append(0.55)

    avg_power = sum(poly_ratios) / len(poly_ratios) if poly_ratios else 0.5
    digest = hashlib.sha256(active_dna.encode("utf-8")).digest()
    jitter = (digest[0] / 255.0) * 0.18 - 0.09
    score = max(0.05, min(1.0, avg_power + jitter + (0.22 if epistasis_active else 0.0)))

    if epistasis_active or score >= 0.84:
        rarity = "MYTHIC"
    elif score >= 0.66:
        rarity = "RARE"
    elif score >= 0.44:
        rarity = "UNCOMMON"
    else:
        rarity = "COMMON"

    aether_cost = max(1, min(10, int(round(1 + score * 8))))
    power = max(1, int(round(1 + score * 9 + (digest[1] % 3))))
    defense = max(1, int(round(1 + (1.0 - abs(score - 0.65)) * 8 + (digest[2] % 3))))

    might = max(1, min(20, int(round(6 + score * 12 + (digest[3] % 3) - 1))))
    agility = max(1, min(20, int(round(16 - score * 6 + (digest[4] % 4)))))
    arcana = max(1, min(20, int(round(6 + score * 11 + (digest[5] % 4)))))
    guard = max(8, min(22, int(round(10 + score * 9 + (digest[6] % 3)))))
    vitality = max(8, int(round(12 + score * 65 + (digest[7] % 12))))

    return {
        "rarity": rarity,
        "aether_cost": aether_cost,
        "power": power,
        "defense": defense,
        "might": might,
        "agility": agility,
        "arcana": arcana,
        "guard": guard,
        "vitality": vitality,
        "traits": trait_bullets[:5],
        "epistasis": epistasis_active,
    }

_ABILITY_POOLS = {
    "relic": [
        ("Aether Conduit", "Your spells and relic activations cost 1 less Aether (min. 1)."),
        ("Aegis Ward", "Negate the first {v1} arcane or elemental damage dealt to you each round."),
        ("Astral Scry", "On activation: Reveal the top {v2} cards of your deck; draw 1."),
        ("Harmonic Pulse", "End of turn: Restore {v1} Vitality to your lowest-health ally."),
        ("Sealing Bind", "Exhaust: Lock target enemy ability or artifact until your next turn."),
        ("Leyline Surge", "Gain +{v1} Arcana while your Vitality is above 50%."),
    ],
    "weapon": [
        ("Sunder Armor", "Attacks reduce target's Guard by {v2} until end of combat."),
        ("Cleave", "Deals {v1} splash damage to adjacent foes on a successful hit."),
        ("Runic Edge", "Ignores {v1} points of physical armor and barrier mitigation."),
        ("Soul Siphon", "On takedown: Restore {v1} Vitality and gain +1 Aether."),
        ("Riposte", "Once per turn, counter-strike melee attackers for {v1} damage."),
        ("Overcharge", "Pay 2 Aether: Double this weapon's Power for one strike."),
    ],
    "plant": [
        ("Spore Cloud", "On entry: Inflict Blind (-{v2} Agility) on all enemies for 1 turn."),
        ("Toxic Sap", "Attackers suffer {v2} poison damage at the start of their turn."),
        ("Soothing Nectar", "Consume: Cure all ailments and restore {v1} Vitality."),
        ("Entangling Roots", "Target foe cannot move or dodge on its next turn."),
        ("Photosynthesis", "At dawn or in light zones, regenerate {v1} Vitality per turn."),
        ("Wild Overgrowth", "Summon two 1/1 Briar Sprouts with Guard."),
    ],
    "creature": [
        ("Vanguard", "First strike in combat; gains +{v2} Power when charging."),
        ("Iron Carapace", "Reduces all incoming physical damage by {v2} (min. 1)."),
        ("Apex Hunt", "Deals +{v1} bonus damage against wounded targets."),
        ("Aether Breath", "Ranged action: Deal {v1} elemental damage to up to 2 targets."),
        ("Regenerate", "At the end of your turn, restore {v1} Vitality."),
        ("Intimidate", "On entry: Enemies within range suffer -{v2} Might for 1 turn."),
    ],
}

def _derive_game_abilities(schema: dict, active_dna: str, stats: dict) -> list[str]:
    """Generates concrete, playable TCG/TTRPG rules text derived deterministically from DNA loci."""
    gene_map = _parse_dna_genes(active_dna)
    loci = schema.get("loci", {})
    subj = (schema.get("base_subject", "") + " " + schema.get("schema_name", "")).lower()

    if any(k in subj for k in ("weapon", "sword", "blade", "axe", "hammer", "bow", "staff", "dagger", "spear")):
        domain = "weapon"
    elif any(k in subj for k in ("plant", "flora", "tree", "flower", "botanical", "fungus", "mushroom")):
        domain = "plant"
    elif any(k in subj for k in ("relic", "artifact", "talisman", "orb", "crown", "scroll", "idol", "totem", "monolith", "orrery")):
        domain = "relic"
    else:
        domain = "creature"

    pool = _ABILITY_POOLS[domain]
    digest = hashlib.sha256((active_dna + "::rules").encode("utf-8")).digest()

    v1 = max(2, stats["power"] // 2 + 1)
    v2 = max(1, stats["aether_cost"] // 2)

    abilities = []
    used_indices = set()

    for idx, (locus, cfg) in enumerate(loci.items()):
        if len(abilities) >= 3:
            break
        entry = gene_map.get(locus)
        val = entry["value"] if entry else str(cfg.get("default", ""))
        if not val or val.lower() == "none":
            continue

        pick = (digest[idx % len(digest)] + len(val)) % len(pool)
        while pick in used_indices and len(used_indices) < len(pool):
            pick = (pick + 1) % len(pool)
        used_indices.add(pick)

        kw, desc_tmpl = pool[pick]
        rule_text = desc_tmpl.format(v1=v1, v2=v2)
        abilities.append(f"• {kw}: {rule_text}")

    if not abilities:
        kw, desc_tmpl = pool[digest[0] % len(pool)]
        abilities.append(f"• {kw}: {desc_tmpl.format(v1=v1, v2=v2)}")

    return abilities


def _derive_aether_resource_data(affinity_theme: str, active_dna: str, stats: dict):
    """Generates affinity-matched titles, rules, yield, and lore for Aether Resource Cards."""
    affinity_short = affinity_theme.split("(")[0].strip()
    digest = hashlib.sha256((active_dna + "::aether::" + affinity_short).encode("utf-8")).digest()
    is_high_tier = stats.get("rarity") in ("RARE", "MYTHIC")
    aether_yield = 2 if is_high_tier else 1

    resource_banks = {
        "Ember": {
            "titles": ["Crimson Hearth-Conduit", "Cinder Leyline", "Molten Prism Well", "Solar Forge Spire"],
            "bonus": "Forge Surge: Exhaust — Target Weapon or Ember card gains +2 Power until end of turn.",
            "lore": "Deep beneath volcanic fissures, molten veins channel raw Ember Aether into waiting hands.",
        },
        "Tide": {
            "titles": ["Sapphire Tide-Well", "Abyssal Current", "Glacial Ley-Spring", "Moonlit Reservoir"],
            "bonus": "Tidal Clarity: Exhaust — Scry 1 card from the top of your deck.",
            "lore": "Where subterranean seas meet starlight, liquid Aether gathers in tranquil, endless currents.",
        },
        "Verdant": {
            "titles": ["Verdant Heart-Root", "Emerald Canopy Well", "Living Spore-Conduit", "Wildwood Leyline"],
            "bonus": "Vital Bloom: Exhaust — Restore 2 Vitality to yourself or an allied creature.",
            "lore": "Ancient roots drink directly from the world's ley-veins, blooming with concentrated life Aether.",
        },
        "Aether": {
            "titles": ["Starlight Nexus", "Astral Rift-Conduit", "Void-Crystal Spire", "Celestial Leyline"],
            "bonus": "Astral Resonance: Your first Relic or Arcane ability each turn costs 1 less Aether.",
            "lore": "Suspended between waking worlds, crystalline rifts hum with pure, unshaped starlight.",
        },
        "Obsidian": {
            "titles": ["Obsidian Dynamo", "Iron-Vein Capacitor", "Subterranean Monolith", "Umbral Ley-Core"],
            "bonus": "Bastion Charge: Exhaust — Target ally gains +2 Guard until your next turn.",
            "lore": "Carved from dense volcanic glass, these ancient pylons store centuries of geomagnetic force.",
        },
        "Relic": {
            "titles": ["Clockwork Ley-Capacitor", "Brass Aether-Orrery", "Sanctum Mana-Font", "Arcane Accumulator"],
            "bonus": "Clockwork Efficiency: Exhaust — Refresh 1 exhausted Relic or Gear card.",
            "lore": "Intricate brass gyroscopes harvest ambient magic from the air, storing it in pressurized vials.",
        },
    }

    bank = resource_banks.get(affinity_short, resource_banks["Aether"])
    title = bank["titles"][digest[0] % len(bank["titles"])]
    subtitle = f"Aether Conduit • {affinity_short}"

    if aether_yield == 2:
        rules = [
            f"• Channel Aether: Exhaust this card to add +2 {affinity_short} Aether to your pool.",
            f"• {bank['bonus']}",
            "• Conduit Limit: You may play 1 Aether Resource Card per turn.",
        ]
    else:
        rules = [
            f"• Channel Aether: Exhaust this card to add +1 {affinity_short} Aether to your pool.",
            f"• {bank['bonus']}",
            "• Conduit Limit: You may play 1 Aether Resource Card per turn.",
        ]

    return title, subtitle, rules, bank["lore"], aether_yield


PALETTES = {
    "Ember (Crimson / Gold)": {"outer": (34, 14, 16), "frame": (158, 42, 34), "trim": (228, 178, 78), "panel": (246, 236, 224), "ink": (34, 22, 20), "accent": (176, 46, 36)},
    "Tide (Sapphire / Silver)": {"outer": (14, 24, 38), "frame": (34, 88, 148), "trim": (182, 208, 232), "panel": (232, 240, 248), "ink": (18, 28, 42), "accent": (36, 104, 172)},
    "Verdant (Emerald / Bronze)": {"outer": (16, 28, 20), "frame": (42, 112, 68), "trim": (204, 166, 94), "panel": (236, 244, 234), "ink": (20, 34, 24), "accent": (46, 124, 74)},
    "Aether (Violet / Starlight)": {"outer": (24, 16, 36), "frame": (98, 56, 152), "trim": (216, 192, 244), "panel": (242, 236, 248), "ink": (28, 18, 42), "accent": (118, 68, 178)},
    "Obsidian (Iron / Amber)": {"outer": (18, 19, 22), "frame": (64, 68, 76), "trim": (214, 154, 58), "panel": (238, 236, 232), "ink": (24, 24, 28), "accent": (186, 124, 36)},
    "Relic (Antique Parchment)": {"outer": (36, 26, 18), "frame": (132, 96, 56), "trim": (224, 196, 136), "panel": (245, 238, 220), "ink": (38, 28, 18), "accent": (146, 98, 44)},
}

RARITY_COLORS = {
    "COMMON": (120, 128, 138),
    "UNCOMMON": (66, 158, 112),
    "RARE": (218, 168, 52),
    "MYTHIC": (224, 82, 54),
}

_NAME_BANKS = {
    "weapon": {
        "prefixes": ["Ash", "Cinder", "Frost", "Void", "Solar", "Iron", "Blood", "Storm", "Star", "Dread", "Gilded", "Obsidian", "Rift", "Oath", "Runic", "Wyrm"],
        "roots": ["cleaver", "fang", "reaver", "edge", "brand", "spite", "breaker", "talon", "shard", "bane", "mourne", "spire", "thorn", "rend", "weaver", "forged"],
        "epithets": {
            "COMMON": ["of the Guard", "of Iron", "of the Foundry", "of Sparks"],
            "UNCOMMON": ["of Ruin", "of the Vanguard", "of Ember", "of Storms"],
            "RARE": ["of the Eclipse", "of Sovereign Wrath", "of the Abyss", "of Starfire"],
            "MYTHIC": ["World-Sunderer", "Cataclysm Reliquary", "Crown of Ash", "Astral Sovereign"],
        },
    },
    "plant": {
        "prefixes": ["Gloom", "Sun", "Frost", "Briar", "Mire", "Spore", "Thorn", "Moon", "Nectar", "Amber", "Mist", "Silver", "Blight", "Velvet", "Viper", "Dawn"],
        "roots": ["bloom", "root", "fern", "cap", "vine", "frond", "lotus", "thistle", "moss", "orchid", "briar", "shade", "blossom", "reed", "stalk", "crown"],
        "epithets": {
            "COMMON": ["Sprout", "Wildling", "Creeping Flora", "Canopy Herb"],
            "UNCOMMON": ["Briar", "Night-Bloomer", "Spore-Weaver", "Deepwood Specimen"],
            "RARE": ["Elder Bloom", "Venom-Heart", "Starlight Canopy", "Ancient Flora"],
            "MYTHIC": ["World-Root", "Primordial Bloom", "Astral Parasite", "Sovereign Flora"],
        },
    },
    "creature": {
        "prefixes": ["Vyr", "Kael", "Drak", "Morg", "Zeph", "Thal", "Kor", "Nyx", "Mal", "Vor", "Skar", "Aeth", "Brim", "Grim", "Syl", "Xar"],
        "mids": ["a", "o", "u", "ae", "or", "an", "ul", "ith", "ar", "en", "os", "ir"],
        "suffixes": ["thor", "vash", "dris", "gorn", "rax", "mourn", "fang", "scale", "krag", "vok", "zhar", "lith", "drax", "wyn", "nak", "ros"],
        "epithets": {
            "COMMON": ["Hatchling", "Stalker", "Prowler", "Lurker"],
            "UNCOMMON": ["Ravager", "Scale-Fiend", "Dread-Hunter", "Iron-Hide"],
            "RARE": ["Apex Predator", "Abyssal Lord", "Cinder-Tyrant", "Storm-Drake"],
            "MYTHIC": ["Cataclysm Wyrm", "Primordial Sovereign", "World-Eater", "Astral Behemoth"],
        },
    },
    "relic": {
        "prefixes": ["Astral", "Eldritch", "Solar", "Void", "Jade", "Obsidian", "Runic", "Gilded", "Chrono", "Aether", "Cinder", "Starlight", "Ancient", "Sovereign", "Ocular", "Arcane"],
        "roots": ["Orrery", "Monolith", "Reliquary", "Crown", "Diadem", "Obelisk", "Codex", "Astrolabe", "Censer", "Idol", "Beacon", "Prism", "Chalice", "Sigil", "Altar", "Scepter"],
        "epithets": {
            "COMMON": ["of the Sanctuary", "of Whispered Stone", "of the Archive", "of Brass"],
            "UNCOMMON": ["of the Watchers", "of Emerald Resonance", "of the Outer Gate", "of Starlight"],
            "RARE": ["of the Astral Conclave", "of Unbroken Wards", "of the Abyssal Rift", "of Eternity"],
            "MYTHIC": ["Heart of the Cosmos", "Sovereign World-Engine", "Crown of First Light", "Apex Reliquary"],
        },
    },
}

_LORE_TEMPLATES = {
    "relic": [
        "Forged around {t1}, {title} hums with {t2} whenever starlight strikes its seals.",
        "Archivists speak in hushed tones of {title}, whose {t1} still echoes with {t2}.",
        "Bound in {t2}, this relic channels {t1}—a silent witness to forgotten epochs.",
        "No lock holds forever once {title} awakens its {t1} and {t2}.",
    ],
    "weapon": [
        "Tempered with {t1}, {title} leaves trails of {t2} with every decisive strike.",
        "Wielders of {title} swear its {t1} thirsts for battle, blazing with {t2}.",
        "Crafted from {t1} and bound by {t2}, few shields survive a single blow.",
        "Legends record that {title} sang of {t2} long before its {t1} ever tasted steel.",
    ],
    "plant": [
        "Rooted in shadowed soil, {title} unfurls {t1} and releases drifting {t2} at dusk.",
        "Herbalists risk everything to harvest {title}, drawn by its {t1} and potent {t2}.",
        "Thriving where lesser flora wither, {title} weaves {t1} into living {t2}.",
        "Beneath the canopy, {title} pulses softly with {t2} along its {t1}.",
    ],
    "creature": [
        "Stalking the borderlands with {t1}, {title} marks its territory through {t2}.",
        "Trackers rarely glimpse {title} before its {t1} and {t2} emerge from the gloom.",
        "Bred through harsh generations, {title} pairs {t1} with an untamed aura of {t2}.",
        "Even apex predators yield ground when {title} flares its {t1} and {t2}.",
    ],
}

_DANGLING_TAILS = (
    "fitted with", "lined with", "covered in", "glowing with", "infused with",
    "crowned with", "edged with", "wrapped in", "forged from", "made of",
    "featuring", "with", "and", "or", "in", "on", "of", "for", "from", "by",
    "to", "as", "a", "an", "the", "its", "their", "thick", "thin", "heavy",
    "light", "large", "small", "twin", "dual", "glowing", "burning", "ancient",
    "vertical", "horizontal", "articulated",
)

def _clean_trait_phrase(bullet: str) -> str:
    txt = re.sub(r"^•\s*[A-Za-z0-9_]+\s*(?:\[[^\]]+\]|\([^)]+\))?\s*:\s*", "", bullet).strip()
    was_truncated = txt.endswith("…") or txt.endswith("...")
    txt = txt.rstrip("….,;: ")

    if was_truncated:
        words = txt.split()
        while len(words) > 3:
            tail_two = " ".join(words[-2:]).lower()
            tail_one = words[-1].lower().rstrip(",;:")
            if tail_two in _DANGLING_TAILS:
                words = words[:-2]
            elif tail_one in _DANGLING_TAILS:
                words = words[:-1]
            else:
                break
        txt = " ".join(words).rstrip(",;: ")

    if txt:
        txt = txt[0].lower() + txt[1:]
    return txt

def _pick_non_colliding_epithet(ep_list: list[str], base_word: str, seed_byte: int) -> str:
    """Prevents redundant names like 'Stormforged of Storms' or 'Briarbriar Briar'."""
    if not ep_list:
        return ""
    base_low = base_word.lower()
    valid = [
        ep for ep in ep_list
        if not any(
            len(tok) >= 4 and tok.rstrip("s") in base_low
            for tok in re.findall(r"[a-z]+", ep.lower())
        )
    ]
    pool = valid if valid else ep_list
    return pool[seed_byte % len(pool)]

def _generate_procedural_name(schema: dict, active_dna: str, stats: dict) -> str:
    """Pulls custom naming pools from schema['card_naming'] if present, else falls back to domain banks."""
    digest = hashlib.sha256(active_dna.encode("utf-8")).digest()
    rarity = stats.get("rarity", "COMMON")

    custom_bank = schema.get("card_naming")
    if isinstance(custom_bank, dict) and custom_bank.get("prefixes"):
        prefixes = custom_bank["prefixes"]
        p = prefixes[digest[0] % len(prefixes)]
        ep_map = custom_bank.get("epithets", {})
        ep_list = ep_map.get(rarity) or ep_map.get("COMMON") or []

        if custom_bank.get("mids") and custom_bank.get("suffixes"):
            m = custom_bank["mids"][digest[1] % len(custom_bank["mids"])]
            s = custom_bank["suffixes"][digest[2] % len(custom_bank["suffixes"])]
            base = f"{p}{m}{s}"
            ep = _pick_non_colliding_epithet(ep_list, base, digest[3])
            return f"{base}, {ep}" if ep else base

        roots = custom_bank.get("roots") or ["Relic"]
        r = roots[digest[1] % len(roots)]
        sep = custom_bank.get("joiner", " ")
        base = f"{p}{sep}{r}"
        ep = _pick_non_colliding_epithet(ep_list, base, digest[2])
        if ep:
            return f"{base}, {ep}" if rarity == "MYTHIC" else f"{base} {ep}"
        return base

    subj = (schema.get("base_subject", "") + " " + schema.get("schema_name", "")).lower()

    if any(k in subj for k in ("weapon", "sword", "blade", "axe", "hammer", "bow", "staff", "dagger", "spear")):
        bank = _NAME_BANKS["weapon"]
        p = bank["prefixes"][digest[0] % len(bank["prefixes"])].capitalize()
        r = bank["roots"][digest[1] % len(bank["roots"])]
        base = f"{p}{r}"
        ep_list = bank["epithets"].get(rarity, bank["epithets"]["COMMON"])
        ep = _pick_non_colliding_epithet(ep_list, base, digest[2])
        return f"{base}, {ep}" if rarity == "MYTHIC" else f"{base} {ep}"

    if any(k in subj for k in ("plant", "flora", "tree", "flower", "botanical", "fungus", "mushroom")):
        bank = _NAME_BANKS["plant"]
        p = bank["prefixes"][digest[0] % len(bank["prefixes"])]
        r = bank["roots"][digest[1] % len(bank["roots"])]
        base = f"{p}{r}"
        ep_list = bank["epithets"].get(rarity, bank["epithets"]["COMMON"])
        ep = _pick_non_colliding_epithet(ep_list, base, digest[2])
        return f"{base} {ep}"

    if any(k in subj for k in ("relic", "artifact", "talisman", "orb", "crown", "scroll", "idol", "totem", "monolith", "orrery")):
        bank = _NAME_BANKS["relic"]
        p = bank["prefixes"][digest[0] % len(bank["prefixes"])]
        r = bank["roots"][digest[1] % len(bank["roots"])]
        base = f"{p} {r}"
        ep_list = bank["epithets"].get(rarity, bank["epithets"]["COMMON"])
        ep = _pick_non_colliding_epithet(ep_list, base, digest[2])
        return f"{base}, {ep}" if rarity == "MYTHIC" else f"{base} {ep}"

    bank = _NAME_BANKS["creature"]
    p = bank["prefixes"][digest[0] % len(bank["prefixes"])]
    m = bank["mids"][digest[1] % len(bank["mids"])]
    s = bank["suffixes"][digest[2] % len(bank["suffixes"])]
    ep_list = bank["epithets"].get(rarity, bank["epithets"]["COMMON"])
    ep = ep_list[digest[3] % len(ep_list)]
    proper_name = f"{p}{m}{s}"
    return f"{proper_name}, {ep}"

def _generate_procedural_lore(schema: dict, active_dna: str, title: str, raw_traits: list[str], epistasis: list[str]) -> str:
    """Pulls custom lore templates from schema['card_lore'] if present, else weaves physical DNA traits into domain templates."""
    subj = (schema.get("base_subject", "") + " " + schema.get("schema_name", "")).lower()
    digest = hashlib.sha256((active_dna + "::lore").encode("utf-8")).digest()

    if any(k in subj for k in ("weapon", "sword", "blade", "axe", "hammer", "bow", "staff", "dagger", "spear")):
        domain = "weapon"
    elif any(k in subj for k in ("plant", "flora", "tree", "flower", "botanical", "fungus", "mushroom")):
        domain = "plant"
    elif any(k in subj for k in ("relic", "artifact", "talisman", "orb", "crown", "scroll", "idol", "totem", "monolith", "orrery")):
        domain = "relic"
    else:
        domain = "creature"

    # Prefer physical/visual traits over numeric polygenic tier bullets like "• DRAW (1.30): ..."
    physical_bullets = [b for b in raw_traits if not re.match(r"^•\s*[A-Za-z0-9_]+\s*\([0-9.\-]+\)\s*:", b)]
    source_bullets = physical_bullets if len(physical_bullets) >= 2 else raw_traits

    phrases = [_clean_trait_phrase(b) for b in source_bullets if _clean_trait_phrase(b)]
    t1 = phrases[0] if len(phrases) >= 1 else "ancient lineage"
    t2 = phrases[2] if len(phrases) >= 3 else (phrases[1] if len(phrases) >= 2 else "arcane resonance")

    if epistasis:
        ep_clean = epistasis[0].rstrip("….,;: ")
        if ep_clean:
            ep_clean = ep_clean[0].lower() + ep_clean[1:]
        t2 = ep_clean

    short_name = title.split(",")[0].strip()
    schema_templates = schema.get("card_lore", {}).get("templates") if isinstance(schema.get("card_lore"), dict) else None
    templates = schema_templates if schema_templates else _LORE_TEMPLATES[domain]
    tmpl = templates[digest[0] % len(templates)]
    lore = tmpl.format(title=short_name, t1=t1, t2=t2)

    if len(lore) > 190:
        cut = lore[:188].rsplit(" ", 1)[0].rstrip(",;:—- ")
        lore = cut + "."
    return lore

def _render_single_card(
    art_pil: Image.Image,
    card_template: str,
    affinity_theme: str,
    card_title: str,
    card_subtitle: str,
    custom_lore: str,
    active_dna: str,
    stats: dict,
    show_dna_footer: bool,
    aether_yield: int = 1,
) -> Image.Image:
    W, H = 750, 1050
    pal = PALETTES.get(affinity_theme, PALETTES["Obsidian (Iron / Amber)"])
    rar_col = RARITY_COLORS.get(stats["rarity"], (200, 160, 60))

    card = Image.new("RGB", (W, H), pal["outer"])
    draw = ImageDraw.Draw(card)

    # Outer rounded border & inner metallic trim
    draw.rounded_rectangle([18, 18, W - 18, H - 18], radius=34, fill=pal["frame"], outline=pal["trim"], width=5)
    draw.rounded_rectangle([32, 32, W - 32, H - 32], radius=24, fill=pal["outer"], outline=pal["trim"], width=2)

    font_title = _load_font(32, bold=True)
    font_sub = _load_font(21, bold=True)
    font_body = _load_font(19, bold=False)
    font_lore = _load_font(18, italic=True)
    font_stat_lg = _load_font(30, bold=True)
    font_stat_sm = _load_font(16, bold=True)
    font_mono = _load_font(14, bold=False)

    # Header Plaque
    draw.rounded_rectangle([46, 44, W - 46, 104], radius=14, fill=pal["panel"], outline=pal["trim"], width=3)
    draw.text((64, 56), card_title[:30], fill=pal["ink"], font=font_title)

    # Aether Cost Orb (top right) — 0 for Aether Resource Card, hidden on Collector Lore Plaque
    if card_template != "Collector Lore Plaque":
        orb_r = 25
        cx, cy = W - 78, 74
        draw.ellipse([cx - orb_r, cy - orb_r, cx + orb_r, cy + orb_r], fill=pal["accent"], outline=pal["trim"], width=3)
        cost_str = "0" if card_template == "Aether Resource Card" else str(stats["aether_cost"])
        draw.text((cx, cy), cost_str, fill=(255, 255, 255), font=font_title, anchor="mm")

    # Art Window
    art_box = [48, 114, W - 48, 566]
    art_w = art_box[2] - art_box[0]
    art_h = art_box[3] - art_box[1]
    fitted_art = ImageOps.fit(art_pil.convert("RGB"), (art_w, art_h), method=Image.Resampling.LANCZOS)
    card.paste(fitted_art, (art_box[0], art_box[1]))
    draw.rectangle(art_box, outline=pal["trim"], width=4)

    # Type / Classification Bar + Rarity Gem
    draw.rounded_rectangle([46, 576, W - 46, 624], radius=12, fill=pal["panel"], outline=pal["trim"], width=3)
    draw.text((64, 588), card_subtitle[:42], fill=pal["ink"], font=font_sub)

    rar_text = stats["rarity"]
    rb = draw.textbbox((0, 0), rar_text, font=font_stat_sm)
    rw = (rb[2] - rb[0]) + 22
    draw.rounded_rectangle([W - 62 - rw, 585, W - 62, 615], radius=10, fill=rar_col, outline=pal["ink"], width=2)
    draw.text((W - 62 - rw + 11, 591), rar_text, fill=(255, 255, 255), font=font_stat_sm)

    # Main Rules / Codex / Lore Box
    box_bottom = 964 if card_template != "Tabletop Codex Card" else 880
    draw.rounded_rectangle([46, 634, W - 46, box_bottom], radius=14, fill=pal["panel"], outline=pal["trim"], width=3)

    y_cursor = 650
    max_text_w = W - 124

    if stats["epistasis"] and card_template != "Aether Resource Card":
        epi_txt = "★ AWAKENED ABILITY: " + stats["epistasis"][0][:84]
        for line in _wrap_text(draw, epi_txt, font_sub, max_text_w)[:2]:
            draw.text((64, y_cursor), line, fill=pal["accent"], font=font_sub)
            y_cursor += 26
        y_cursor += 6

    for trait in stats["traits"]:
        if y_cursor > box_bottom - 95:
            break
        for line in _wrap_text(draw, trait, font_body, max_text_w)[:2]:
            draw.text((64, y_cursor), line, fill=pal["ink"], font=font_body)
            y_cursor += 24
        y_cursor += 4

    # Divider line & Flavor Lore
    if custom_lore.strip():
        div_y = max(y_cursor + 6, box_bottom - 86)
        if div_y < box_bottom - 36:
            draw.line([(64, div_y), (W - 64, div_y)], fill=pal["trim"], width=2)
            ly = div_y + 10
            for line in _wrap_text(draw, f'"{custom_lore.strip()}"', font_lore, max_text_w)[:3]:
                if ly < box_bottom - 22:
                    draw.text((64, ly), line, fill=(72, 66, 62), font=font_lore)
                    ly += 22

    # Template-Specific Footer / Stat Badges
    if card_template == "Arcane TCG Card":
        badge_w, badge_h = 158, 54
        bx0, by0 = W - 46 - badge_w, 938
        draw.rounded_rectangle([bx0, by0, W - 46, by0 + badge_h], radius=14, fill=pal["frame"], outline=pal["trim"], width=3)
        pt_str = f"{stats['power']} / {stats['defense']}"
        draw.text((bx0 + badge_w // 2, by0 + badge_h // 2), pt_str, fill=(255, 255, 255), font=font_stat_lg, anchor="mm")

    elif card_template == "Aether Resource Card":
        badge_w, badge_h = 228, 54
        bx0 = (W - badge_w) // 2
        by0 = 938
        draw.rounded_rectangle([bx0, by0, bx0 + badge_w, by0 + badge_h], radius=14, fill=pal["accent"], outline=pal["trim"], width=3)
        yield_str = f"+{aether_yield} AETHER"
        draw.text((bx0 + badge_w // 2, by0 + badge_h // 2), yield_str, fill=(255, 255, 255), font=font_stat_lg, anchor="mm")

    elif card_template == "Tabletop Codex Card":
        stat_items = [
            ("MIGHT", str(stats["might"])),
            ("AGILITY", str(stats["agility"])),
            ("ARCANA", str(stats["arcana"])),
            ("GUARD", str(stats["guard"])),
            ("VITALITY", str(stats["vitality"])),
        ]
        gap = 10
        cell_w = (W - 92 - gap * 4) // 5
        sy0, sy1 = 892, 974
        for idx, (s_lbl, s_val) in enumerate(stat_items):
            sx0 = 46 + idx * (cell_w + gap)
            sx1 = sx0 + cell_w
            draw.rounded_rectangle([sx0, sy0, sx1, sy1], radius=10, fill=pal["panel"], outline=pal["trim"], width=3)
            lb = draw.textbbox((0, 0), s_lbl, font=font_stat_sm)
            draw.text((sx0 + (cell_w - (lb[2] - lb[0])) // 2, sy0 + 10), s_lbl, fill=pal["accent"], font=font_stat_sm)
            vb = draw.textbbox((0, 0), s_val, font=font_stat_lg)
            draw.text((sx0 + (cell_w - (vb[2] - vb[0])) // 2, sy0 + 36), s_val, fill=pal["ink"], font=font_stat_lg)

    # Genome Footer Strip
    if show_dna_footer and active_dna:
        dna_preview = active_dna if len(active_dna) <= 66 else (active_dna[:63] + "...")
        draw.rounded_rectangle([46, H - 44, W - 46, H - 20], radius=8, fill=pal["outer"], outline=pal["trim"], width=1)
        draw.text((58, H - 39), f"DNA // {dna_preview}", fill=pal["trim"], font=font_mono)

    return card


def _build_print_sheet(card_pil: Image.Image, page_format: str) -> Image.Image:
    """Arranges 3x3 (9 cards) at 300 DPI with subtle trim guides on A4 or US Letter."""
    if page_format == "US Letter (8.5x11 in @ 300 DPI)":
        PW, PH = 2550, 3300
    else:
        PW, PH = 2480, 3508  # A4 @ 300 DPI

    sheet = Image.new("RGB", (PW, PH), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    cw, ch = 750, 1050
    gap = 24
    grid_w = cw * 3 + gap * 2
    grid_h = ch * 3 + gap * 2
    x_start = (PW - grid_w) // 2
    y_start = (PH - grid_h) // 2

    for r in range(3):
        for c in range(3):
            x = x_start + c * (cw + gap)
            y = y_start + r * (ch + gap)
            sheet.paste(card_pil, (x, y))
            tick = 14
            col = (160, 160, 160)
            draw.line([(x - tick, y), (x - 3, y)], fill=col, width=2)
            draw.line([(x, y - tick), (x, y - 3)], fill=col, width=2)
            draw.line([(x + cw + 3, y), (x + cw + tick, y)], fill=col, width=2)
            draw.line([(x + cw, y - tick), (x + cw, y - 3)], fill=col, width=2)
            draw.line([(x - tick, y + ch), (x - 3, y + ch)], fill=col, width=2)
            draw.line([(x, y + ch + 3), (x, y + ch + tick)], fill=col, width=2)
            draw.line([(x + cw + 3, y + ch), (x + cw + tick, y + ch)], fill=col, width=2)
            draw.line([(x + cw, y + ch + 3), (x + cw, y + ch + tick)], fill=col, width=2)

    return sheet


class DNACardForger:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "artwork_image": ("IMAGE",),
                "schema_file": (get_available_schemas(),),
                "active_dna": ("STRING", {"forceInput": True, "default": ""}),
                "card_template": ([
                    "Arcane TCG Card",
                    "Aether Resource Card",
                    "Tabletop Codex Card",
                    "Collector Lore Plaque",
                ],),
                "rules_display": ([
                    "Playable Game Rules",
                    "Genetic Trait Readout",
                ],),
                "affinity_theme": ([
                    "Ember (Crimson / Gold)",
                    "Tide (Sapphire / Silver)",
                    "Verdant (Emerald / Bronze)",
                    "Aether (Violet / Starlight)",
                    "Obsidian (Iron / Amber)",
                    "Relic (Antique Parchment)",
                ],),
                "card_title": ("STRING", {"default": "AUTO"}),
                "card_subtitle": ("STRING", {"default": ""}),
                "custom_lore": ("STRING", {
                    "multiline": True,
                    "default": "AUTO"
                }),
                "show_dna_footer": ("BOOLEAN", {"default": True, "label_on": "Show DNA", "label_off": "Hide DNA"}),
                "print_page_format": ([
                    "A4 (210x297 mm @ 300 DPI)",
                    "US Letter (8.5x11 in @ 300 DPI)",
                ],),
            },
            "optional": {
                "schema_override": ("STRING", {"forceInput": True}),
            }
        }

    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("single_card", "print_sheet_3x3", "card_stats_summary")
    FUNCTION = "forge_card"
    CATEGORY = "ProceduralDNA"

    def forge_card(
        self,
        artwork_image,
        schema_file,
        active_dna,
        card_template,
        rules_display,
        affinity_theme,
        card_title,
        card_subtitle,
        custom_lore,
        show_dna_footer,
        print_page_format,
        schema_override="",
    ):
        if schema_override and schema_override.strip():
            schema_file = os.path.basename(schema_override.strip())

        schema = {}
        schema_path = os.path.join(SCHEMA_DIR, schema_file)
        if os.path.exists(schema_path):
            try:
                with open(schema_path, "r", encoding="utf-8") as f:
                    schema = json.load(f)
            except Exception:
                schema = {}

        stats = _derive_card_stats(schema, active_dna)
        raw_traits = list(stats["traits"])
        raw_epistasis = list(stats["epistasis"])

        raw_title = card_title.strip()
        raw_lore = custom_lore.strip()
        aether_yield = 1

        if card_template == "Aether Resource Card":
            res_title, res_sub, res_rules, res_lore, aether_yield = _derive_aether_resource_data(
                affinity_theme, active_dna, stats
            )
            title = res_title if (not raw_title or raw_title.upper() == "AUTO") else raw_title
            subtitle = card_subtitle.strip() or res_sub
            lore_text = res_lore if (not raw_lore or raw_lore.upper() == "AUTO") else raw_lore
            if rules_display == "Playable Game Rules":
                stats["traits"] = res_rules
        else:
            if not raw_title or raw_title.upper() == "AUTO":
                title = _generate_procedural_name(schema, active_dna, stats)
            else:
                title = raw_title
            subtitle = card_subtitle.strip() or schema.get("schema_name", "Procedural Lineage").split("(")[0].strip()

            if not raw_lore or raw_lore.upper() == "AUTO":
                lore_text = _generate_procedural_lore(schema, active_dna, title, raw_traits, raw_epistasis)
            else:
                lore_text = raw_lore

            if rules_display == "Playable Game Rules":
                stats["traits"] = _derive_game_abilities(schema, active_dna, stats)
                if stats["epistasis"]:
                    stats["epistasis"] = [
                    f"Overload — Deal {max(4, stats['power'] + 2)} arcane damage to all foes and refresh 2 Aether."
                ]

        img_np = np.clip(artwork_image[0].cpu().numpy() * 255.0, 0, 255).astype(np.uint8)
        art_pil = Image.fromarray(img_np, mode="RGB")

        card_pil = _render_single_card(
            art_pil=art_pil,
            card_template=card_template,
            affinity_theme=affinity_theme,
            card_title=title,
            card_subtitle=subtitle,
            custom_lore=lore_text,
            active_dna=active_dna,
            stats=stats,
            show_dna_footer=show_dna_footer,
            aether_yield=aether_yield,
        )

        sheet_pil = _build_print_sheet(card_pil, print_page_format)

        card_tensor = torch.from_numpy(np.array(card_pil).astype(np.float32) / 255.0).unsqueeze(0)
        sheet_tensor = torch.from_numpy(np.array(sheet_pil).astype(np.float32) / 255.0).unsqueeze(0)

        if card_template == "Aether Resource Card":
            summary = (
                f"Card: {title} ({subtitle}) | Rarity: {stats['rarity']}\n"
                f"Resource Yield: +{aether_yield} Aether (Play Cost: 0)\n"
                + "\n".join(stats["traits"])
            )
        else:
            summary = (
                f"Card: {title} ({subtitle}) | Rarity: {stats['rarity']}\n"
                f"TCG Stats: Aether Cost {stats['aether_cost']} | PWR {stats['power']} / DEF {stats['defense']}\n"
                f"Tabletop Codex: MIGHT {stats['might']} | AGILITY {stats['agility']} | ARCANA {stats['arcana']} | GUARD {stats['guard']} | VITALITY {stats['vitality']}\n"
                + "\n".join(stats["traits"])
            )

        return (card_tensor, sheet_tensor, summary)
