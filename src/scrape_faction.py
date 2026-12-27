#!/usr/bin/env python3
"""Scrape Wahapedia HTML warscrolls directly into AoS4 Combat Roller JSON.

This is the config-driven, batch-capable scraper. It reads factions.toml to
resolve faction metadata (display name, slug, source HTML filename) and writes
slug-based intermediate JSON files to samples/units/.

Modes:
  Single file:   python3 src/scrape_faction.py samples/sources/skaven.html
  Batch (--all): python3 src/scrape_faction.py --all
  Validate:      python3 src/scrape_faction.py --validate

Key HTML patterns (Wahapedia AoS4 warscroll pages):
- Datasheet container: <div class="datasheet pagebreak">
- Unit name: <div class="wsHeaderIn">
- Stats: <div class="AoS_profile"> / <div class="AoS_profile_Ward"> / <div class="AoS_profile_ES_Ward">
- Save: <div class="wsSave">4+</div>
- Ward: <div class="wsWard">5+</div> (absent = no ward)
- Weapons: <div class="wsTable"> -> <table class="wTable"> -> <tbody> blocks
  * Header tbody: <tr class="wsHeaderRow"> with "RANGED WEAPONS" or "MELEE WEAPONS"
  * Data tbody: name row + stats row
- Rend in HTML is stored as a POSITIVE number (e.g. "1" means -1). The script negates it.
- Crit abilities in bracketed text: [Crit (Auto-wound)], [Crit (Mortal)], [Crit (2 Hits)]

Requires Python 3.11+ (uses stdlib tomllib).
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field

from bs4 import BeautifulSoup

try:
    import tomllib
except ModuleNotFoundError:
    print("Error: Python 3.11+ is required (stdlib tomllib not found).", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXTRACTOR_ROOT = os.path.dirname(SCRIPT_DIR)
CONFIG_PATH = os.path.join(EXTRACTOR_ROOT, "factions.toml")
SOURCES_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "sources")
UNITS_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "units")


@dataclass
class FactionConfig:
    slug: str
    name: str
    alliance: str
    html_file: str = ""
    url: str = ""
    page: bool = True

    @property
    def source_html_path(self) -> str:
        filename = self.html_file or f"{self.slug}.html"
        return os.path.join(SOURCES_DIR, filename)

    @property
    def output_json_path(self) -> str:
        return os.path.join(UNITS_DIR, f"{self.slug}.json")


@dataclass
class ScrapeReport:
    """Accumulates warnings and stats for a single faction scrape."""
    faction: str
    units_extracted: int = 0
    units_dropped_no_save: int = 0
    weapons_with_stat_fallback: int = 0
    weapons_skipped: int = 0
    warnings: list[str] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        print(f"  [{self.faction}] WARN: {msg}", file=sys.stderr)


def load_factions() -> list[FactionConfig]:
    """Load all factions from factions.toml, sorted by alliance then name."""
    with open(CONFIG_PATH, "rb") as f:
        data = tomllib.load(f)
    factions = []
    for entry in data.get("factions", []):
        factions.append(
            FactionConfig(
                slug=entry["slug"],
                name=entry["name"],
                alliance=entry["alliance"],
                html_file=entry.get("html_file", ""),
                url=entry.get("url", ""),
                page=entry.get("page", True),
            )
        )
    return factions


def find_faction_by_html(filename: str, factions: list[FactionConfig]) -> FactionConfig | None:
    """Match a source HTML filename to a faction config entry."""
    basename = os.path.basename(filename)
    for fc in factions:
        if fc.html_file and fc.html_file == basename:
            return fc
        if (fc.html_file or f"{fc.slug}.html") == basename:
            return fc
    return None


# ---------------------------------------------------------------------------
# Parsing helpers (preserved from original, with fallback tracking)
# ---------------------------------------------------------------------------

def generate_id(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", name.strip().lower()).strip("_")


def parse_stat_value(text: str) -> int | None:
    text = text.strip().rstrip("+").rstrip("-")
    if text == "-" or text == "":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def parse_rend(text: str) -> int:
    text = text.strip()
    if text == "-" or text == "":
        return 0
    val = parse_stat_value(text)
    if val is None:
        return 0
    if val > 0:
        return -val
    return val


def extract_unit_name(datasheet) -> str | None:
    header_in = datasheet.find("div", class_="wsHeaderIn")
    if not header_in:
        return None
    return header_in.get_text(separator=" ", strip=True)


def extract_save_ward(datasheet) -> tuple[int | None, int | None]:
    profile = datasheet.find(
        "div",
        class_=lambda c: (
            c
            and (
                "AoS_profile" in c
                or "AoS_profile_Ward" in c
                or "AoS_profile_ES_Ward" in c
            )
        ),
    )
    if not profile:
        return None, None
    save_div = profile.find("div", class_="wsSave")
    ward_div = profile.find("div", class_="wsWard")
    save = parse_stat_value(save_div.get_text(strip=True)) if save_div else None
    ward = parse_stat_value(ward_div.get_text(strip=True)) if ward_div else None
    return save, ward


def bracket_items(name_text: str) -> list[str]:
    """Abilities written in brackets, with comma-separated entries split out."""
    return [
        item.strip()
        for tag in re.findall(r"\[(.*?)\]", name_text)
        for item in tag.split(",")
        if item.strip()
    ]


def parse_crit(name_text: str) -> dict | None:
    for ability_text in bracket_items(name_text):
        if "Crit (Auto-wound)" in ability_text:
            return {"type": "auto_wound"}
        if "Crit (Mortal)" in ability_text:
            return {"type": "mortal_wounds", "value": None}
        if "Crit (2 Hits)" in ability_text or "Crit (Extra Hit)" in ability_text:
            return {"type": "extra_hit"}
    return None


def parse_ability(name_text: str) -> str | None:
    """Other bracketed abilities, kept as text and not applied automatically."""
    parts = [
        item
        for item in bracket_items(name_text)
        if "crit (" not in item.lower() and item.lower() != "companion"
    ]
    return ", ".join(parts) or None


def is_companion(name_text: str) -> bool:
    return any(item.lower() == "companion" for item in bracket_items(name_text))


# Known weapon overrides for weapons whose stats are described in an ability
# block rather than the stat table (colspan "See below" pattern).
# Keyed by weapon name; each value is a dict of stat overrides.
WEAPON_OVERRIDES: dict[str, dict] = {
    "Warp Lightning Blast": {
        "range": '20"',
        "attack": "2D6",
        "to_hit": 4,
        "to_wound": 2,
        "rend": 0,
        "damage": "1",
        "mortal_on_hit": True,
    },
    "Cometstrike Sceptre": {
        "range": '18"',
        "attack": "1",
        "to_hit": 2,
        "to_wound": 4,
        "rend": 0,
        "damage": "D3",
        "mortal_on_hit": True,
    },
    "Searing Beam of Light": {
        "range": '24"',
        "attack": "1",
        "to_hit": 2,
        "to_wound": 4,
        "rend": 0,
        "damage": "D3",
        "mortal_on_hit": True,
    },
}


def parse_weapon_data_tbody(tbody, weapon_type: str, report: ScrapeReport) -> dict | None:
    rows = tbody.find_all("tr", recursive=False)
    if len(rows) < 2:
        return None

    name_row = rows[0]
    stats_row = rows[1]

    name_td = name_row.find("td", recursive=False)
    if not name_td:
        return None
    name_text = name_td.get_text(separator=" ", strip=True)
    weapon_name = re.sub(r"\s*\[.*?\]\s*", "", name_text).strip()
    crit = parse_crit(name_text)
    ability = parse_ability(name_text)
    companion = is_companion(name_text)

    stat_cells = stats_row.find_all("td", recursive=False)
    cell_texts = [cell.get_text(separator=" ", strip=True) for cell in stat_cells]
    non_empty = [t for t in cell_texts if t]

    min_expected = 7 if weapon_type == "ranged" else 6

    # Check for weapon-specific overrides (stats described in abilities)
    if weapon_name in WEAPON_OVERRIDES and len(non_empty) < min_expected:
        override = WEAPON_OVERRIDES[weapon_name]
        result = {
            "name": weapon_name,
            "range": override.get("range") if weapon_type == "ranged" else None,
            "attack": override.get("attack", "1"),
            "to_hit": override.get("to_hit", 4),
            "to_wound": override.get("to_wound", 4),
            "rend": override.get("rend", 0),
            "damage": override.get("damage", "1"),
            "crit_hit": crit,
            "companion": companion,
        }
        if override.get("mortal_on_hit"):
            result["mortal_on_hit"] = True
        if ability:
            result["ability"] = ability
        return result

    if len(non_empty) < min_expected:
        report.warn(
            f"unexpected stat count {len(non_empty)} (expected >= {min_expected}) "
            f"for weapon '{weapon_name}' (type={weapon_type})"
        )
        report.weapons_skipped += 1
        return None

    if weapon_type == "ranged":
        range_val = non_empty[-6]
        attacks = non_empty[-5]
        to_hit = non_empty[-4]
        to_wound = non_empty[-3]
        rend = non_empty[-2]
        damage = non_empty[-1]
    else:
        range_val = None
        attacks = non_empty[-5]
        to_hit = non_empty[-4]
        to_wound = non_empty[-3]
        rend = non_empty[-2]
        damage = non_empty[-1]

    to_hit_val = parse_stat_value(to_hit)
    to_wound_val = parse_stat_value(to_wound)
    rend_val = parse_rend(rend)

    # Track stat fallbacks — don't silently default to 7
    used_fallback = False
    if to_hit_val is None:
        to_hit_val = 7
        used_fallback = True
        report.warn(f"weapon '{weapon_name}': to_hit fell back to 7 (source: '{to_hit}')")
    if to_wound_val is None:
        to_wound_val = 7
        used_fallback = True
        report.warn(f"weapon '{weapon_name}': to_wound fell back to 7 (source: '{to_wound}')")
    if used_fallback:
        report.weapons_with_stat_fallback += 1

    result = {
        "name": weapon_name,
        "range": range_val,
        "attack": attacks,
        "to_hit": to_hit_val,
        "to_wound": to_wound_val,
        "rend": rend_val,
        "damage": damage,
        "crit_hit": crit,
        "companion": companion,
    }
    if ability:
        result["ability"] = ability
    return result


def extract_weapons(datasheet, report: ScrapeReport) -> list[dict]:
    weapons = []
    tables = datasheet.find_all("table", class_="wTable")
    for table in tables:
        current_type = None
        # Raw Wahapedia HTML puts header rows directly under <table>, while a
        # browser-saved page wraps them in <tbody>. Accept both layouts.
        for block in table.find_all(["tr", "tbody"], recursive=False):
            header_row = (
                block
                if block.name == "tr"
                else block.find("tr", class_="wsHeaderRow", recursive=False)
            )
            if header_row and "wsHeaderRow" in header_row.get("class", []):
                header_text = header_row.get_text(separator=" ", strip=True).upper()
                if "RANGED" in header_text:
                    current_type = "ranged"
                elif "MELEE" in header_text:
                    current_type = "melee"
                continue
            if block.name != "tbody" or current_type is None:
                continue
            weapon = parse_weapon_data_tbody(block, current_type, report)
            if weapon:
                weapons.append(weapon)
    return weapons


# ---------------------------------------------------------------------------
# Core scraping
# ---------------------------------------------------------------------------

def parse_html_file(filepath: str, faction_name: str, report: ScrapeReport) -> list[dict]:
    with open(filepath, "r", encoding="utf-8") as f:
        soup = BeautifulSoup(f, "html.parser")

    units = []
    datasheets = soup.find_all(
        "div", class_=lambda c: c and "datasheet" in c and "pagebreak" in c
    )

    for ds in datasheets:
        name = extract_unit_name(ds)
        if not name:
            continue
        save, ward = extract_save_ward(ds)
        if save is None:
            report.units_dropped_no_save += 1
            continue
        weapons = extract_weapons(ds, report)
        units.append(
            {
                "id": generate_id(name),
                "name": name,
                "faction": faction_name,
                "save": save,
                "ward": ward,
                "weapons": weapons,
            }
        )
    return units


def scrape_faction(fc: FactionConfig) -> ScrapeReport:
    """Scrape a single faction and write its intermediate JSON."""
    report = ScrapeReport(faction=fc.slug)
    html_path = fc.source_html_path

    if not os.path.isfile(html_path):
        print(f"  SKIP {fc.slug}: source HTML not found at {html_path}", file=sys.stderr)
        return report

    units = parse_html_file(html_path, fc.name, report)
    report.units_extracted = len(units)

    out_path = fc.output_json_path
    if not units:
        report.warn(f"no units found, keeping existing {os.path.basename(out_path)}")
        return report

    # Write beside the target, then rename, so an interrupted run never leaves
    # a truncated file behind.
    os.makedirs(UNITS_DIR, exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump({"units": units}, f, indent=2)
    os.replace(tmp_path, out_path)

    status = "OK"
    if report.units_dropped_no_save > 0:
        status += f", {report.units_dropped_no_save} dropped (no save)"
    if report.weapons_with_stat_fallback > 0:
        status += f", {report.weapons_with_stat_fallback} stat fallbacks"
    if report.weapons_skipped > 0:
        status += f", {report.weapons_skipped} weapons skipped"

    print(f"  Extracted {len(units):3d} units from {fc.slug:30s} -> {os.path.basename(out_path)}  [{status}]")
    return report


# ---------------------------------------------------------------------------
# Validation mode
# ---------------------------------------------------------------------------

ID_PATTERN = re.compile(r"^[a-z0-9_]+$")
# Dice expressions the app can roll. Anything else silently becomes 1 there.
DICE_PATTERN = re.compile(r"^(\d+|\d*D[36]([+-]\d+)?)$")
# Terrain and manifestations have no weapons, but most units in a faction do.
MAX_WEAPONLESS_RATIO = 0.5


def validate_intermediate(filepath: str) -> list[str]:
    """Validate a single intermediate JSON file against the schema checklist."""
    errors = []
    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    if "units" not in data:
        return [f"{filepath}: missing top-level 'units' key"]
    units = data["units"]
    if not isinstance(units, list):
        return [f"{filepath}: 'units' is not a list"]

    for i, unit in enumerate(units):
        ctx = f"{filepath}: unit[{i}] '{unit.get('name', '?')}'"
        for field_name in ("id", "name", "faction", "save", "ward", "weapons"):
            if field_name not in unit:
                errors.append(f"{ctx}: missing field '{field_name}'")
        uid = unit.get("id", "")
        if not ID_PATTERN.match(str(uid)):
            errors.append(f"{ctx}: invalid id '{uid}' (must be lowercase snake_case)")
        save = unit.get("save")
        if not isinstance(save, int) or save < 2 or save > 7:
            errors.append(f"{ctx}: invalid save {save} (must be int 2-7)")
        ward = unit.get("ward")
        if ward is not None and (not isinstance(ward, int) or ward < 2 or ward > 7):
            errors.append(f"{ctx}: invalid ward {ward} (must be int 2-7 or null)")
        for j, weapon in enumerate(unit.get("weapons", [])):
            wctx = f"{ctx}: weapon[{j}] '{weapon.get('name', '?')}'"
            for wf in ("name", "range", "attack", "to_hit", "to_wound", "rend", "damage", "crit_hit"):
                if wf not in weapon:
                    errors.append(f"{wctx}: missing field '{wf}'")
            to_hit = weapon.get("to_hit")
            if not isinstance(to_hit, int) or to_hit < 2 or to_hit > 6:
                errors.append(f"{wctx}: to_hit {to_hit} out of range (2-6)")
            to_wound = weapon.get("to_wound")
            if not isinstance(to_wound, int) or to_wound < 2 or to_wound > 6:
                errors.append(f"{wctx}: to_wound {to_wound} out of range (2-6)")
            rend = weapon.get("rend")
            if not isinstance(rend, int) or rend > 0:
                errors.append(f"{wctx}: rend {rend} must be <= 0")
            for wf in ("attack", "damage"):
                if not DICE_PATTERN.match(str(weapon.get(wf, ""))):
                    errors.append(f"{wctx}: {wf} {weapon.get(wf)!r} is not a dice expression")

    weaponless = sum(1 for unit in units if not unit.get("weapons"))
    if not units:
        errors.append(f"{filepath}: no units")
    elif weaponless / len(units) > MAX_WEAPONLESS_RATIO:
        errors.append(
            f"{filepath}: {weaponless} of {len(units)} units have no weapons "
            "(has the page layout changed?)"
        )

    return errors


def run_validate() -> int:
    """Validate all intermediate JSON files in samples/units/. Returns exit code."""
    if not os.path.isdir(UNITS_DIR):
        print(f"Error: {UNITS_DIR} does not exist", file=sys.stderr)
        return 1

    json_files = sorted(
        f for f in os.listdir(UNITS_DIR) if f.endswith(".json")
    )
    if not json_files:
        print("No intermediate JSON files found to validate.", file=sys.stderr)
        return 1

    total_errors = 0
    total_units = 0
    for fname in json_files:
        fpath = os.path.join(UNITS_DIR, fname)
        with open(fpath, "r", encoding="utf-8") as f:
            data = json.load(f)
        unit_count = len(data.get("units", []))
        total_units += unit_count
        errors = validate_intermediate(fpath)
        status = "OK" if not errors else f"{len(errors)} ERRORS"
        print(f"  {fname:40s} {unit_count:4d} units  [{status}]")
        for err in errors:
            print(f"    ERROR: {err}", file=sys.stderr)
            total_errors += 1

    print(f"\nValidation complete: {len(json_files)} files, {total_units} units, {total_errors} errors")
    return 1 if total_errors else 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def run_single(html_path: str) -> int:
    """Single-file mode: scrape one HTML file (backward compatible)."""
    factions = load_factions()
    fc = find_faction_by_html(html_path, factions)
    if fc is None:
        basename = os.path.basename(html_path)
        print(f"Error: no faction in factions.toml matches '{basename}'", file=sys.stderr)
        print("Available factions (by html_file):", file=sys.stderr)
        for f in factions:
            print(f"  {f.html_file or f.slug + '.html':40s} -> {f.slug}", file=sys.stderr)
        return 1
    report = scrape_faction(fc)
    if report.units_extracted == 0:
        print(f"Warning: 0 units extracted from {fc.slug}", file=sys.stderr)
        return 1
    return 0


def run_all() -> int:
    """Batch mode: scrape every faction with source HTML. Returns exit code."""
    factions = load_factions()
    os.makedirs(UNITS_DIR, exist_ok=True)

    scraped = 0
    skipped = 0
    total_units = 0
    total_warnings = 0
    reports: list[ScrapeReport] = []
    missing: list[str] = []

    for fc in factions:
        html_path = fc.source_html_path
        if not os.path.isfile(html_path):
            skipped += 1
            if fc.page:
                missing.append(fc.slug)
            continue
        report = scrape_faction(fc)
        reports.append(report)
        scraped += 1
        total_units += report.units_extracted
        total_warnings += len(report.warnings)

    print(f"\nBatch complete: {scraped} scraped, {skipped} skipped (no HTML), {total_units} total units")
    if total_warnings:
        print(f"  {total_warnings} warnings total — review stderr output above")

    # Print factions with 0 units (likely HTML structure issues)
    zero_factions = [r for r in reports if r.units_extracted == 0]
    if zero_factions:
        print(f"\n  WARNING: {len(zero_factions)} faction(s) produced 0 units:", file=sys.stderr)
        for r in zero_factions:
            print(f"    - {r.faction}", file=sys.stderr)
    if missing:
        print(f"\n  WARNING: no source HTML for: {', '.join(missing)}", file=sys.stderr)

    return 1 if zero_factions or missing else 0


def main():
    args = sys.argv[1:]

    if not args:
        print(f"Usage: {sys.argv[0]} <html_file> | --all | --validate", file=sys.stderr)
        print("  <html_file>  Scrape a single faction HTML file", file=sys.stderr)
        print("  --all        Scrape all factions listed in factions.toml", file=sys.stderr)
        print("  --validate   Validate all intermediate JSON files in samples/units/", file=sys.stderr)
        sys.exit(1)

    if args[0] == "--all":
        sys.exit(run_all())
    elif args[0] == "--validate":
        sys.exit(run_validate())
    elif args[0] in ("-h", "--help"):
        print(f"Usage: {sys.argv[0]} <html_file> | --all | --validate")
        sys.exit(0)
    else:
        sys.exit(run_single(args[0]))


if __name__ == "__main__":
    main()