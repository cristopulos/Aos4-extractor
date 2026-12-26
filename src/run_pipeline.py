#!/usr/bin/env python3
"""One-command orchestrator for the full Wahapedia → units.json pipeline.

Chains: download → scrape → validate → merge → compare → deploy → verify.
Stops at the first failed step with a non-zero exit code. The app's data is
replaced only after every check has passed.

Usage:
  python3 src/run_pipeline.py                    # use cached HTML, download what is missing
  python3 src/run_pipeline.py --refresh          # re-download every page (new battlescroll)
  python3 src/run_pipeline.py --skip-download    # offline, cached HTML only
  python3 src/run_pipeline.py --skip-deploy      # show the changes, don't touch the app
  python3 src/run_pipeline.py --validate-only    # scrape + validate, no merge/deploy
  python3 src/run_pipeline.py --allow-shrink     # accept a large loss of units or weapons
  python3 src/run_pipeline.py --app-root <path>  # override app root (default: ../)

Requires Python 3.11+ (stdlib tomllib).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXTRACTOR_ROOT = os.path.dirname(SCRIPT_DIR)
UNITS_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "units")
CONVERT_DIR = os.path.join(EXTRACTOR_ROOT, "src", "convert")
MERGED_PATH = os.path.join(EXTRACTOR_ROOT, "units.json")
DEFAULT_APP_ROOT = os.path.dirname(EXTRACTOR_ROOT)

# A faction losing more than this share of its units or weapons blocks deployment.
MAX_SHRINK = 0.2


def step(title: str) -> None:
    print(f"\n=== {title} ===", flush=True)


def fail(message: str) -> None:
    print(f"\nPipeline FAILED: {message}", file=sys.stderr)
    print("The app's data was not changed.", file=sys.stderr)
    sys.exit(1)


def run_script(name: str, *args: str) -> bool:
    cmd = [sys.executable, os.path.join(SCRIPT_DIR, name), *args]
    return subprocess.run(cmd, cwd=EXTRACTOR_ROOT).returncode == 0


def load_units(path: str) -> list[dict]:
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)["units"]


def compare(old: list[dict], new: list[dict]) -> tuple[list[str], list[str]]:
    """Compare two unit lists. Returns (change lines, factions that shrank too much).

    Units are matched by faction and name, because ids of units shared between
    factions depend on merge order.
    """
    def index(units: list[dict]) -> dict:
        return {(u["faction"], u["name"]): u for u in units}

    def profile(weapon: dict) -> dict:
        # Only the crit type matters; older data also has an unused "value" key.
        crit = weapon.get("crit_hit")
        return {**weapon, "crit_hit": crit and crit["type"]}

    before, after = index(old), index(new)
    lines = [f"+ {f}: {n}" for f, n in sorted(after.keys() - before.keys())]
    lines += [f"- {f}: {n}" for f, n in sorted(before.keys() - after.keys())]
    for key in sorted(before.keys() & after.keys()):
        a, b = before[key], after[key]
        changes = [
            f"{field} {a[field]} → {b[field]}"
            for field in ("save", "ward")
            if a[field] != b[field]
        ]
        if [profile(w) for w in a["weapons"]] != [profile(w) for w in b["weapons"]]:
            counts = len(a["weapons"]), len(b["weapons"])
            changes.append(
                f"weapons {counts[0]} → {counts[1]}"
                if counts[0] != counts[1]
                else "weapon profiles changed"
            )
        if changes:
            lines.append(f"~ {key[0]}: {key[1]} ({', '.join(changes)})")

    shrunk = []
    for label, size in (("units", lambda u: 1), ("weapons", lambda u: len(u["weapons"]))):
        old_count, new_count = Counter(), Counter()
        for unit in old:
            old_count[unit["faction"]] += size(unit)
        for unit in new:
            new_count[unit["faction"]] += size(unit)
        for faction, count in sorted(old_count.items()):
            if new_count[faction] < count * (1 - MAX_SHRINK):
                shrunk.append(f"{faction}: {label} {count} → {new_count[faction]}")
    return lines, shrunk


def deploy(merged_path: str, dest: str, verify) -> bool:
    """Replace dest atomically, restoring the previous file if verify() fails."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    backup = dest + ".bak"
    had_previous = os.path.isfile(dest)
    if had_previous:
        shutil.copy2(dest, backup)
    staged = dest + ".tmp"
    shutil.copyfile(merged_path, staged)
    os.replace(staged, dest)

    ok = False
    try:
        ok = verify()
    finally:
        if had_previous:
            if ok:
                os.remove(backup)
            else:
                os.replace(backup, dest)
        elif not ok:
            os.remove(dest)
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Wahapedia → units.json pipeline")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--refresh", action="store_true", help="re-download every page")
    source.add_argument("--skip-download", action="store_true", help="use cached HTML only")
    parser.add_argument("--validate-only", action="store_true", help="stop after validation")
    parser.add_argument("--skip-deploy", action="store_true", help="show changes, don't deploy")
    parser.add_argument("--skip-verify", action="store_true", help="skip cargo test after deploy")
    parser.add_argument("--allow-shrink", action="store_true",
                        help="deploy even if a faction loses many units or weapons")
    parser.add_argument("--app-root", default=DEFAULT_APP_ROOT, type=os.path.abspath,
                        help="app directory (default: ../)")
    args = parser.parse_args()

    if not args.skip_download:
        step("Download")
        if not run_script("download_sources.py", *(["--force"] if args.refresh else [])):
            fail("some pages could not be downloaded")

    step("Scrape")
    if not run_script("scrape_faction.py", "--all"):
        fail("some factions could not be scraped")

    step("Validate")
    if not run_script("scrape_faction.py", "--validate"):
        fail("scraped data is invalid")
    if args.validate_only:
        return

    step("Merge")
    cmd = ["cargo", "run", "--quiet", "--release", "--",
           "--input-dir", UNITS_DIR, "--output", MERGED_PATH, "--output-summary"]
    if subprocess.run(cmd, cwd=CONVERT_DIR).returncode != 0:
        fail("merge failed")

    step("Changes since the deployed data")
    if not os.path.isfile(os.path.join(args.app_root, "Cargo.toml")):
        fail(f"{args.app_root} is not the app directory, use --app-root")
    dest = os.path.join(args.app_root, "resources", "units.json")
    lines, shrunk = compare(load_units(dest), load_units(MERGED_PATH))
    print("\n".join(lines) or "No changes.")
    if shrunk:
        print("\nLarge losses:\n  " + "\n  ".join(shrunk), file=sys.stderr)
        if not args.allow_shrink:
            fail("check the losses above, then rerun with --allow-shrink if they are real")

    if args.skip_deploy:
        print(f"\nNot deployed. Merged data: {MERGED_PATH}")
        return

    step("Deploy and verify")

    def verify() -> bool:
        if args.skip_verify:
            return True
        return subprocess.run(["cargo", "test", "--quiet"], cwd=args.app_root).returncode == 0

    if not deploy(MERGED_PATH, dest, verify):
        fail("app tests failed with the new data, previous data restored")
    print(f"\nDone. Updated {dest}")


if __name__ == "__main__":
    main()
