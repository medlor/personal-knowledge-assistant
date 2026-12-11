# ADR-0014: README screenshots of the HTML site

Status: accepted · 2026-12-11

## Context

The README describes the result only in words, so a visitor can't see what they get
before setting it up. Screenshots show knowledge data, which ADR-0012 keeps out of git.

## Decision

- Four PNGs of the HTML site live in `docs/images/`, committed: a concept page, the
  overview, the search dropdown and a Source page. The README shows them.
- They are captured from the current `site/` by
  `knowledge-to-html/scripts/screenshots.py`, which drives headless Chromium through
  **Playwright** (new dependency, dev-only, not used by any ingest step).
- This is the one exception to ADR-0012: the images show a knowledge base built only
  from public sources (claude.dev blog posts and a public YouTube video). Only commit
  screenshots of public material.

## Consequences

- The README shows the real result. The images go stale as the site design changes;
  rerun the script and commit the new PNGs.
- Playwright needs a one-time browser download
  (`uv run --with playwright playwright install chromium-headless-shell`).
