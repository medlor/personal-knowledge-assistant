# Design: Personal Knowledge Assistant

Status: v0.1 (initial) · Keep this file lean. Record changes as ADRs in [adr/](adr/).

## Goal

A personal wiki that agents maintain from heterogeneous sources (YouTube transcripts
first, more kinds later). Unrelated subjects live in
separate domains. Every piece of knowledge points back to the input it came
from, and the whole graph can be rebuilt from those inputs.

## Principles

1. **Raw is the truth, knowledge is derived.** Anything in `knowledge/` can be deleted
   and regenerated from `raw/` ([ADR-0001](adr/0001-raw-and-derived-knowledge.md)).
   Both are personal data and stay out of git, together with `evals/`; the repo
   holds only the solution stack ([ADR-0012](adr/0012-knowledge-data-outside-git.md)).
2. **Plain OKF, nothing more (yet).** The graph is an OKF v0.3 bundle: Markdown plus YAML
   frontmatter and Markdown links. No database, no index service, no embeddings
   ([ADR-0002](adr/0002-okf-as-knowledge-format.md)). Search is a throwaway in-memory
   BM25 index built per query ([ADR-0010](adr/0010-question-answering-search-and-checks.md)).
3. **Provenance on every claim.** Concepts cite their sources through `sources[]` and
   footnotes. Videos are cited with timestamp deep links, web pages with section
   anchor links (`[§ Section](url#id)`).
4. **Deterministic where possible, agentic where needed.** Python scripts that live
   inside the skills handle fetching, hashing, status, indexing and validation. LLM
   agents only extract and merge.

5. **One stack, separate domains.** Each domain (`domains/<name>/`) is a complete,
   independent knowledge base with its own inputs, graph, types, probes and site. The
   skills are shared, and search covers all domains
   ([ADR-0016](adr/0016-knowledge-domains.md)). Unless said otherwise, `raw/`,
   `knowledge/`, `evals/` and `site/` in this document are inside a domain.

## System view

```mermaid
flowchart LR
  subgraph External
    YT[YouTube]
    WEB[Web articles]
    OTHER[other sources, later]
  end
  subgraph Repo
    subgraph D["domains/&lt;name&gt;/ (one per domain)"]
    RAW[(raw/ - gitignored<br/>immutable inputs + metadata)]
    KG[(knowledge/ - gitignored<br/>OKF v0.3 bundle)]
    end
    C[concept/ - architecture docs]
  end
  YT -- yt-transcribe skill --> RAW
  YT -. yt-likes skill<br/>lists new videos per<br/>domain playlist .-> U[User picks]
  WEB -- web-transcribe skill --> RAW
  OTHER -. future ingest skills .-> RAW
  RAW -- raw-to-knowledge-base skill --> KG
  KG -- read by --> A[Agents / human Q&A]
  KG -- summary-to-telegram skill<br/>new Sources only --> TG[Telegram group]
  KG -- knowledge-to-html skill --> SITE[(site/ - gitignored<br/>static HTML + BM25 search)]
  SITE -- file:// in a browser --> H[Human reader]
```

## Component view

| Component | Location | Responsibility |
|---|---|---|
| `yt-transcribe` skill | `.agent/skills/yt-transcribe/` | YouTube URL → `raw/<date>-<channel>-<title>--<id>.md` (frontmatter metadata plus a timestamped transcript). |
| `yt-likes` skill | `.agent/skills/yt-likes/` | Lists the videos added to each domain's playlist since `YT_SINCE`, through the YouTube Data API with OAuth (device flow); guides credential setup. Lists only, ingests nothing yet ([ADR-0015](adr/0015-youtube-likes-as-ingest-trigger.md)). |
| `web-transcribe` skill | `.agent/skills/web-transcribe/` | Article URL → `raw/<date>-<site>-<title>--<urlkey>.html` (standalone, article only) + `.html.json` sidecar + `.assets/` images ([ADR-0006](adr/0006-web-pages-as-raw-input.md)). |
| `raw-to-knowledge-base` skill | `.agent/skills/raw-to-knowledge-base/` | Orchestrator: status → parallel extraction subagents → merge → index → validate. |
| `kb.py` | `…/raw-to-knowledge-base/scripts/` | Deterministic steps: `status`, `apply-staging` (moves new concepts, merges additions from new sources, [ADR-0008](adr/0008-mechanical-merge-in-apply-staging.md)), `index`, `validate`, `sha256`, `text` (HTML → Markdown for extraction; selects ≤ 8 images per source for the extractor to view, [ADR-0007](adr/0007-images-read-by-extractor.md)). |
| `kb_domains.py` | `…/raw-to-knowledge-base/scripts/` | Finds the domains and their directories; imported by the scripts of all skills ([ADR-0016](adr/0016-knowledge-domains.md)). |
| `kb.py search` | `…/raw-to-knowledge-base/scripts/` | BM25-ranked paths (concepts + raw text chunks) for a question over all domains (or one), from an in-memory SQLite FTS5 index; `eval-search` scores it against the probes ([ADR-0010](adr/0010-question-answering-search-and-checks.md)). |
| Prompt hook | `.claude/settings.json` | Runs `kb.py search --hook` on every question typed in Claude Code and adds the hits to the agent's context. |
| Extraction guide | `…/raw-to-knowledge-base/references/extraction-guide.md` | The contract and templates for an extraction subagent, including its probe questions. |
| Domain definition | `domains/<name>/domain.md` | Title, scope, extra concept types and extraction hints. |
| Probes | `evals/probes/<source slug>.json` | 5–8 questions + answers per Source, checked after each ingest ([ADR-0011](adr/0011-probe-questions-for-dropped-facts.md)). |
| `summary-to-telegram` skill | `.agent/skills/summary-to-telegram/` | Sends the header and Summary of each not-yet-sent Source concept, stripped of graph references and tagged `#<domain>`, to a Telegram group; on request (`--details`) it also attaches a standalone HTML page with the Key points ([ADR-0005](adr/0005-summary-to-telegram.md), [ADR-0009](adr/0009-short-telegram-message-and-html-details.md)). |
| `knowledge-to-html` skill | `.agent/skills/knowledge-to-html/` | `knowledge/` → `site/` per domain, linked to each other: static HTML opened from the filesystem (no server) with backlinks, footnotes linked to their Sources, and in-page BM25 search ranked like `kb.py search` from FTS5 postings precomputed at build time ([ADR-0013](adr/0013-static-html-site-with-browser-bm25.md)). |
| README screenshots | `docs/images/` | PNGs of `site/` for the README, captured by `knowledge-to-html/scripts/screenshots.py` (Playwright, dev-only) from public sources only ([ADR-0014](adr/0014-readme-screenshots.md)). |
| Knowledge graph | `knowledge/` | The OKF bundle (bundle root = `knowledge/`). |

Skills live in `.agent/skills/`. `.claude/skills` is a symlink to it, so Claude Code
picks them up as well.

## Data model

**domains/<name>/** holds `domain.md`, `raw/`, `knowledge/`, `evals/`, `site/` and
`.telegram-sent.json`. The domain of a source is decided when it is saved (playlist,
`--domain` or folder). Concepts never link into another domain.

**raw/** (flat, no subfolders). One file per input. Text inputs carry their metadata
in YAML frontmatter, which at minimum includes the origin URI (`source_url`) and the
retrieval time and tool. A binary or HTML input `x.pdf` gets a sidecar `x.pdf.json` with the
same metadata. Exception: a web page `x.html` keeps its images in `x.assets/`
(content-hash names, so the HTML's hash covers them; [ADR-0006](adr/0006-web-pages-as-raw-input.md)). Raw files are never edited by hand. A re-fetch replaces the file, and
the source then counts as *changed*.

**knowledge/**: an OKF v0.3 bundle, laid out by type ([ADR-0004](adr/0004-concept-types-and-layout.md)):

```
knowledge/
  index.md          # generated; bundle metadata (okf_version "0.3")
  log.md            # OKF change log, newest first
  sources/          # type: Source        - one per raw file (1:1, deterministic slug)
  people/           # type: Person
  organizations/    # type: Organization
  tools/            # type: Tool
  topics/           # type: Topic
  practices/        # type: Practice      - rules, guidelines, how-tos
  <dir>/            # extra types of this domain, from domain.md `types`
```

Project extension keys (OKF §4.1 `x-` prefix, `pka` = personal-knowledge-assistant):

| Key | On | Meaning |
|---|---|---|
| `x-pka-raw: {file, sha256}` | Source | Which raw file this Source was built from, and its hash at ingest time. |
| `x-pka-source: {...}` | Source | Facts specific to the source kind: `kind` plus channel, duration, … (video) or site, author, published (web page). |

Provenance chain: atomic concept → `sources[].resource: /sources/<slug>.md` → Source
concept → `x-pka-raw.file` (local raw file) and `resource` (original URI).
`generated.by` records which agent or model wrote a concept. There is no `verified`
yet, so every concept is in the *unverified* trust tier until a human reviews it.

## Ingest flow

See [ADR-0003](adr/0003-ingest-state-and-concurrency.md).

1. `kb.py status` lists the pending raw files: *new* (no Source concept references the
   file) or *changed* (sha256 mismatch). There is no manifest.
2. One extraction subagent per pending file, all running in parallel. Each one writes
   only its own Source concept and `knowledge/.staging/<slug>/`.
3. The orchestrator runs `kb.py apply-staging`. New concepts move into the bundle,
   additions from sources new to an existing concept are merged mechanically
   ([ADR-0008](adr/0008-mechanical-merge-in-apply-staging.md)), and the remaining
   conflicts are merged by the orchestrator, one at a time.
4. `kb.py index`, then a `log.md` entry, then `kb.py validate`.
5. Probe check: a grader subagent answers each new source's probe questions from the
   concepts only; the orchestrator adds the facts it missed, then `kb.py eval-search`
   ([ADR-0011](adr/0011-probe-questions-for-dropped-facts.md)).
6. `knowledge-to-html` rebuilds `site/` ([ADR-0013](adr/0013-static-html-site-with-browser-bm25.md)).
7. `summary-to-telegram` sends every Source not yet listed in the gitignored
   `.telegram-sent.json` (once per Source; changes are not resent). A send failure
   doesn't fail the ingest ([ADR-0005](adr/0005-summary-to-telegram.md)).

## Local data, state and secrets (gitignored)

| File | Purpose |
|---|---|
| `.env` | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (template: `.env.sample`); `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `YT_SINCE` and `YT_PLAYLIST_<DOMAIN>`, written by `yt-likes`. Environment variables override it. |
| `domains/<name>/.telegram-sent.json` | Slugs of Source concepts already sent to Telegram. |
| `domains/<name>/site/` | The rendered HTML site; derived. Each build writes only the changed files and removes stale ones. |

## Known limitations / deliberately deferred

- Domains are no access boundary: every session searches all of them. Private data needs
  a separate installation (ADR-0016).
- `domains/` is not versioned, so it needs a backup outside
  git, and a fresh clone starts empty. See ADR-0001 and ADR-0012.
- No persistent search index and no embeddings (the site's `search-index.js` is a
  build output, not a service). BM25 misses paraphrases without
  shared words; add an embedding ranker next to it only if `eval-search` shows it matters.
- No human verification workflow (`verified`), and no `stale_after`.
- Telegram is outbound only. Asking the bot questions needs a long-running process
  and a new ADR.
- Mechanical merges append one attributed section per source rather than weaving
  facts together; hand merges depend on the orchestrating agent, and nothing detects duplicate
  concepts beyond slug reuse.
