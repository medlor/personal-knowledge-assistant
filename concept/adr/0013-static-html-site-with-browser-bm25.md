# ADR-0013: Static HTML site with in-browser BM25 search

Status: accepted · 2026-12-11

## Context

The knowledge graph is Markdown, which is hard for a human to read and navigate. I
want to browse it as good-looking HTML on this machine, without a server, a network
connection or a service, and opened straight from the filesystem (WSL2: from Windows
through `\\wsl.localhost\…`). Things we ruled out:
- A Markdown browser extension breaks the bundle-absolute links (`/people/x.md`
  resolves to the filesystem root) and the folder links.
- Obsidian is an app, not HTML, and writes `.obsidian/` into the bundle.
- A single viewer page that reads the `.md` files in the browser can't work, because
  browsers block `fetch()` on `file://` (only Chrome's folder picker gets around it).
- MkDocs and similar tools expect a dev server.

## Decision

- **New skill `knowledge-to-html`.** `scripts/build_site.py` renders `knowledge/` into
  the gitignored `site/`. The site is derived like `knowledge/` and is never edited
  by hand. **Differential output:** every run renders the whole site into a scratch
  dir (~3 s, because each page embeds the sidebar and its backlinks, so a new concept
  touches many pages), then writes only the files whose bytes changed and deletes the
  ones no longer produced. Unchanged pages keep their timestamps, and `site/` is never
  empty or half-written while a build runs. Markdown is rendered with
  `markdown-it-py` + `mdit-py-plugins` (footnotes), the only new dependencies.
  Internal links are rewritten to the site's own pages. Each footnote links to its
  Source concept. A Source page links to the original URL and to its saved raw copy
  (`raw/x.html` as saved; text raw files such as transcripts are rendered under
  `site/raw/`, with one anchor per timestamp).
- **Search: BM25 in the browser, ranked the same as `kb.py search`.** It searches the
  same documents as `kb.py search` (concepts plus raw chunks, ADR-0010). The build
  gets the Porter-stemmed postings from the same SQLite FTS5 tokenizer via
  `fts5vocab` and writes them to `search-index.js`: a weighted tf (title 5,
  description 3, body 1) and a token count per document, ~2 MB today. The page loads
  it with `<script src>`, because `fetch()` is blocked on `file://`. `web/bm25.js`
  (~150 lines, no library) tokenizes and stems the query the same way and scores it
  like FTS5's `bm25()` (k1 1.2, b 0.75). Raw hits link to the section anchor (web
  pages) or the timestamp (transcripts) of the matching chunk.
- **Runs at the end of every ingest:** `raw-to-knowledge-base` step 6, after the
  probe check, so the site shows the final concepts. It can also be run on its own.
- **Page style: a multi-page docs site.** One static page per concept, plus type
  pages, a tag index, the change log and an overview. Every page has a type sidebar
  and a rail with the page outline, the Sources, "linked from" and "links to". It reads
  without JavaScript; JS only adds the search box (`/`, index loaded on first use)
  and the outline highlight. Light and dark follow the system setting. We also built
  and compared two rejected prototypes: a single-file search-first app (cards,
  Ctrl-K palette, link previews) and a canvas graph explorer with a reading panel.
  The docs site won: every concept is a real file you can bookmark, it is the
  simplest to maintain, and it works with no script.

## Consequences

- Readable, linkable, searchable pages with no server, network or extension. The
  site is out of date only between an ingest and its last step.
- Two ranking implementations must stay equal. The test suite compares the browser
  stemmer with FTS5 on the corpus words and the browser ranking with `kb.py search`
  on sample queries (it needs Node and is skipped without it). A change to
  `kb.py search` (weights, tokenizer, chunking) must be mirrored in `bm25.js`.
  Approximation: a query word that FTS5 would split into several tokens is matched
  by its first token only.
- The search index grows with the raw text. It is loaded only when search is first
  used; above roughly 20 MB, index concepts only.
- No graph view. If one is wanted later, add it as one more page of this site.
