# ADR-0016: Separate knowledge domains in one installation

Status: accepted · 2026-12-29 · amends ADR-0003, 0004, 0005, 0011, 0012, 0013, 0015

## Context

The knowledge base should also cover subjects that have nothing to do with each other
(AI, financial, games). In one graph, unrelated concepts would share slugs and be merged
(an "agent" or "strategy" in AI and in a game), and one set of concept types would have to
fit everything. Separate clones of the stack avoid that, but have to be updated one by one
and can't be searched together.

## Decision

- **One stack, one independent knowledge base per domain:** `domains/<name>/` holds that
  domain's `raw/`, `knowledge/` (its own OKF bundle), `evals/`, `site/` and
  `.telegram-sent.json`. All of `domains/` is gitignored. Use few, broad domains (about
  3-6); finer splits are topics inside a domain.
- **`domain.md` defines a domain:** frontmatter `title`, `description` (its scope) and
  `types` (extra concept types, `{Type: {dir, description}}`, on top of the core types of
  ADR-0004), and a body with hints for the extractor. Extra types need no ADR; core types
  still do. `kb.py add-domain <name>` creates one.
- **The domain is fixed when a source is saved**, never guessed by an LLM: by the YouTube
  playlist it comes from (`YT_PLAYLIST_<DOMAIN>` in `.env`), by `--domain` for a URL, or by
  the folder a file is dropped into. If the user doesn't name one, the agent asks. The
  transcribe scripts refuse to guess when several domains exist.
- **No links between domains.** A person or tool found in two domains has a concept in
  each. A source saved in two domains is ingested in both.
- **Commands run on all domains, or on one with `--domain`,** and report per domain. `search`
  (and the prompt hook) puts all domains in one in-memory index, because BM25 scores from
  separate indexes aren't comparable; the hit's path shows its domain.
- **One Telegram group;** each message carries a `#<domain>` hashtag to filter by.
- **One site per domain,** linked to the others in the header; each searches only itself.
- Shared code is `raw-to-knowledge-base/scripts/kb_domains.py` (standard library only),
  imported by the other skills' scripts.

## Consequences

- A domain can be rebuilt, backed up or deleted on its own. Probe files keep paths relative
  to their domain (`knowledge/…`).
- Domains organize; they don't protect. Every agent session searches all of them, so
  private data (e.g. account statements) belongs in a separate installation.
- Migrating an older clone: `mkdir -p domains/<name>`, move `raw knowledge evals site
  .telegram-sent.json` into it, add a `domain.md`, rename `YT_PLAYLIST` in `.env` to
  `YT_PLAYLIST_<NAME>`, then run `kb.py index` and `build_site.py`. Nothing is re-ingested.
