# ADR-0010: Answer questions with BM25 search, raw fallback and a citation check

Status: accepted · 2026-12-10

## Context

Agents answered questions by navigating `index.md` files and grepping `knowledge/`,
from the concepts only. Recent evaluations (2026) agree on three points: agentic keyword
search matches or beats embedding retrieval, and how grep hits are *ranked* matters
more than grep vs. vectors; compiled wikis win on cross-source questions but lose
specific details that the raw sources still contain; and asking the model to cite and
flag what it could not find improves groundedness as much as the storage format does.
Plain grep returns unranked hits, so the agent has to read many of them as the graph
grows.

## Decision

- `kb.py search "<question>"` ranks concepts (whole) and raw text (split at headings,
  then into 40-line windows; HTML via `kb.py text`) with BM25. It uses an in-memory
  SQLite FTS5 table, rebuilt on every call (about 0.2 s now): Porter stemming, weights
  title 5, description 3, body 1, stopwords dropped, query terms OR-ed. It returns one
  hit per path with the matched terms, a snippet, and a line range for raw hits.
  No index file, no embeddings, no new dependency (the stdlib `sqlite3` has FTS5).
- A Claude Code `UserPromptSubmit` hook (`.claude/settings.json`) runs
  `kb.py search --hook` on every prompt. For a question-like prompt with hits matching
  at least half of its terms it adds the top 6 hits to the context and shows the user
  a one-line `kb search: …` message. It never blocks or fails the prompt.
- The answer workflow in `AGENTS.md` becomes search → read concepts → fall back to
  the cited raw section when a concept lacks the detail → check every claim against
  its citation → answer with citations and a `Found via:` line.

## Consequences

- Search is ranked, transparent to the user, and needs no maintenance; agents other
  than Claude Code run the same command by hand (AGENTS.md).
- BM25 misses paraphrases with no shared words (and non-English questions against
  the English graph); the agent retries with synonyms. If `kb.py eval-search`
  (ADR-0011) shows such misses matter, add an embedding ranker next to BM25 in a new ADR.
- Rebuilding per call stops being cheap at roughly tens of MB of text; then cache the
  FTS5 table in a gitignored file keyed by file hashes.
