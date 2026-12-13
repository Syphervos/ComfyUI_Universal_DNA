import os
import re
import json
from aiohttp import web
from server import PromptServer

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

def get_available_schemas():
    if not os.path.exists(SCHEMA_DIR):
        os.makedirs(SCHEMA_DIR)
    files = sorted([f for f in os.listdir(SCHEMA_DIR) if f.endswith(".json")])
    return files if files else ["none_found.json"]

def parse_dna_tokens(dna_string: str) -> dict:
    """
    Parses a DNA string supporting:
      - Standard:   LOCUS:ALLELE
      - Locked:     LOCUS:ALLELE!
      - Overridden: LOCUS:~"custom description"
    Returns { locus: {"value": str, "locked": bool, "override": str|None} }
    """
    parsed = {}
    if not dna_string:
        return parsed

    # Split on '|' only when outside double quotes
    segments = re.split(r'\|(?=(?:[^"]*"[^"]*")*[^"]*$)', dna_string.strip())
    for seg in segments:
        if ":" not in seg:
            continue
        locus, raw_val = seg.split(":", 1)
        locus = locus.strip()
        raw_val = raw_val.strip()

        locked = False
        if raw_val.endswith("!"):
            locked = True
            raw_val = raw_val[:-1].strip()

        override = None
        if raw_val.startswith("~"):
            override_text = raw_val[1:].strip()
            if len(override_text) >= 2 and override_text.startswith('"') and override_text.endswith('"'):
                override_text = override_text[1:-1]
            override = override_text

        parsed[locus] = {
            "value": raw_val,
            "locked": locked,
            "override": override,
        }
    return parsed

@PromptServer.instance.routes.get("/universal_dna/schema/{schema_file}")
async def fetch_dna_schema(request):
    schema_file = os.path.basename(request.match_info.get("schema_file", ""))
    schema_path = os.path.join(SCHEMA_DIR, schema_file)
    if not os.path.exists(schema_path):
        return web.json_response({"error": f"Schema not found: {schema_file}"}, status=404)
    try:
        with open(schema_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return web.json_response(data)
    except Exception as e:
        return web.json_response({"error": str(e)}, status=500)


class UniversalDNAComposer:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "schema_file": (get_available_schemas(),),
                "dna_sequence": ("STRING", {
                    "multiline": True,
                    "default": ""
                }),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("dna_sequence", "schema_file", "composer_summary")
    FUNCTION = "compose"
    CATEGORY = "ProceduralDNA"

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float("NaN")

    def compose(self, schema_file, dna_sequence):
        schema_path = os.path.join(SCHEMA_DIR, schema_file)
        if not os.path.exists(schema_path):
            return (dna_sequence.strip(), schema_file, f"Error: Missing schema {schema_file}")

        with open(schema_path, "r", encoding="utf-8") as f:
            schema = json.load(f)

        tokens = parse_dna_tokens(dna_sequence)
        clean_segments = []
        summary_lines = [f"Composed DNA [{schema.get('schema_name', schema_file)}]"]

        for locus, config in schema.get("loci", {}).items():
            tok = tokens.get(locus)
            if tok:
                if tok["override"] is not None:
                    safe_text = tok["override"].replace('"', "'").strip()
                    seg = f'{locus}:~"{safe_text}"'
                    if tok["locked"]:
                        seg += "!"
                    clean_segments.append(seg)
                    lock_icon = " [LOCKED]" if tok["locked"] else ""
                    summary_lines.append(f"  {locus}{lock_icon}: [OVERRIDE] \"{safe_text}\"")
                else:
                    val = tok["value"]
                    seg = f"{locus}:{val}{'!' if tok['locked'] else ''}"
                    clean_segments.append(seg)
                    lock_icon = " [LOCKED]" if tok["locked"] else ""
                    summary_lines.append(f"  {locus}{lock_icon}: {val}")
            else:
                default_val = str(config.get("default", ""))
                clean_segments.append(f"{locus}:{default_val}")
                summary_lines.append(f"  {locus}: {default_val} (default)")

        # Preserve epistasis trigger loci if present or append schema defaults
        for rule in schema.get("epistasis_rules", []):
            trig_locus = rule.get("trigger_locus")
            if not trig_locus:
                continue
            tok = tokens.get(trig_locus)
            if tok:
                seg = f"{trig_locus}:{tok['value']}{'!' if tok['locked'] else ''}"
                clean_segments.append(seg)
                lock_icon = " [LOCKED]" if tok["locked"] else ""
                summary_lines.append(f"  {trig_locus}{lock_icon}: {tok['value']} (epistasis)")
            else:
                trig_geno = rule.get("trigger_genotype", "zz")
                dom = trig_geno[0].swapcase() if trig_geno else "Z"
                rec = dom.lower()
                default_epi = f"{dom}{rec}"
                clean_segments.append(f"{trig_locus}:{default_epi}")
                summary_lines.append(f"  {trig_locus}: {default_epi} (epistasis default)")

        final_dna = "|".join(clean_segments)
        return (final_dna, schema_file, "\n".join(summary_lines))
