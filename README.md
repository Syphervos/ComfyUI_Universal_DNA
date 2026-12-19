# ComfyUI Universal DNA (`ComfyUI_Universal_DNA`)

**Deterministic Genetics, Cross-Breeding, 3D Asset Framing, and Playable Card Forge for ComfyUI.**

Instead of relying on random prompt roulette, **ComfyUI_Universal_DNA** models real biological inheritance—**Mendelian dominance**, **Codominant hybrid blending**, **Polygenic continuous sliders**, **Chromosomal Linkage Groups**, and **Recessive Epistasis mutations**—so every generated creature, weapon, relic, plant, or Aether conduit has a reproducible genetic string (`active_dna`) that drives both its visual appearance and its playable game stats.

[![Support SypherVos on Ko-fi](https://ko-fi.com)](https://ko-fi.com)

---

## 🧩 Included Custom Nodes

### 1. **Universal DNA Sequence Decoder**
Decodes structured DNA strings (e.g., `TYPE:SD|MAT:OC|GUARD:dragon_fangs`) into deterministic prompts and locked seeds.
* **Inputs:** `schema_file`, `render_mode` (`Scene / Art Mode` or `3D Asset (TRELLIS)`), `random_sequence`, `random_seed`, `dna_sequence`, `override_subject`, and optional `schema_override`.
* **Outputs:** `positive_prompt`, `negative_prompt`, `genetic_seed`, `decoded_summary`, `active_dna`.

### 2. **DNA Schema Builder**
Architects complete, validated genetic `.json` schemas from a plain-English theme description via a local LLM.
* **Inputs:** `schema_filename`, `theme_description`, `num_loci` (`3–10`), `asset_framing`, `api_url`, `model_name`, `temperature`, `seed`.
* **Outputs:** `saved_schema_file` (wires into `schema_override`), `starter_dna`, `generated_json_preview`.

### 3. **Universal DNA Sequence Breeder**
Cross-breeds `parent_a_dna` and `parent_b_dna` using Mendelian inheritance, chromosomal linkage groups, polygenic blending, and mutation rolls.
* **Inputs:** `schema_file`, `parent_a_dna`, `parent_b_dna`, `mutation_rate`, `crossover_bias`, `breeding_seed`, `respect_locks` (`!`), and optional `schema_override`.
* **Outputs:** `offspring_dna`, `lineage_report`.

### 4. **Image to DNA Genome Allocator**
Analyzes an input image using a vision-capable local LLM and maps its visual traits to the closest alleles in your selected schema.
* **Inputs:** `image`, `schema_file`, `api_url`, `model_name`, `lock_detected_traits`, and optional `schema_override`.
* **Outputs:** `allocated_dna`, `analysis_notes`.

### 5. **DNA Card Forger**
Renders print-ready 750×1050 trading cards, mana/resource conduits, tabletop RPG codex cards, and 300 DPI 3×3 print sheets directly from your artwork and `active_dna`.
* **Inputs:** `artwork_image`, `schema_file`, `active_dna`, `card_template` (`Arcane TCG Card`, `Aether Resource Card`, `Tabletop Codex Card`, `Collector Lore Plaque`), `rules_display` (`Playable Game Rules` or `Genetic Trait Readout`), `affinity_theme`, `card_title` (`AUTO`), `card_subtitle`, `custom_lore` (`AUTO`), `show_dna_footer`, `print_page_format` (`A4` or `US Letter`), and optional `schema_override`.
* **Outputs:** `single_card`, `print_sheet_3x3`, `card_stats_summary`.

### 6. **DNA Deck Sheet Composer (3x3 Multi-Card)**
Lays out up to **9 distinct cards** (creatures, weapons, relics, and Aether conduits) onto 300 DPI print-ready sheets with precision crop marks and aligned duplex card backs.
* **Inputs:** `print_page_format` (`A4` or `US Letter`), `fill_empty_slots` (`Leave Blank`, `Repeat Deck Pattern`, `Fill with Card Back`), `card_gap_px`, `show_trim_guides`, `sheet_background` (`White (Home Printer)` or `Dark Matte (Bleed-Friendly)`), and optional `card_1`–`card_9`, `card_back`, `deck_folder_path`.
* **Outputs:** `front_sheets_3x3`, `back_sheet_3x3`, `deck_manifest`.

---

## 🧬 DNA Syntax Quick Reference

* **Standard Locus:** `LOCUS:ALLELE` (e.g., `WNG:AB|SHL:Dd|SCALE:1.25|MUT:plasma_vents`)
* **Gene Lock (`!`):** Appending `!` (e.g., `CORE:amethyst_geode!`) forces the Breeder to pass that exact trait to offspring unchanged.
* **Custom Trait Override (`~`):** Prefixing with `~` (e.g., `HORN:~"twin spiraled obsidian horns"`) injects a custom visual override directly into the prompt and card readout.

---

## 🚀 Quick Start Workflow

1. **Select or Create a Schema:** Choose an existing `.json` file in `schemas/` (including `aether_conduits.json` for mana/resource cards) via **Universal DNA Sequence Decoder**, or generate a new one with **DNA Schema Builder** and wire `saved_schema_file` → `schema_override`.
2. **Generate a Specimen:** Leave `random_sequence` **ON** and queue a prompt to produce an asset along with its `active_dna` and locked `genetic_seed`.
3. **Breed Offspring:** Wire two specimens' `active_dna` outputs into **Universal DNA Sequence Breeder**, then wire `offspring_dna` back into the Decoder (with `random_sequence` **OFF**) to visualize the child.
4. **Forge Playable Cards:** Connect your generated image and `active_dna` to **DNA Card Forger** with `card_title` and `custom_lore` set to `AUTO` to generate individual cards (`Arcane TCG Card`, `Aether Resource Card`, `Tabletop Codex Card`, or `Collector Lore Plaque`).
5. **Compose a 9-Card Deck Sheet:** Wire up to 9 forged cards into **DNA Deck Sheet Composer (3x3 Multi-Card)** (or point `deck_folder_path` to your saved card folder) to export 300 DPI `front_sheets_3x3` and `back_sheet_3x3` print sheets.

---

## 📦 Installation

1. Clone into your `ComfyUI/custom_nodes/` folder:
   ```bash
   cd ComfyUI/custom_nodes
   git clone https://github.com
   ```
2. Install dependencies if needed:
   ```bash
   pip install -r ComfyUI_Universal_DNA/requirements.txt
   ```
3. Restart **ComfyUI**. All nodes appear under the **`ProceduralDNA`** category.

---

## 📄 License
MIT License — free for personal and commercial game development, tabletop publishing, and procedural asset pipelines.
