# AoS4 Wahapedia Extractor

Standalone extraction pipeline for converting Wahapedia HTML warscroll pages into the AoS4 Combat Roller JSON format.

## What's inside

- **`factions.toml`** — Single source of truth: lists all factions with slug, display name, and grand alliance. Adding a faction = adding one block.
- **`src/scrape_faction.py`** — Python script (BeautifulSoup) that parses Wahapedia HTML into per-faction intermediate JSON. Supports single-file, batch (`--all`), and validation (`--validate`) modes.
- **`src/download_sources.py`** — Automated HTTP downloader. Fetches Wahapedia warscroll HTML for every faction without local HTML, with polite delays and retry logic.
- **`src/run_pipeline.py`** — One-command orchestrator: download → scrape → validate → merge → compare → deploy → verify.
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

After a new battlescroll or battletome, re-download every page first:

```bash
python3 src/run_pipeline.py --refresh
```

Steps:
1. **Download** pages that are missing locally (all of them with `--refresh`)
2. **Scrape** each page into `samples/units/<slug>.json`
3. **Validate** stats, dice expressions, and that most units in a faction have weapons
4. **Merge** everything into a single `units.json`
5. **Compare** with the app's current data: lists added, removed and changed units
6. **Deploy** to the app's `resources/units.json`
7. **Verify** with `cargo test` in the app, restoring the previous data on failure

The run stops at the first failed step with a non-zero exit code, and the app keeps its current data. It also stops if a faction loses more than 20% of its units or weapons.

### Common Options

```bash
python3 src/run_pipeline.py --skip-deploy      # preview the changes only
python3 src/run_pipeline.py --skip-download    # offline, cached pages only
python3 src/run_pipeline.py --validate-only    # stop after validation
python3 src/run_pipeline.py --allow-shrink     # accept a large, real loss of units
python3 src/run_pipeline.py --app-root <path>  # app is not in ../
```

### Tests

```bash
python3 -m unittest discover tests
```

## Adding a New Faction

1. Add one block to `factions.toml`:
   ```toml
   [[factions]]
   slug = "new-faction-slug"
   name = "New Faction Name"
   alliance = "Order"
   ```
2. Run `python3 src/run_pipeline.py`
3. Review the listed changes and any skipped weapons.

The downloader warns about factions that Wahapedia links to but `factions.toml` lacks.
Set `page = false` for entries without a Wahapedia page; their JSON in `samples/units/` is kept as is.

The `slug` must match the Wahapedia URL slug: `https://wahapedia.ru/aos4/factions/<slug>/warscrolls.html`. If a faction lives at another URL, add `url = "https://..."` to its block (Endless Spells uses this).

## Manual Step-by-Step (if needed)

### Download HTML sources

```bash
# All factions without local HTML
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
- Renames duplicate IDs (`u1` → `u1_2`), e.g. for units shared by several factions

## Factions

See `factions.toml` for the complete list. Currently 29 factions tracked (legion-of-the-first-prince excluded as it reprints duplicates from parent Chaos factions).

## JSON Schema

See [`docs/SCHEMA.md`](docs/SCHEMA.md) for the exact field definitions, types, and conversion rules.

## License

Internal tooling for the AoS4 Combat Roller project.