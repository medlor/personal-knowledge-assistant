# ADR-0006: Web articles as raw input (web-transcribe)

Status: accepted · 2026-12-10

## Context

Besides YouTube videos, I want to keep knowledge from web articles (blogs). A page
must be archived as I saw it (readable offline, images included), must not be
ingested twice, and must be rebuildable into the graph from `raw/` alone.

## Decision

- **New skill `web-transcribe`** (`scripts/web_transcribe.py`, plain HTTP +
  readability + BeautifulSoup). It writes a standalone HTML page that contains only
  the article: no scripts, trackers, iframes or site CSS. Links stay, made absolute.
  JS-rendered pages are out of scope; the script fails clearly instead.
- **Raw layout:** `raw/<name>.html` + `raw/<name>.html.json` sidecar (HTML carries
  no frontmatter) + `raw/<name>.assets/` with the images. This is the one exception
  to "raw/ is flat". Assets are named by content hash, so any image change also
  changes the HTML, and the HTML's sha256 alone detects *changed*. `kb.py` ignores
  directories, so assets are never ingested on their own.
- **Duplicates:** like YouTube's video ID, the key is a 10-char hash of the
  normalized canonical URL, in the filename (`--<key>.html`). A cache hit returns the
  existing file and `--force` re-fetches. Output is byte-stable, so a re-fetch of an
  unchanged page doesn't trigger a re-ingest. The same article under different URLs
  is not detected.
- **Extraction reads text, not HTML:** `kb.py text <file>` (part of
  `raw-to-knowledge-base`, so rebuilds work offline) turns the page into Markdown.
  It reduces SVG charts to their `aria-label` and gives every heading with an id a
  citation link `[§ Heading](<url>#id)`. Concepts cite web pages with these section
  deep links, as they cite videos with timestamp links.
- **`x-pka-source` for web pages:** `{kind: web-page, site, author, published}`.
  Telegram shows "author · site · date" and strips `§` links like timestamp links.

## Consequences

- One new runtime dependency set (beautifulsoup4, readability-lxml), isolated in the
  skill scripts via PEP 723. `kb.py` gains beautifulsoup4.
- Readability can mis-detect the main content on unusual layouts. The 150-word
  minimum catches empty results, not wrong ones. Check the saved HTML when in doubt.
- Paywalled, login-only and JS-rendered pages need a browser fetcher (a new ADR).
