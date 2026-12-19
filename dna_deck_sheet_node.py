import os
import glob
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageOps, ImageFont

CARD_W, CARD_H = 750, 1050


def _tensor_to_pil_list(tensor: torch.Tensor) -> list[Image.Image]:
    if tensor is None:
        return []
    arr = np.clip(tensor.detach().cpu().numpy() * 255.0, 0, 255).astype(np.uint8)
    if arr.ndim == 3:
        arr = arr[None, ...]
    return [Image.fromarray(frame, mode="RGB") for frame in arr]


def _load_cards_from_folder(folder_path: str) -> list[Image.Image]:
    if not folder_path or not folder_path.strip():
        return []
    folder = folder_path.strip()
    if not os.path.isdir(folder):
        return []
    exts = ("*.png", "*.jpg", "*.jpeg", "*.webp")
    paths = []
    for ext in exts:
        paths.extend(glob.glob(os.path.join(folder, ext)))
    paths = sorted(paths)
    cards = []
    for p in paths:
        try:
            with Image.open(p) as im:
                cards.append(im.convert("RGB"))
        except Exception:
            pass
    return cards


def _generate_default_card_back() -> Image.Image:
    """Generates a matching ornate arcane card back if no custom card_back image is supplied."""
    back = Image.new("RGB", (CARD_W, CARD_H), (22, 18, 32))
    draw = ImageDraw.Draw(back)

    gold = (212, 172, 92)
    accent = (88, 54, 138)
    inner = (32, 26, 48)

    draw.rounded_rectangle([18, 18, CARD_W - 18, CARD_H - 18], radius=34, fill=accent, outline=gold, width=5)
    draw.rounded_rectangle([38, 38, CARD_W - 38, CARD_H - 38], radius=24, fill=inner, outline=gold, width=3)
    draw.rounded_rectangle([54, 54, CARD_W - 54, CARD_H - 54], radius=16, outline=gold, width=1)

    cx, cy = CARD_W // 2, CARD_H // 2
    for r, w in [(210, 4), (175, 2), (120, 3), (65, 2)]:
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=gold, width=w)

    # Geometric star / compass lines
    draw.line([(cx, cy - 240), (cx, cy + 240)], fill=gold, width=2)
    draw.line([(cx - 240, cy), (cx + 240, cy)], fill=gold, width=2)
    draw.polygon([(cx, cy - 175), (cx + 120, cy), (cx, cy + 175), (cx - 120, cy)], outline=gold, width=3)
    draw.polygon([(cx - 120, cy - 120), (cx + 120, cy - 120), (cx + 120, cy + 120), (cx - 120, cy + 120)], outline=gold, width=2)

    return back


def _compose_3x3_page(
    slot_cards: list[Image.Image],
    page_format: str,
    card_gap: int,
    show_trim_guides: bool,
    background_color: str,
) -> Image.Image:
    if page_format == "US Letter (8.5x11 in @ 300 DPI)":
        PW, PH = 2550, 3300
    else:
        PW, PH = 2480, 3508  # A4 @ 300 DPI

    bg_rgb = (18, 18, 22) if background_color == "Dark Matte (Bleed-Friendly)" else (255, 255, 255)
    tick_col = (130, 130, 140) if background_color == "Dark Matte (Bleed-Friendly)" else (160, 160, 160)

    sheet = Image.new("RGB", (PW, PH), bg_rgb)
    draw = ImageDraw.Draw(sheet)

    grid_w = CARD_W * 3 + card_gap * 2
    grid_h = CARD_H * 3 + card_gap * 2
    x_start = (PW - grid_w) // 2
    y_start = (PH - grid_h) // 2

    for idx in range(min(9, len(slot_cards))):
        card = slot_cards[idx]
        if card is None:
            continue
        r = idx // 3
        c = idx % 3
        x = x_start + c * (CARD_W + card_gap)
        y = y_start + r * (CARD_H + card_gap)

        fitted = ImageOps.fit(card.convert("RGB"), (CARD_W, CARD_H), method=Image.Resampling.LANCZOS)
        sheet.paste(fitted, (x, y))

        if show_trim_guides:
            tick = 16
            # Top-left
            draw.line([(x - tick, y), (x - 3, y)], fill=tick_col, width=2)
            draw.line([(x, y - tick), (x, y - 3)], fill=tick_col, width=2)
            # Top-right
            draw.line([(x + CARD_W + 3, y), (x + CARD_W + tick, y)], fill=tick_col, width=2)
            draw.line([(x + CARD_W, y - tick), (x + CARD_W, y - 3)], fill=tick_col, width=2)
            # Bottom-left
            draw.line([(x - tick, y + CARD_H), (x - 3, y + CARD_H)], fill=tick_col, width=2)
            draw.line([(x, y + CARD_H + 3), (x, y + CARD_H + tick)], fill=tick_col, width=2)
            # Bottom-right
            draw.line([(x + CARD_W + 3, y + CARD_H), (x + CARD_W + tick, y + CARD_H)], fill=tick_col, width=2)
            draw.line([(x + CARD_W, y + CARD_H + 3), (x + CARD_W, y + CARD_H + tick)], fill=tick_col, width=2)

    return sheet


class DNADeckSheetComposer:
    """Composes up to 9 distinct forged cards (or a batch/folder of cards) onto 3x3 300-DPI print sheets."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "print_page_format": ([
                    "A4 (210x297 mm @ 300 DPI)",
                    "US Letter (8.5x11 in @ 300 DPI)",
                ],),
                "fill_empty_slots": ([
                    "Leave Blank",
                    "Repeat Deck Pattern",
                    "Fill with Card Back",
                ],),
                "card_gap_px": ("INT", {"default": 24, "min": 0, "max": 80, "step": 2}),
                "show_trim_guides": ("BOOLEAN", {"default": True, "label_on": "Trim Marks On", "label_off": "Trim Marks Off"}),
                "sheet_background": ([
                    "White (Home Printer)",
                    "Dark Matte (Bleed-Friendly)",
                ],),
            },
            "optional": {
                "card_1": ("IMAGE",),
                "card_2": ("IMAGE",),
                "card_3": ("IMAGE",),
                "card_4": ("IMAGE",),
                "card_5": ("IMAGE",),
                "card_6": ("IMAGE",),
                "card_7": ("IMAGE",),
                "card_8": ("IMAGE",),
                "card_9": ("IMAGE",),
                "card_back": ("IMAGE",),
                "deck_folder_path": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("front_sheets_3x3", "back_sheet_3x3", "deck_manifest")
    FUNCTION = "compose_deck"
    CATEGORY = "ProceduralDNA"

    def compose_deck(
        self,
        print_page_format,
        fill_empty_slots,
        card_gap_px,
        show_trim_guides,
        sheet_background,
        card_1=None,
        card_2=None,
        card_3=None,
        card_4=None,
        card_5=None,
        card_6=None,
        card_7=None,
        card_8=None,
        card_9=None,
        card_back=None,
        deck_folder_path="",
    ):
        collected_cards: list[Image.Image] = []

        for slot in (card_1, card_2, card_3, card_4, card_5, card_6, card_7, card_8, card_9):
            if slot is not None:
                collected_cards.extend(_tensor_to_pil_list(slot))

        if deck_folder_path and deck_folder_path.strip():
            collected_cards.extend(_load_cards_from_folder(deck_folder_path))

        if card_back is not None:
            back_list = _tensor_to_pil_list(card_back)
            back_pil = back_list[0] if back_list else _generate_default_card_back()
        else:
            back_pil = _generate_default_card_back()

        if not collected_cards:
            collected_cards = [back_pil]

        total_input_cards = len(collected_cards)

        # Pad the final page to 9 slots according to fill_empty_slots
        remainder = len(collected_cards) % 9
        if remainder != 0:
            needed = 9 - remainder
            if fill_empty_slots == "Repeat Deck Pattern":
                base_copy = list(collected_cards)
                for i in range(needed):
                    collected_cards.append(base_copy[i % len(base_copy)])
            elif fill_empty_slots == "Fill with Card Back":
                for _ in range(needed):
                    collected_cards.append(back_pil)
            else:
                for _ in range(needed):
                    collected_cards.append(None)

        front_sheets = []
        for page_start in range(0, len(collected_cards), 9):
            chunk = collected_cards[page_start:page_start + 9]
            page_img = _compose_3x3_page(
                slot_cards=chunk,
                page_format=print_page_format,
                card_gap=card_gap_px,
                show_trim_guides=show_trim_guides,
                background_color=sheet_background,
            )
            front_sheets.append(np.array(page_img).astype(np.float32) / 255.0)

        front_batch = torch.from_numpy(np.stack(front_sheets, axis=0))

        # Build matching 3x3 card-back sheet for duplex printing
        back_slots = [back_pil if c is not None else None for c in collected_cards[:9]]
        back_page = _compose_3x3_page(
            slot_cards=back_slots,
            page_format=print_page_format,
            card_gap=card_gap_px,
            show_trim_guides=show_trim_guides,
            background_color=sheet_background,
        )
        back_tensor = torch.from_numpy(np.array(back_page).astype(np.float32) / 255.0).unsqueeze(0)

        manifest = (
            f"Deck Sheet Summary: {total_input_cards} unique card(s) across {len(front_sheets)} sheet(s) | "
            f"Format: {print_page_format} | Empty Slot Mode: {fill_empty_slots}"
        )
        return (front_batch, back_tensor, manifest)