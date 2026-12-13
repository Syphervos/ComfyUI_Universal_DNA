import os
import json
import random

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

def get_available_schemas():
    if not os.path.exists(SCHEMA_DIR):
        os.makedirs(SCHEMA_DIR)
    files = sorted([f for f in os.listdir(SCHEMA_DIR) if f.endswith(".json")])
    return files if files else ["none_found.json"]

def parse_dna(dna_str):
    genes = {}
    for segment in dna_str.split("|"):
        if ":" in segment:
            locus, alleles = segment.split(":", 1)
            genes[locus.strip()] = alleles.strip()
    return genes

def parse_float_safe(val, fallback):
    try:
        return float(val)
    except (ValueError, TypeError):
        return float(fallback)

class UniversalDNABreeder:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "schema_file": (get_available_schemas(),),
                "parent_a_dna": ("STRING", {
                    "multiline": False,
                    "default": "WNG:BB|SKN:VV|FNG:VV|ATR:gothic_ember|MUT:none"
                }),
                "parent_b_dna": ("STRING", {
                    "multiline": False,
                    "default": "WNG:FF|SKN:PP|FNG:vv|ATR:ash_cloak|MUT:none"
                }),
                "mutation_rate": ("FLOAT", {
                    "default": 0.10,
                    "min": 0.0,
                    "max": 1.0,
                    "step": 0.01
                }),
                "seed": ("INT", {
                    "default": 42,
                    "min": 0,
                    "max": 2147483647
                }),
            }
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("child_dna", "breeding_log")
    FUNCTION = "breed"
    CATEGORY = "ProceduralDNA"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("NaN")

    def breed(self, schema_file, parent_a_dna, parent_b_dna, mutation_rate, seed):
        schema_path = os.path.join(SCHEMA_DIR, schema_file)
        if not os.path.exists(schema_path):
            return ("Error: Schema not found", f"Missing JSON schema at {schema_path}")

        with open(schema_path, "r", encoding="utf-8") as f:
            schema = json.load(f)

        rng = random.Random(seed)
        genes_a = parse_dna(parent_a_dna)
        genes_b = parse_dna(parent_b_dna)

        loci_defs = schema.get("loci", {})
        all_loci = list(loci_defs.keys())

        for rule in schema.get("epistasis_rules", []):
            trig = rule.get("trigger_locus")
            if trig and trig not in all_loci:
                all_loci.append(trig)

        for k in list(genes_a.keys()) + list(genes_b.keys()):
            if k not in all_loci:
                all_loci.append(k)

        # Track parental chromosome bias per linkage group (85% co-inheritance)
        linkage_bias = {}

        child_segments = []
        log_lines = [
            f"=== Breeding Log (Seed: {seed} | Mutation Rate: {int(mutation_rate * 100)}%) ===",
            f"Parent A: {parent_a_dna}",
            f"Parent B: {parent_b_dna}",
            "----------------------------------------"
        ]

        for locus in all_loci:
            config = loci_defs.get(locus, {})
            trait_type = config.get("type", "mendelian")
            linkage_group = config.get("linkage_group", None)
            default_val = str(config.get("default", "1.0" if trait_type == "polygenic" else "AA"))
            val_a = genes_a.get(locus, default_val)
            val_b = genes_b.get(locus, default_val)

            mutated = False
            link_tag = ""

            # Determine preferred parent if locus belongs to a linkage group
            preferred_parent = None
            if linkage_group:
                if linkage_group not in linkage_bias:
                    linkage_bias[linkage_group] = rng.choice(["A", "B"])
                if rng.random() < 0.85:
                    preferred_parent = linkage_bias[linkage_group]
                    link_tag = f" [Linked:{linkage_group}->{preferred_parent}]"

            # 1. Polygenic continuous numeric blending
            if trait_type == "polygenic":
                min_v = float(config.get("min", 0.0))
                max_v = float(config.get("max", 100.0))
                decimals = int(config.get("decimals", 2))
                num_a = parse_float_safe(val_a, (min_v + max_v) / 2.0)
                num_b = parse_float_safe(val_b, (min_v + max_v) / 2.0)

                if preferred_parent == "A":
                    blended = num_a * 0.75 + num_b * 0.25
                elif preferred_parent == "B":
                    blended = num_b * 0.75 + num_a * 0.25
                else:
                    blended = (num_a + num_b) / 2.0

                span = max(max_v - min_v, 1e-6)
                jitter_scale = 0.05
                if rng.random() < mutation_rate:
                    jitter_scale = 0.25
                    mutated = True

                blended += rng.gauss(0.0, span * jitter_scale)
                blended = max(min_v, min(max_v, blended))
                child_val = f"{blended:.{decimals}f}" if decimals > 0 else str(int(round(blended)))

            # 2. Two-character diploid allele inheritance (Mendelian or Codominant)
            elif len(val_a) == 2 and len(val_b) == 2 and trait_type in ("mendelian", "codominant"):
                if preferred_parent == "A":
                    allele_from_a = val_a[0]
                    allele_from_b = rng.choice(list(val_b))
                elif preferred_parent == "B":
                    allele_from_a = rng.choice(list(val_a))
                    allele_from_b = val_b[0]
                else:
                    allele_from_a = rng.choice(list(val_a))
                    allele_from_b = rng.choice(list(val_b))

                child_val = f"{allele_from_a}{allele_from_b}"

                if trait_type == "codominant" and "alleles" in config:
                    if child_val not in config["alleles"] and child_val[::-1] in config["alleles"]:
                        child_val = child_val[::-1]

                if rng.random() < mutation_rate:
                    idx = rng.randint(0, 1)
                    chars = list(child_val)
                    chars[idx] = chars[idx].swapcase()
                    candidate = "".join(chars)
                    if trait_type == "codominant" and "alleles" in config:
                        if candidate not in config["alleles"] and candidate[::-1] in config["alleles"]:
                            candidate = candidate[::-1]
                    child_val = candidate
                    mutated = True

            # 3. Lookup / categorical traits (e.g., MUT, ATR)
            else:
                if preferred_parent == "A":
                    child_val = val_a
                elif preferred_parent == "B":
                    child_val = val_b
                else:
                    child_val = rng.choice([val_a, val_b])

                if rng.random() < mutation_rate and trait_type == "lookup":
                    options = list(config.get("options", {}).keys())
                    non_empty = [o for o in options if o != "none"]
                    pool = non_empty if non_empty else options
                    if pool:
                        child_val = rng.choice(pool)
                        mutated = True

            child_segments.append(f"{locus}:{child_val}")
            mut_tag = " [MUTATED!]" if mutated else ""
            log_lines.append(f"{locus}: {val_a} x {val_b} -> {child_val}{link_tag}{mut_tag}")

        child_dna = "|".join(child_segments)
        log_lines.append("----------------------------------------")
        log_lines.append(f"Child DNA: {child_dna}")

        return (child_dna, "\n".join(log_lines))
