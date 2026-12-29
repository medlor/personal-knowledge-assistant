---
name: knowledge-to-html
description: >
  Render the knowledge graph of each domain as a static, good-looking HTML site in
  domains/<domain>/site/ that opens straight from the filesystem (no server), with BM25 search in the page
  that ranks like kb.py search. Use it as a step of raw-to-knowledge-base, or when
  the user asks to render, rebuild, export, open or browse the knowledge base / wiki
  as HTML.
---

# knowledge-to-html

Design and rationale: `concept/adr/0013-static-html-site-with-browser-bm25.md`.

## Run

From the repo root:

```bash
uv run .agent/skills/knowledge-to-html/scripts/build_site.py                    # all domains
uv run .agent/skills/knowledge-to-html/scripts/build_site.py --domain <name>    # one; [--out <dir>]
```

Each domain with concepts gets its own site, linked to the others in the header; rebuild all
of them after a domain gets its first concepts. It renders the whole site into a scratch dir, then updates `site/` (or `--out`)
differentially: it writes only the changed files and deletes stale ones. It prints a
JSON summary with `written`, `unchanged` and `removed` counts. The
`raw-to-knowledge-base` skill runs it automatically as step 6 of every ingest. Never edit `site/` by hand. Open
`domains/<domain>/site/index.html` in a browser; from Windows
use `\\wsl.localhost\<distro>\<repo path>\domains\<domain>\site\index.html`.

The site is a multi-page docs layout: one page per concept with a type sidebar and a
rail with the outline, sources, "linked from" and "links to"; type pages, tags, the
change log and an overview. It reads without JavaScript; `/` focuses the search.

## What it does

1. Reads every concept (`kb.py` helpers) and renders it with `markdown-it-py`. Internal
   links (`/people/x.md`, relative `x.md`) become site links, each footnote gets a
   link to its Source concept, and backlinks are computed.
2. Renders text raw files (transcripts) to `site/raw/`; web pages link to `raw/x.html`
   as saved.
3. Builds `search-index.js`: the documents of `kb.py search` with their FTS5 Porter
   stems and BM25 weights precomputed. `web/bm25.js` scores queries in the browser.
4. Writes the pages (`pages.py`, `web/site.css`, `web/site.js`).

## README screenshots

`scripts/screenshots.py` captures the four README images in `docs/images/` from
the site of `--domain` (default `ai`) with headless Chromium (Playwright; ADR-0014). Run it only when asked to
refresh them, and only commit them if every source shown is public.

## Keep in sync

`web/bm25.js` mirrors `kb.py search` (stopwords come from `kb.STOPWORDS`; tokenizer,
Porter stemmer and weights are mirrored by hand). After changing either one, run the
tests: they compare the stemmer with FTS5 and the rankings with `kb.py search`.
