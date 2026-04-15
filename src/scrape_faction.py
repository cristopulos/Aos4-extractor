#!/usr/bin/env python3
"""Scrape Wahapedia HTML warscrolls directly into AoS4 Combat Roller JSON.

This script replaces the old manual markdown -> JSON pipeline.
It parses Wahapedia HTML directly using BeautifulSoup and extracts:
- Unit name, save, ward
- Weapon profiles (range, attacks, hit, wound, rend, damage, crit effects)

Key HTML patterns this relies on (Wahapedia AoS4 warscroll pages):
- Datasheet container: <div class="datasheet pagebreak">
- Unit name: <div class="wsHeaderIn"> (sometimes with <div class="wsAddName"> inside)
- Stats: <div class="AoS_profile"> / <div class="AoS_profile_Ward"> / <div class="AoS_profile_ES_Ward">
- Save: <div class="wsSave">4+</div>
- Ward: <div class="wsWard">5+</div> (absent = no ward)
- Weapons: <div class="wsTable"> -> <table class="wTable"> -> <tbody> blocks
  * Header tbody has <tr class="... wsHeaderRow"> with "RANGED WEAPONS" or "MELEE WEAPONS"
  * Data tbody has two rows:
    1. Name row: <tr class="wsDataRow wsDataRow_short"><td colspan="N">Name [abilities]</td></tr>
    2. Stats row: <tr class="wsDataRow dsColorFr..."> with cells for stats
- Rend in HTML is stored as a POSITIVE number (e.g. "1" means -1). The script negates it.
- Crit abilities appear in the name row inside brackets:
  [Crit (Auto-wound)] -> {"type": "auto_wound"}
  [Crit (Mortal)]     -> {"type": "mortal_wounds", "value": null}
  [Crit (2 Hits)]     -> {"type": "extra_hit"}
"""

import json
import os
import re
import sys

from bs4 import BeautifulSoup


def faction_from_filename(filename: str) -> str:
    mapping = {
        "WarscrollsSkaven.html": "Skaven",
        "WarscrollsNighthaunt.html": "Nighthaunt",
        "WarscrollsSylvaneth.html": "Sylvaneth",
        "WarscrollsKhardonOverlord.html": "Kharadron Overlords",
        "WarscrollsKruleboyz.html": "Kruleboyz",
        "WarscrollsSoD.html": "Slaves to Darkness",
        "Endless Spells.html": "Endless Spells",
    }
    return mapping.get(
        filename, filename.replace("Warscrolls", "").replace(".html", "").strip()
    )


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
    # HTML stores rend as positive (1 means -1), but sometimes it may already be negative.
    val = parse_stat_value(text)
    if val is None:
        print(
            f"Warning: unexpected rend value '{text}', defaulting to 0", file=sys.stderr
        )
        return 0
    if val > 0:
        return -val
    return val


def extract_unit_name(datasheet) -> str | None:
    """Extract the full unit name from the first wsHeaderIn inside the datasheet."""
    header_in = datasheet.find("div", class_="wsHeaderIn")
    if not header_in:
        return None
    # get_text with separator=" " ensures "Clawlord" + "on Gnaw-beast" becomes one string
    return header_in.get_text(separator=" ", strip=True)


def extract_save_ward(datasheet) -> tuple[int | None, int | None]:
    """Return (save, ward) from the AoS_profile div inside the datasheet."""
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


def parse_crit(name_text: str) -> dict | None:
    """Parse crit effect from the bracketed abilities in the weapon name row."""
    bracket_match = re.search(r"\[(.*?)\]", name_text)
    if not bracket_match:
        return None
    ability_text = bracket_match.group(1)
    if "Crit (Auto-wound)" in ability_text:
        return {"type": "auto_wound"}
    if "Crit (Mortal)" in ability_text:
        return {"type": "mortal_wounds", "value": None}
    if "Crit (2 Hits)" in ability_text or "Crit (Extra Hit)" in ability_text:
        return {"type": "extra_hit"}
    return None


def parse_weapon_data_tbody(tbody, weapon_type: str) -> dict | None:
    rows = tbody.find_all("tr", recursive=False)
    if len(rows) < 2:
        return None

    name_row = rows[0]
    stats_row = rows[1]

    name_td = name_row.find("td", recursive=False)
    if not name_td:
        return None
    name_text = name_td.get_text(separator=" ", strip=True)

    # Strip bracketed abilities from the weapon name
    weapon_name = re.sub(r"\s*\[.*?\]\s*", "", name_text).strip()
    crit = parse_crit(name_text)

    stat_cells = stats_row.find_all("td", recursive=False)
    cell_texts = [cell.get_text(separator=" ", strip=True) for cell in stat_cells]
    non_empty = [t for t in cell_texts if t]

    # Expected trailing cells:
    # ranged: [weapon_name, range, attacks, hit, wound, rend, damage] -> 7 items
    # melee:  [weapon_name, attacks, hit, wound, rend, damage]        -> 6 items
    min_expected = 7 if weapon_type == "ranged" else 6
    if len(non_empty) < min_expected:
        # Special case: Warp Lightning Blast has a colspan with "See below"
        # for wound/rend/damage because the profile is described in an ability.
        if weapon_name == "Warp Lightning Blast" and len(non_empty) >= 4:
            return {
                "name": weapon_name,
                "range": '20"' if weapon_type == "ranged" else None,
                "attack": "2D6",
                "to_hit": 4,
                "to_wound": 2,
                "rend": 0,
                "damage": "1",
                "crit_hit": None,
            }
        print(
            f"Warning: unexpected stat count {len(non_empty)} (expected >= {min_expected}) "
            f"for weapon '{weapon_name}' (type={weapon_type})",
            file=sys.stderr,
        )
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

    to_hit_val = parse_stat_value(to_hit) or 7
    to_wound_val = parse_stat_value(to_wound) or 7
    rend_val = parse_rend(rend)

    return {
        "name": weapon_name,
        "range": range_val,
        "attack": attacks,
        "to_hit": to_hit_val,
        "to_wound": to_wound_val,
        "rend": rend_val,
        "damage": damage,
        "crit_hit": crit,
    }


def extract_weapons(datasheet) -> list[dict]:
    weapons = []
    tables = datasheet.find_all("table", class_="wTable")
    for table in tables:
        current_type = None
        for tbody in table.find_all("tbody", recursive=False):
            header_row = tbody.find("tr", class_=lambda c: c and "wsHeaderRow" in c)
            if header_row:
                header_text = header_row.get_text(separator=" ", strip=True)
                if "RANGED" in header_text.upper():
                    current_type = "ranged"
                elif "MELEE" in header_text.upper():
                    current_type = "melee"
                continue

            if current_type is None:
                continue

            weapon = parse_weapon_data_tbody(tbody, current_type)
            if weapon:
                weapons.append(weapon)
    return weapons


def parse_html_file(filepath: str, faction: str) -> list[dict]:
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
            # Skip flavor-only entries (Regiments of Renown with no stats, etc.)
            continue

        weapons = extract_weapons(ds)

        units.append(
            {
                "id": generate_id(name),
                "name": name,
                "faction": faction,
                "save": save,
                "ward": ward,
                "weapons": weapons,
            }
        )

    return units


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <path/to/WarscrollsFaction.html>", file=sys.stderr)
        sys.exit(1)

    html_path = sys.argv[1]
    if not os.path.isfile(html_path):
        print(f"Error: file not found: {html_path}", file=sys.stderr)
        sys.exit(1)

    filename = os.path.basename(html_path)
    faction = faction_from_filename(filename)

    units = parse_html_file(html_path, faction)

    out_dir = "samples/units"
    os.makedirs(out_dir, exist_ok=True)

    # Output filename: e.g. WarscrollsSkaven.html -> skaven.json
    out_name = (
        filename.lower()
        .replace("warscrolls", "")
        .replace(".html", "")
        .replace(" ", "_")
    )
    if out_name == "":
        out_name = "endless_spells"
    out_name = out_name + ".json"
    out_path = os.path.join(out_dir, out_name)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"units": units}, f, indent=2)

    print(f"Extracted {len(units):3d} units from {filename:40s} -> {out_path}")


if __name__ == "__main__":
    main()
