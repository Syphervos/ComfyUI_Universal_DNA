import os
import json
import torch
import torch.nn.functional as F

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

def get_allocator_schemas():
    if not os.path.exists(SCHEMA_DIR):
        os.makedirs(SCHEMA_DIR)
    files = sorted([f for f in os.listdir(SCHEMA_DIR) if f.endswith(".json")])
    return ["auto_detect"] + files if files else ["auto_detect"]

def encode_text_embedding(clip, text: str) -> torch.Tensor:
    """Encodes a text prompt using ComfyUI's native CLIP wrapper into a normalized 1D embedding."""
    tokens = clip.tokenize(text)
    output = clip.encode_from_tokens(tokens, return_pooled=True, return_dict=True)
    pooled = output.get("pooled_output", None)
    if pooled is None:
        cond = output.get("cond", None)
        if cond is not None:
            pooled = cond.mean(dim=1)
        else:
            raise RuntimeError("CLIP model did not return pooled_output or cond embeddings.")
    return F.normalize(pooled.float(), dim=-1)

def encode_image_proxy_embedding(clip, image: torch.Tensor, vision_caption: str = "") -> torch.Tensor:
    """
    Computes a visual-semantic target embedding.
    Uses CLIP vision encoder when supported by the loaded CLIP wrapper, or seamlessly
    fuses visual color/structure descriptors + optional vision_caption when using text-only CLIP (e.g., T5/Gemma).
    """
    if vision_caption and vision_caption.strip():
        return encode_text_embedding(clip, vision_caption.strip())

    # Check if loaded CLIP wrapper has an attached vision model (e.g., SDXL / Flux / ViT-L CLIP)
    if hasattr(clip, "encode_from_tokens") and hasattr(clip, "cond_stage_model"):
        csm = clip.cond_stage_model
        for attr in ("clip_l", "clip_g", "vision_model"):
            sub = getattr(csm, attr, None)
            if sub is not None and hasattr(sub, "vision_model"):
                img_bchw = image.permute(0, 3, 1, 2).float()
                img_resized = F.interpolate(img_bchw, size=(224, 224), mode="bilinear", align_corners=False)
                mean = torch.tensor([0.48145466, 0.4578275, 0.40821073], device=img_resized.device).view(1, 3, 1, 1)
                std = torch.tensor([0.26862954, 0.26130258, 0.27577711], device=img_resized.device).view(1, 3, 1, 1)
                norm_img = (img_resized - mean) / std
                with torch.no_grad():
                    vis_out = sub.vision_model(norm_img.to(next(sub.vision_model.parameters()).dtype))
                    pooled = vis_out[1] if isinstance(vis_out, (tuple, list)) else getattr(vis_out, "pooler_output", vis_out[0][:, 0])
                    if hasattr(sub, "visual_projection"):
                        pooled = sub.visual_projection(pooled)
                return F.normalize(pooled.float(), dim=-1)

    # Fallback heuristic visual feature extractor for text-only CLIP models (Z-Image / Gemma / T5)
    img = image[0].float()  # [H, W, C]
    h, w, _ = img.shape
    center = img[int(h * 0.15):int(h * 0.85), int(w * 0.15):int(w * 0.85)]
    mean_rgb = center.mean(dim=(0, 1))
    r, g, b = mean_rgb[0].item(), mean_rgb[1].item(), mean_rgb[2].item()
    brightness = (r + g + b) / 3.0
    saturation = max(r, g, b) - min(r, g, b)

    color_hints = []
    if brightness < 0.28:
        color_hints.append("dark obsidian black silhouette")
    elif brightness > 0.72:
        color_hints.append("bright pale ivory white marble silver")

    if saturation > 0.12:
        if r > g and r > b:
            color_hints.append("crimson ruby copper warm gold amber")
        elif g > r and g > b:
            color_hints.append("emerald jade green botanical foliage venom")
        elif b > r and b > g:
            color_hints.append("electric cyan sapphire cobalt blue frost")

    aspect = w / max(h, 1)
    shape_hint = "vertical upright object" if aspect < 0.85 else ("wide horizontal creature" if aspect > 1.2 else "centered specimen")
    proxy_prompt = f"{shape_hint}, {', '.join(color_hints) if color_hints else 'neutral metallic stone organic texture'}"
    return encode_text_embedding(clip, proxy_prompt)


class ImageToDNAAllocator:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "clip": ("CLIP",),
                "schema_mode": (get_allocator_schemas(),),
                "epistasis_threshold": ("FLOAT", {"default": 0.28, "min": 0.05, "max": 0.95, "step": 0.01}),
            },
            "optional": {
                "vision_caption": ("STRING", {
                    "multiline": True,
                    "default": "",
                    "placeholder": "Optional: wire Florence-2 / Qwen-VL / JoyCaption output here for maximum visual accuracy..."
                }),
            }
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("allocated_dna", "matched_schema", "suggested_subject", "confidence_report")
    FUNCTION = "allocate"
    CATEGORY = "ProceduralDNA"

    def allocate(self, image, clip, schema_mode, epistasis_threshold, vision_caption=""):
        if not os.path.exists(SCHEMA_DIR):
            return ("", "none_found.json", "", "Error: schemas directory not found.")

        available_files = sorted([f for f in os.listdir(SCHEMA_DIR) if f.endswith(".json")])
        if not available_files:
            return ("", "none_found.json", "", "Error: no .json schemas found.")

        target_emb = encode_image_proxy_embedding(clip, image, vision_caption)

        # 1. Select or auto-detect schema
        schema_scores = []
        for fname in available_files:
            fpath = os.path.join(SCHEMA_DIR, fname)
            try:
                with open(fpath, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue

            probe_text = f"{data.get('schema_name', fname)}, {data.get('base_subject', '')}"
            cand_emb = encode_text_embedding(clip, probe_text)
            if cand_emb.shape[-1] == target_emb.shape[-1]:
                score = float(torch.matmul(target_emb, cand_emb.T).mean().item())
            else:
                score = 0.0
            schema_scores.append((score, fname, data))

        schema_scores.sort(key=lambda x: x[0], reverse=True)

        if schema_mode == "auto_detect" or schema_mode not in [x[1] for x in schema_scores]:
            best_score, chosen_file, schema = schema_scores[0]
        else:
            chosen_file = schema_mode
            chosen_entry = next(x for x in schema_scores if x[1] == schema_mode)
            best_score, schema = chosen_entry[0], chosen_entry[2]

        report_lines = [
            "=== Image-to-DNA Allocation Report ===",
            f"Matched Schema: {chosen_file} (Score: {best_score:.3f})",
            f"Caption Assisted: {'YES' if vision_caption.strip() else 'NO (Direct Image / CLIP Analysis)'}",
            ""
        ]

        dna_segments = []

        # 2. Evaluate Epistasis Rules first
        for rule in schema.get("epistasis_rules", []):
            trig_locus = rule.get("trigger_locus")
            trig_geno = rule.get("trigger_genotype", "zz")
            forced_prompt = rule.get("forced_prompt", "")
            if trig_locus and forced_prompt:
                epi_emb = encode_text_embedding(clip, forced_prompt)
                epi_score = float(torch.matmul(target_emb, epi_emb.T).mean().item()) if epi_emb.shape[-1] == target_emb.shape[-1] else 0.0
                if epi_score >= epistasis_threshold:
                    dna_segments.append(f"{trig_locus}:{trig_geno}")
                    report_lines.append(f"EPISTASIS TRIGGERED -> {trig_locus}:{trig_geno} (Score: {epi_score:.3f})")
                else:
                    dom = trig_geno[0].swapcase() if trig_geno else "Z"
                    rec = dom.lower()
                    dna_segments.append(f"{trig_locus}:{dom}{rec}")

        # 3. Allocate Best Matching Allele per Locus
        for locus, config in schema.get("loci", {}).items():
            trait_type = config.get("type", "mendelian")
            candidates = []  # list of (allele_code, prompt_text)

            if trait_type == "polygenic":
                min_v = float(config.get("min", 0.0))
                max_v = float(config.get("max", 100.0))
                decimals = int(config.get("decimals", 2))
                tiers = sorted(config.get("tiers", []), key=lambda t: float(t.get("max_val", max_v)))
                prev_bound = min_v
                for tier in tiers:
                    upper_bound = min(max_v, float(tier.get("max_val", max_v)))
                    midpoint = (prev_bound + upper_bound) / 2.0
                    formatted_val = f"{midpoint:.{decimals}f}" if decimals > 0 else str(int(round(midpoint)))
                    candidates.append((formatted_val, tier.get("prompt", "")))
                    prev_bound = upper_bound

            elif trait_type == "mendelian":
                dom = config.get("dominant_allele", "A")
                rec = dom.lower() if dom.isupper() else dom.upper()
                candidates.append((f"{dom}{rec}", config.get("dominant_prompt", "")))
                candidates.append((f"{rec}{rec}", config.get("recessive_prompt", "")))

            elif trait_type == "codominant":
                for code, desc in config.get("alleles", {}).items():
                    candidates.append((code, desc))

            elif trait_type == "lookup":
                for code, desc in config.get("options", {}).items():
                    probe = desc if desc.strip() else f"clean unadorned {schema.get('base_subject', 'specimen')}"
                    candidates.append((code, probe))

            best_code = str(config.get("default", ""))
            best_locus_score = -999.0

            for code, desc in candidates:
                if not desc:
                    continue
                cand_emb = encode_text_embedding(clip, desc)
                if cand_emb.shape[-1] == target_emb.shape[-1]:
                    sc = float(torch.matmul(target_emb, cand_emb.T).mean().item())
                else:
                    sc = 0.0
                if sc > best_locus_score:
                    best_locus_score = sc
                    best_code = code

            dna_segments.append(f"{locus}:{best_code}")
            report_lines.append(f"{locus} -> {best_code} (Score: {best_locus_score:.3f})")

        allocated_dna = "|".join(dna_segments)
        suggested_subject = schema.get("base_subject", "")
        report_lines.insert(3, f"Allocated DNA: {allocated_dna}")

        return (allocated_dna, chosen_file, suggested_subject, "\n".join(report_lines))