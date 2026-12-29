# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright>=1.50"]
# ///
"""Capture the README screenshots of the HTML site (ADR-0014).

Opens a domain's site/ from the filesystem in headless Chromium and writes PNGs to docs/images/:
a concept page (hero), the overview, the search dropdown and a Source page.

    uv run .agent/skills/knowledge-to-html/scripts/screenshots.py \
        [--concept practices/<slug>] [--source sources/<slug>] [--query "<words>"]

Needs the built site of --domain (default: ai) and Playwright's Chromium once:
`uv run --with playwright playwright install chromium-headless-shell`.
The screenshots show your own knowledge base: only commit them if its sources are public.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[4]
VIEWPORT = {"width": 1400, "height": 900}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--domain", default="ai")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "images")
    ap.add_argument("--concept", default="practices/ask-for-html-instead-of-markdown",
                    help="concept page for the hero shot (path under site/, no .html)")
    ap.add_argument("--source", default="sources/2026-05-20-claudedev-blog-using-claude-code-"
                    "the-unreasonable-effectiveness-of-html-74993445af-html",
                    help="Source page (path under site/, no .html)")
    ap.add_argument("--query", default="prompt caching cost", help="search shown in the dropdown")
    args = ap.parse_args()

    site = ROOT / "domains" / args.domain / "site"
    shots = {
        "site-concept.png": f"{args.concept}.html",
        "site-overview.png": "index.html",
        "site-source.png": f"{args.source}.html",
    }
    for page in [*shots.values()]:
        if not (site / page).is_file():
            print(f"missing {site / page}; build the site or pick another page", file=sys.stderr)
            return 1
    args.out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport=VIEWPORT, color_scheme="light")
        for name, rel in shots.items():
            page.goto((site / rel).as_uri())
            page.screenshot(path=args.out / name)
        page.goto((site / "index.html").as_uri())
        page.keyboard.press("/")
        page.keyboard.type(args.query)
        page.wait_for_timeout(1500)  # search index loads on first use
        page.screenshot(path=args.out / "site-search.png")
        browser.close()
    for name in [*shots, "site-search.png"]:
        print(args.out / name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
