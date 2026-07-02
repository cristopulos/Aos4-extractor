# AoS4 Wahapedia Extractor

Standalone extraction pipeline for converting Wahapedia HTML warscroll pages into the AoS4 Combat Roller JSON format.

## What's inside

- **`factions.toml`** — Single source of truth: lists all factions with slug, display name, grand alliance, and done-status. Adding a faction = adding one block.
- **`src/scrape_faction.py`** — Python script (BeautifulSoup) that parses Wahapedia HTML into per-faction intermediate JSON. Supports single-file, batch (`--all`), and validation (`--validate`) modes.
- **`src/download_sources.py`** — Automated HTTP downloader. Fetches Wahapedia warscroll HTML for all pending factions with polite delays and retry logic.
- **`src/run_pipeline.py`** — One-command orchestrator: download → clean → scrape → validate → merge → deploy.
- **`src/convert/`** — Rust CLI tool that merges all intermediate JSON files into a single `units.json` with per-faction summary output.
- **`docs/SCHEMA.md`** — JSON schema reference for unit and weapon data.
- **`samples/units/`** — Intermediate JSON outputs (one file per faction, slug-named).

## Requirements

- Python 3.11+ (uses stdlib `tomllib`)
- `beautifulsoup4` and `lxml`:
  ```bash
  pip install -r requirements.txt
  ```
- Rust toolchain (for the merger)

## Quick Start (One Command)

From the `aos4-extractor/` directory:

```bash
python3 src/run_pipeline.py
```

This runs the full pipeline:
1. **Download** HTML for all pending factions from Wahapedia
2. **Clean** the intermediate JSON directory (prevents old/new filename mixing)
3. **Scrape** each HTML file into intermediate JSON
4. **Validate** all intermediates against the schema
5. **Merge** all intermediates into a single `units.json`
6. **Deploy** the merged file to the app's `resources/units.json`
7. **Verify** by running `cargo test` in the app

### Common Options

```bash
# Skip download (use existing HTML files in samples/sources/)
python3 src/run_pipeline.py --skip-download

# Skip deploy (leave merged JSON in aos4-extractor/units.json)
python3 src/run_pipeline.py --skip-deploy

# Scrape + validate only, no merge/deploy
python3 src/run_pipeline.py --validate-only

# Override app root directory
python3 src/run_pipeline.py --app-root /path/to/Rolling\ tool
```

## Adding a New Faction

1. Add one block to `factions.toml`:
   ```toml
   [[factions]]
   slug = "new-faction-slug"
   name = "New Faction Name"
   alliance = "Order"
   done = false
   ```
2. Run `python3 src/run_pipeline.py`
3. Review the output for warnings (0-unit factions, stat fallbacks)
4. Done.

The `slug` must match the Wahapedia URL slug: `https://wahapedia.ru/aos4/factions/<slug>/warscrolls.html`

## Manual Step-by-Step (if needed)

### Download HTML sources

```bash
# All pending factions
python3 src/download_sources.py --all

# Single faction
python3 src/download_sources.py --slug skaven

# Re-download even if file exists
python3 src/download_sources.py --all --force

# Retry previously failed downloads
python3 src/download_sources.py --retry-failed
```

HTML files are saved to `samples/sources/<slug>.html` (gitignored).

### Scrape HTML to intermediate JSON

```bash
# Single file (backward-compatible)
python3 src/scrape_faction.py samples/sources/WarscrollsSkaven.html

# All factions with HTML present
python3 src/scrape_faction.py --all

# Validate existing intermediates
python3 src/scrape_faction.py --validate
```

This writes slug-named JSON files to `samples/units/` (e.g. `kharadron-overlords.json`).

### Merge intermediates into final units.json

```bash
cd src/convert
cargo run --release -- --input-dir ../../samples/units --output ../../units.json --output-summary
```

The `--output-summary` flag prints a per-faction unit count table.

The merger:
- Validates each file against the shared `Unit`/`Weapon` models
- Warns on out-of-range stats (to_hit/to_wound outside 2-6, positive rend, invalid save/ward)
- Sorts files alphabetically
- Detects and renames duplicate IDs (`u1` → `u1_2`)

## Factions

See `factions.toml` for the complete list. Currently 28 factions tracked (legion-of-the-first-prince excluded as it reprints duplicates from parent Chaos factions).

## JSON Schema

See [`docs/SCHEMA.md`](docs/SCHEMA.md) for the exact field definitions, types, and conversion rules.

## License

Internal tooling for the AoS4 Combat Roller project.