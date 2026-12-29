# AGENTS.md

Guidance for AI agents working in this repository: a personal knowledge base
maintained by agents. Read [concept/design.md](concept/design.md) before changing
anything structural.

## Layout

| Path | What | In git |
|---|---|---|
| `domains/<domain>/` | One independent knowledge base per domain, e.g. `ai`, `financial`, `games` ([ADR-0016](concept/adr/0016-knowledge-domains.md)) | no |
| `…/domain.md` | The domain's scope, its extra concept types and extraction hints | no |
| `…/raw/` | Immutable inputs, flat, each with metadata (frontmatter or a `<file>.json` sidecar) | no |
| `…/knowledge/` | Knowledge graph, an OKF v0.3 bundle derived from the domain's `raw/` | no |
| `…/site/` | Static HTML site rendered from `knowledge/`, opened from the filesystem ([ADR-0013](concept/adr/0013-static-html-site-with-browser-bm25.md)) | no |
| `…/evals/probes/` | Probe questions per Source, to check ingest and search ([ADR-0011](concept/adr/0011-probe-questions-for-dropped-facts.md)) | no |
| `concept/` | Architecture: design, system/component view, ADRs | yes |
| `.agent/skills/` | Skills, each with its own `scripts/` (symlinked as `.claude/skills`) | yes |
| `.claude/settings.json` | Default model (Opus) and the prompt hook that runs `kb.py search` on questions | yes |

Below, `raw/`, `knowledge/`, `site/` and `evals/` mean those of the domain at hand.

## Workflows

- **Pick the domain:** every source belongs to the domain it is saved in (`--domain`).
  Videos from `yt-likes` belong to the domain of their playlist. For anything else use the
  domain the user names; if they name none, ask. Don't guess it from the content.
- **Add a domain:** `kb.py add-domain <name> --title … --description …`, then agree on the
  extra types and hints in its `domain.md` with the user before the first ingest.
- **Add a YouTube video:** run the `yt-transcribe` skill, which writes to `raw/`.
- **See new videos in the YouTube playlists:** run the `yt-likes` skill. It lists the videos
  added to each domain's playlist (set in `.env`) since a start date, and guides the one-time
  OAuth setup. It ingests nothing; hand chosen URLs to `yt-transcribe` with that domain.
- **Add a web article (blog post etc.):** run the `web-transcribe` skill, which writes
  `raw/<name>.html` + `.html.json` sidecar + `.assets/` images. It takes several URLs.
- **Add the latest N posts of a blog:** get the URLs and publish dates from the site's
  RSS/Atom feed (or sitemap), not the homepage order, then run `web-transcribe` with
  all of them. Posts saved before come back `cached: true`; `kb.py status` shows
  whether they are already ingested.
- **Add any other input:** put the file in `raw/`. If it is binary, add
  `raw/<file>.json` with at least `{"source_url": ..., "retrieved_at": ..., "title": ...}`.
- **Build or update the knowledge graph:** run the `raw-to-knowledge-base` skill.
  It ingests pending (new or changed) raw files.
- **Read the knowledge base as HTML:** open `domains/<domain>/site/index.html` (rebuilt by every ingest).
  To rebuild it by hand, run the `knowledge-to-html` skill. Never edit `site/`.
- **Send new summaries to Telegram:** run the `summary-to-telegram` skill. It is also
  the last step of `raw-to-knowledge-base`. Needs `.env` (see `concept/design.md`).
- **Answer a question from the knowledge base** ([ADR-0010](concept/adr/0010-question-answering-search-and-checks.md)):
  1. *Search.* In Claude Code a prompt hook runs `kb.py search` on every question and
     adds the BM25-ranked hits (concepts and raw-text chunks, from all domains; the path
     shows which) to your context. Without
     the hook, or when the hits miss (other language, synonyms), run
     `kb.py search "<keywords>"` yourself with English keywords and synonyms. Also use
     `knowledge/index.md`, the type indexes and grep for exact names.
  2. *Read.* Read the top concepts and follow their links. When a concept lacks the
     detail asked for, go to the raw source it cites: read the hit's line range
     (`<raw file>:L<a>-<b>`; for HTML these are lines of `kb.py text <file>`) or search
     the raw text. Cite raw-only facts with the Source concept and the deep link
     (timestamp or `§` section), and say they are not in the concepts yet.
  3. *Check.* Before answering, check every claim against the passage it cites. Drop
     or flag what the passage doesn't support. Say plainly what the knowledge base
     doesn't contain. Never fill gaps with outside knowledge unless asked, and label
     any outside knowledge as such.
  4. *Answer* with the concept paths and the timestamp/section links, and end with one
     line `Found via: <query> → <paths read>` so the retrieval is transparent.

## Rules

1. Never edit files in `raw/`; they are the source of truth. Never commit `.env` or
   `domains/`: the repo holds the solution stack only, the data
   stays local ([ADR-0012](concept/adr/0012-knowledge-data-outside-git.md)).
2. Edit `knowledge/` only through the `raw-to-knowledge-base` workflow (extract →
   stage → merge → `kb.py index` → `kb.py validate`). Hand edits are lost on a rebuild.
3. Every non-Source concept cites at least one source, and every claim carries a
   footnote. Use Markdown links (`[t](/people/x.md)`), never `[[wikilinks]]`, and never
   link into another domain.
4. Keep it lean. Only use OKF features and the `x-pka-*` keys documented in
   `concept/design.md`. Extra types for one domain go into its `domain.md`. Any new core type,
   key, tool or service requires an ADR in
   `concept/adr/` (next number, short: context, decision, consequences) and an update
   to `concept/design.md`.
5. Skill code lives inside its skill (`.agent/skills/<name>/scripts/`) as `uv run`
   scripts with inline (PEP 723) dependencies. Add tests under `scripts/tests/`.

## Commands

```bash
uv run .agent/skills/yt-transcribe/scripts/yt_transcribe.py <url> --domain <domain> [--lang de]
uv run .agent/skills/yt-likes/scripts/yt_likes.py list|auth|set
uv run .agent/skills/web-transcribe/scripts/web_transcribe.py <url> [<url> ...] --domain <domain> [--force]
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py domains|add-domain <name>|text <file>
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py status|apply-staging|index|validate [--domain <domain>]   # default: all
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py search "<question>" [--domain <domain>] [-n 8] [--no-raw] [--json]
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py eval-search [--domain <domain>] [-k 5]   # recall@k over evals/probes
uv run .agent/skills/knowledge-to-html/scripts/build_site.py [--domain <domain>]
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py [--domain <domain>] [--dry-run] [--mark-sent]
uv run --no-project --with pytest --with pyyaml --with beautifulsoup4 --with pillow --with readability-lxml \
  --with lxml_html_clean --with markdown-it-py --with mdit-py-plugins pytest .agent/skills -q   # all tests
```
