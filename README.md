# AoS4 Wahapedia Extractor

This repository contains the standalone extraction pipeline for converting Wahapedia HTML warscroll pages into the AoS4 Combat Roller JSON format.

## What's inside

- **`src/scrape_faction.py`** — Python script using BeautifulSoup to parse Wahapedia HTML directly into per-faction intermediate JSON.
- **`src/convert/`** — Rust CLI tool that merges all intermediate JSON files into a single `units.json`.
- **`docs/SCHEMA.md`** — JSON schema reference for unit and weapon data.
- **`samples/units/`** — Sample intermediate JSON outputs for 7 factions.

## Requirements

- Python 3.10+
- `beautifulsoup4` and `lxml`:
  ```bash
  pip install beautifulsoup4 lxml
  ```
- Rust toolchain (for the merger)

## Setup

1. Download the Wahapedia HTML warscroll pages for the factions you want.
2. Place them in `samples/sources/` (e.g. `samples/sources/WarscrollsSkaven.html`).

   > **Note:** HTML source files are excluded from Git via `.gitignore`.

## Usage

### Step 1 — Scrape HTML to intermediate JSON

```bash
python3 src/scrape_faction.py samples/sources/WarscrollsSkaven.html
```

This writes `samples/units/skaven.json`. Repeat for each faction:

```bash
python3 src/scrape_faction.py samples/sources/WarscrollsNighthaunt.html
python3 src/scrape_faction.py samples/sources/WarscrollsSylvaneth.html
python3 src/scrape_faction.py samples/sources/WarscrollsKhardonOverlord.html
python3 src/scrape_faction.py samples/sources/WarscrollsKruleboyz.html
python3 src/scrape_faction.py samples/sources/WarscrollsSoD.html
python3 "src/scrape_faction.py" "samples/sources/Endless Spells.html"
```

### Step 2 — Merge intermediates into final `units.json`

```bash
cd src/convert
cargo run --release -- --input-dir ../../samples/units --output ../../units.json
```

The merger:
- Validates each file against the shared `Unit`/`Weapon` models
- Sorts files alphabetically
- Detects and renames duplicate IDs (`u1` → `u1_2`)

## JSON Schema

See [`docs/SCHEMA.md`](docs/SCHEMA.md) for the exact field definitions, types, and conversion rules.

## Output format

The final `units.json` (and each intermediate file) has this top-level structure:

```json
{
  "units": [
    {
      "id": "clawlord_on_gnawbeast",
      "name": "Clawlord on Gnaw-beast",
      "faction": "Skaven",
      "save": 4,
      "ward": null,
      "weapons": [ ... ]
    }
  ]
}
```

## License

Internal tooling for the AoS4 Combat Roller project.
