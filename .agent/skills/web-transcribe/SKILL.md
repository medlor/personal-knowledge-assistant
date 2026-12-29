---
name: web-transcribe
description: >
  Save a web article (blog post, essay, documentation page) as a standalone HTML page
  with its images in the raw/ folder of a knowledge domain, plus a JSON metadata sidecar. Invoke this
  skill whenever the user gives a non-YouTube http(s) URL and wants the page saved,
  archived, noted or its knowledge ingested, even if they don't say "transcribe".
  Also invoke when the user runs /web-transcribe with a URL.
---

# web-transcribe

Turns one web article into one immutable raw input (see `concept/adr/0006`). It
only writes to `raw/`. Building knowledge from it is done by `raw-to-knowledge-base`.
YouTube URLs go to `yt-transcribe` instead.

## Run

From the repo root (needs `uv`; dependencies are inline, PEP 723):

```bash
uv run .agent/skills/web-transcribe/scripts/web_transcribe.py "<url>" ["<url>" ...] --domain <name> [--force]
```

The page goes to `domains/<name>/raw/`. Use the domain the user names; if they name none, ask
(`kb.py domains` lists them). The option is required when there are several domains.

It prints one JSON line per URL: `{"ok": true, "url": "...", "file": "...", "cached": false}`,
or `{"ok": false, "url": "...", "error": "..."}`. A failed URL doesn't stop the others,
but the exit code is 1 if any failed.

**Several posts of one site** (e.g. "the latest 3 posts on a blog"): take the URLs and
publish dates from the site's RSS/Atom feed (`/rss.xml`, `/feed`, `<link rel="alternate">`
in the homepage) or its sitemap, not from the homepage link order. Pass all URLs in one
call. A `cached: true` result was saved before, and `kb.py status` shows whether it is
already ingested.

## What it does (deterministic steps)

1. **Normalize the URL:** lowercase the scheme and host, drop the fragment, `utm_*`
   and tracking params, and the trailing slash. The key is `sha256(url)[:10]`.
2. **Duplicate check:** if `raw/*--<key>.html` exists, return it (`cached: true`).
   It checks again after fetching, using the page's canonical URL
   (`<link rel=canonical>`, else the URL after redirects). `--force` re-fetches and
   replaces the HTML, sidecar and assets. The source then counts as *changed* only
   if the content differs, because the output is byte-stable.
3. **Fetch** with plain HTTP (no JavaScript). **Extract the article** with readability.
   Nav, header/footer, scripts, iframes, forms, buttons and event handlers are
   dropped. Inline SVG charts and `<img>`s are protected from readability (swapped for
   tokens, their small wrappers neutralized) and kept in place. SVGs keep their
   `aria-label`. Links stay clickable, made absolute.
4. **Images:** every `<img>` (the largest `srcset` candidate) and the `og:image` are
   downloaded into `raw/<name>.assets/<sha256[:16]>.<ext>` and referenced relatively.
   Failures keep the remote URL and are listed in `assets_failed`.
5. **CSS variables** that the article uses (e.g. chart colors) are copied from the
   site's CSS as one `:root{}` block, light theme. No other site CSS is kept.
6. Fails if the article has fewer than 150 words (likely JS-rendered or paywalled).

## Output

```
raw/<published>-<site>-<title>--<key>.html         standalone article, works offline
raw/<published>-<site>-<title>--<key>.html.json    metadata sidecar
raw/<published>-<site>-<title>--<key>.assets/      images (only if there are any)
```

Sidecar keys: `source_kind: web-page`, `source_url` (normalized canonical),
`title`, `author`, `site_name`, `published`, `description`, `language`, `image`,
`requested_url`, `url_key`, `word_count`, `assets[{file, url}]`, `assets_failed`,
`retrieved_at`, `retrieved_by`.

## Reporting back

Tell the user the raw file path, whether it was cached, the number of assets (and any
failed ones). On error, give the error text and the likely cause: JS-rendered page,
paywall or login, not HTML, or a network/HTTP error. Then suggest running
`raw-to-knowledge-base`.

## Tests

```bash
uv run --no-project --with pytest --with beautifulsoup4 --with readability-lxml \
  --with lxml_html_clean pytest .agent/skills/web-transcribe/scripts/tests -q
```
