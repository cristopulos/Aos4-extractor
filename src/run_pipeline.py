#!/usr/bin/env python3
"""One-command orchestrator for the full Wahapedia → units.json pipeline.

Chains: download → clean → scrape → validate → merge → deploy

Usage:
  python3 src/run_pipeline.py                    # full pipeline
  python3 src/run_pipeline.py --skip-download    # use existing HTML files
  python3 src/run_pipeline.py --skip-deploy      # don't copy to app resources/
  python3 src/run_pipeline.py --validate-only    # scrape + validate, no merge/deploy
  python3 src/run_pipeline.py --app-root <path>  # override app root (default: ../)

Requires Python 3.11+ (stdlib tomllib).
"""

from __future__ import annotations

import os
import sys
import shutil
import subprocess
import tomllib

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXTRACTOR_ROOT = os.path.dirname(SCRIPT_DIR)
CONFIG_PATH = os.path.join(EXTRACTOR_ROOT, "factions.toml")
SOURCES_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "sources")
UNITS_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "units")
CONVERT_DIR = os.path.join(EXTRACTOR_ROOT, "src", "convert")
DEFAULT_APP_ROOT = os.path.dirname(EXTRACTOR_ROOT)


def load_factions() -> list[dict]:
    with open(CONFIG_PATH, "rb") as f:
        data = tomllib.load(f)
    return data.get("factions", [])


def step_download() -> bool:
    """Step 1: Download HTML for pending factions."""
    print("=" * 60)
    print("STEP 1: Download HTML sources")
    print("=" * 60)
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPT_DIR, "download_sources.py"), "--all"],
        cwd=EXTRACTOR_ROOT,
    )
    return result.returncode == 0


def step_clean() -> bool:
    """Step 2: Clean intermediate JSON directory to prevent old/new mixing."""
    print("\n" + "=" * 60)
    print("STEP 2: Clean intermediate JSON directory")
    print("=" * 60)
    if not os.path.isdir(UNITS_DIR):
        os.makedirs(UNITS_DIR, exist_ok=True)
        print("  Created samples/units/")
        return True

    removed = 0
    for fname in os.listdir(UNITS_DIR):
        if fname.endswith(".json"):
            os.remove(os.path.join(UNITS_DIR, fname))
            removed += 1
    print(f"  Removed {removed} old JSON file(s) from samples/units/")
    return True


def step_scrape() -> tuple[bool, int]:
    """Step 3: Scrape all factions. Returns (success, zero_unit_faction_count)."""
    print("\n" + "=" * 60)
    print("STEP 3: Scrape HTML → intermediate JSON")
    print("=" * 60)
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPT_DIR, "scrape_faction.py"), "--all"],
        cwd=EXTRACTOR_ROOT,
    )
    return result.returncode == 0


def step_validate() -> bool:
    """Step 4: Validate intermediate JSON files."""
    print("\n" + "=" * 60)
    print("STEP 4: Validate intermediate JSON")
    print("=" * 60)
    result = subprocess.run(
        [sys.executable, os.path.join(SCRIPT_DIR, "scrape_faction.py"), "--validate"],
        cwd=EXTRACTOR_ROOT,
    )
    return result.returncode == 0


def step_merge(output_summary: bool = True) -> tuple[bool, str | None]:
    """Step 5: Merge intermediates into a single units.json via Rust tool."""
    print("\n" + "=" * 60)
    print("STEP 5: Merge intermediate JSONs → units.json")
    print("=" * 60)

    merged_output = os.path.join(EXTRACTOR_ROOT, "units.json")

    cmd = ["cargo", "run", "--release", "--",
           "--input-dir", UNITS_DIR,
           "--output", merged_output]
    if output_summary:
        cmd.append("--output-summary")

    result = subprocess.run(cmd, cwd=CONVERT_DIR)
    if result.returncode != 0:
        return False, None
    return True, merged_output


def step_deploy(merged_path: str, app_root: str) -> bool:
    """Step 6: Copy merged units.json to the app's resources/ directory."""
    print("\n" + "=" * 60)
    print("STEP 6: Deploy to app")
    print("=" * 60)
    dest = os.path.join(app_root, "resources", "units.json")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy2(merged_path, dest)
    print(f"  Copied {merged_path}")
    print(f"      → {dest}")
    return True


def step_verify(app_root: str) -> bool:
    """Step 7: Run cargo test to verify the app loads the new data."""
    print("\n" + "=" * 60)
    print("STEP 7: Verify (cargo test)")
    print("=" * 60)
    result = subprocess.run(["cargo", "test", "--quiet"], cwd=app_root)
    if result.returncode != 0:
        print("  cargo test FAILED — review output above", file=sys.stderr)
        return False
    print("  cargo test passed")
    return True


def main():
    args = sys.argv[1:]
    skip_download = False
    skip_deploy = False
    validate_only = False
    skip_verify = False
    app_root = DEFAULT_APP_ROOT

    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--skip-download":
            skip_download = True
        elif arg == "--skip-deploy":
            skip_deploy = True
        elif arg == "--validate-only":
            validate_only = True
        elif arg == "--skip-verify":
            skip_verify = True
        elif arg == "--app-root":
            i += 1
            if i < len(args):
                app_root = os.path.abspath(args[i])
            else:
                print("Error: --app-root requires an argument", file=sys.stderr)
                sys.exit(1)
        elif arg in ("-h", "--help"):
            print(f"Usage: {sys.argv[0]} [options]")
            print()
            print("Options:")
            print("  --skip-download   Skip HTML download (use existing files)")
            print("  --skip-deploy     Don't copy to app resources/")
            print("  --validate-only   Scrape + validate only, no merge/deploy")
            print("  --skip-verify     Skip cargo test after deploy")
            print("  --app-root <path> Override app root directory (default: ../)")
            sys.exit(0)
        else:
            print(f"Warning: unknown argument '{arg}'", file=sys.stderr)
        i += 1

    print("AoS4 Wahapedia Extraction Pipeline")
    print(f"  Extractor root: {EXTRACTOR_ROOT}")
    print(f"  App root:       {app_root}")
    print(f"  Config:         {CONFIG_PATH}")

    factions = load_factions()
    done_count = sum(1 for f in factions if f.get("done"))
    pending_count = len(factions) - done_count
    print(f"  Factions:       {len(factions)} total ({done_count} done, {pending_count} pending)")
    print()

    # Step 1: Download
    if skip_download:
        print("STEP 1: Download — SKIPPED (--skip-download)")
    else:
        step_download()

    # Step 2: Clean
    step_clean()

    # Step 3: Scrape
    step_scrape()

    # Step 4: Validate
    step_validate()

    if validate_only:
        print("\n" + "=" * 60)
        print("Pipeline complete (--validate-only, no merge/deploy)")
        print("=" * 60)
        return

    # Step 5: Merge
    success, merged_path = step_merge()
    if not success or not merged_path:
        print("\nPipeline FAILED at merge step", file=sys.stderr)
        sys.exit(1)

    # Step 6: Deploy
    if skip_deploy:
        print("\nSTEP 6: Deploy — SKIPPED (--skip-deploy)")
        print(f"  Merged JSON is at: {merged_path}")
    else:
        step_deploy(merged_path, app_root)

        # Step 7: Verify
        if not skip_verify:
            step_verify(app_root)

    print("\n" + "=" * 60)
    print("Pipeline complete!")
    print("=" * 60)


if __name__ == "__main__":
    main()