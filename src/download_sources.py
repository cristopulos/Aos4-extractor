#!/usr/bin/env python3
"""Download Wahapedia AoS4 warscroll HTML files for factions listed in factions.toml.

Reads factions.toml, fetches `https://wahapedia.ru/aos4/factions/<slug>/warscrolls.html`
for each faction without local HTML, and saves to samples/sources/<slug>.html.

Features:
  - Polite 2-second delay between requests
  - Browser-like User-Agent and Accept-Language headers
  - Exponential backoff on 429/503, respects Retry-After header
  - Skips files that already exist (use --force to re-download)
  - --slug <slug> for single-faction download
  - --all for all pending factions
  - State file tracks successes/failures for --retry-failed mode

Requires Python 3.11+ (stdlib tomllib, urllib).
"""

from __future__ import annotations

import os
import re
import sys
import time
import json
import tomllib
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXTRACTOR_ROOT = os.path.dirname(SCRIPT_DIR)
CONFIG_PATH = os.path.join(EXTRACTOR_ROOT, "factions.toml")
SOURCES_DIR = os.path.join(EXTRACTOR_ROOT, "samples", "sources")
STATE_PATH = os.path.join(SOURCES_DIR, ".download_state.json")

BASE_URL = "https://wahapedia.ru/aos4/factions/{slug}/warscrolls.html"
PAGE_URL = "https://wahapedia.ru/aos4/factions/{slug}/"


def source_url(faction: dict) -> str:
    """The faction's page URL, honouring an optional url override."""
    return faction.get("url") or BASE_URL.format(slug=faction["slug"])
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64; rv:128.0) Gecko/20100101 Firefox/128.0"
)
DELAY_SECONDS = 2.0
MAX_RETRIES = 3
BACKOFF_BASE = 2.0  # seconds, doubled each retry
# Reprints units from other Chaos factions, see factions.toml.
IGNORED_SLUGS = {"legion-of-the-first-prince"}


def load_factions() -> list[dict]:
    with open(CONFIG_PATH, "rb") as f:
        data = tomllib.load(f)
    return data.get("factions", [])


def load_state() -> dict:
    if os.path.isfile(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                pass
    return {}


def save_state(state: dict) -> None:
    os.makedirs(SOURCES_DIR, exist_ok=True)
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)


def download_one(
    slug: str, output_path: str, force: bool = False, url: str | None = None
) -> bool:
    """Download a single faction's HTML. Returns True on success."""
    if os.path.isfile(output_path) and not force:
        print(f"  SKIP  {slug:30s} (already exists, use --force to re-download)")
        return True

    url = url or BASE_URL.format(slug=slug)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    for attempt in range(1, MAX_RETRIES + 1):
        req = Request(url)
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("Accept-Language", "en-US,en;q=0.9")
        req.add_header("Accept", "text/html,application/xhtml+xml")

        try:
            print(f"  GET   {slug:30s} (attempt {attempt}/{MAX_RETRIES})...")
            with urlopen(req, timeout=30) as resp:
                if resp.status != 200:
                    print(f"        HTTP {resp.status}, will retry", file=sys.stderr)
                    if attempt < MAX_RETRIES:
                        time.sleep(BACKOFF_BASE * (2 ** (attempt - 1)))
                    continue
                html = resp.read()
                if b"datasheet" not in html:
                    print(f"  FAIL  {slug:30s} response is not a warscroll page", file=sys.stderr)
                    return False
                tmp_path = output_path + ".tmp"
                with open(tmp_path, "wb") as f:
                    f.write(html)
                os.replace(tmp_path, output_path)
                size_kb = len(html) / 1024
                print(f"  OK    {slug:30s} ({size_kb:.0f} KB)")
                return True

        except HTTPError as e:
            retry_after = e.headers.get("Retry-After")
            if e.code in (429, 503) and attempt < MAX_RETRIES:
                wait = float(retry_after) if retry_after else BACKOFF_BASE * (2 ** (attempt - 1))
                print(f"        HTTP {e.code}, waiting {wait:.0f}s before retry...", file=sys.stderr)
                time.sleep(wait)
                continue
            print(f"  FAIL  {slug:30s} HTTP {e.code}: {e.reason}", file=sys.stderr)
            return False

        except URLError as e:
            if attempt < MAX_RETRIES:
                wait = BACKOFF_BASE * (2 ** (attempt - 1))
                print(f"        URL error: {e.reason}, retrying in {wait:.0f}s...", file=sys.stderr)
                time.sleep(wait)
                continue
            print(f"  FAIL  {slug:30s} {e.reason}", file=sys.stderr)
            return False

        except Exception as e:
            print(f"  FAIL  {slug:30s} unexpected error: {e}", file=sys.stderr)
            return False

    return False


def run(factions: list[dict], slug_filter: str | None, force: bool) -> int:
    """Download HTML for factions. Returns exit code (0=success, 1=some failures)."""
    os.makedirs(SOURCES_DIR, exist_ok=True)
    state = load_state()

    targets = factions
    if slug_filter:
        targets = [f for f in factions if f["slug"] == slug_filter]
        if not targets:
            print(f"Error: slug '{slug_filter}' not found in factions.toml", file=sys.stderr)
            return 1

    pending = [f for f in targets if f.get("page", True)]
    if not pending:
        print("Nothing to download (page = false in factions.toml).")
        return 0

    print(f"Checking {len(pending)} faction(s) from Wahapedia...")
    print(f"  Base URL: {BASE_URL.format(slug='<slug>')} (or url override in factions.toml)")
    print(f"  Delay: {DELAY_SECONDS}s between requests")
    print()

    successes = 0
    failures = 0
    skipped = 0

    for fc in pending:
        slug = fc["slug"]
        html_file = fc.get("html_file") or f"{slug}.html"
        output_path = os.path.join(SOURCES_DIR, html_file)

        # Skip existing unless --force
        if os.path.isfile(output_path) and not force:
            print(f"  SKIP  {slug:30s} (already exists)")
            skipped += 1
            state[slug] = {"status": "skipped", "path": output_path}
            continue

        # Polite delay between requests (skip on first)
        if successes or failures:
            time.sleep(DELAY_SECONDS)

        success = download_one(slug, output_path, force=force, url=source_url(fc))
        if success:
            successes += 1
            state[slug] = {"status": "ok", "path": output_path}
        else:
            failures += 1
            state[slug] = {"status": "failed"}

    save_state(state)

    unlisted = unlisted_factions(factions)
    if unlisted:
        print(f"\n  WARNING: on Wahapedia but not in factions.toml: {', '.join(unlisted)}", file=sys.stderr)

    print()
    print(f"Download complete: {successes} ok, {skipped} skipped, {failures} failed")
    if failures:
        print(f"\n  Failed factions — check network access and Wahapedia availability.", file=sys.stderr)
        print(f"  You can re-try with: python3 src/download_sources.py --retry-failed", file=sys.stderr)
        return 1
    return 0


def unlisted_factions(factions: list[dict]) -> list[str]:
    """Faction slugs linked from downloaded pages but absent from factions.toml."""
    linked: set[str] = set()
    for fname in os.listdir(SOURCES_DIR):
        if fname.endswith(".html"):
            with open(os.path.join(SOURCES_DIR, fname), encoding="utf-8") as f:
                linked.update(re.findall(r"/aos4/factions/([a-z0-9-]+)", f.read()))
    return sorted(linked - {f["slug"] for f in factions} - IGNORED_SLUGS)


def run_retry_failed(factions: list[dict]) -> int:
    """Re-download factions that previously failed."""
    state = load_state()
    failed_slugs = [s for s, v in state.items() if v.get("status") == "failed"]
    by_slug = {f["slug"]: f for f in factions}
    html_files = {f["slug"]: f.get("html_file") or f"{f['slug']}.html" for f in factions}
    if not failed_slugs:
        print("No previously failed downloads to retry.")
        return 0

    print(f"Retrying {len(failed_slugs)} failed download(s)...")
    successes = 0
    failures = 0

    for i, slug in enumerate(failed_slugs):
        html_file = html_files.get(slug, f"{slug}.html")
        output_path = os.path.join(SOURCES_DIR, html_file)
        if i > 0:
            time.sleep(DELAY_SECONDS)
        url = source_url(by_slug[slug]) if slug in by_slug else None
        success = download_one(slug, output_path, force=True, url=url)
        if success:
            successes += 1
            state[slug] = {"status": "ok", "path": output_path}
        else:
            failures += 1
            state[slug] = {"status": "failed"}

    save_state(state)
    print(f"\nRetry complete: {successes} ok, {failures} still failed")
    return 1 if failures else 0


def main():
    args = sys.argv[1:]
    force = False
    slug_filter = None
    retry_failed = False

    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--all":
            pass  # default behavior
        elif arg == "--force":
            force = True
        elif arg == "--slug":
            i += 1
            if i < len(args):
                slug_filter = args[i]
            else:
                print("Error: --slug requires an argument", file=sys.stderr)
                sys.exit(1)
        elif arg == "--retry-failed":
            retry_failed = True
        elif arg in ("-h", "--help"):
            print(f"Usage: {sys.argv[0]} [--all] [--force] [--slug <slug>] [--retry-failed]")
            print()
            print("  --all            Download every faction without local HTML (default)")
            print("  --force          Re-download even if file exists")
            print("  --slug <slug>    Download a single faction")
            print("  --retry-failed   Re-try factions that previously failed")
            sys.exit(0)
        else:
            print(f"Warning: unknown argument '{arg}'", file=sys.stderr)
        i += 1

    factions = load_factions()

    if retry_failed:
        sys.exit(run_retry_failed(factions))
    else:
        sys.exit(run(factions, slug_filter, force))


if __name__ == "__main__":
    main()