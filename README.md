# Personal Knowledge Assistant

Turn the videos and articles you consume into a personal, searchable knowledge base
that AI agents build and maintain for you, where every fact links back to the exact
place it came from.

You hand your agent a YouTube link or a blog post, or you just add a video to a YouTube
playlist and ask what's new. It saves the original, extracts
the people, tools, topics and practices it mentions into a graph of plain Markdown
files, and can then answer your questions from it, citing the video timestamp or
article section for each claim. You can also browse the knowledge base as a static
HTML site with search, opened straight from disk. Optionally it posts a short summary
of every new source to a Telegram group.

![A practice concept in the HTML site: summary with footnoted claims, tags, the source it came from and the concepts that link to it](docs/images/site-concept.png)

*A concept page from a knowledge base built from 24 claude.dev blog posts and one
YouTube video. Every claim carries a footnote and a `§` link to the section of the
saved article it came from.*

## Goals

- **Capture once, keep forever.** Inputs are stored unmodified in `raw/`. The knowledge
  graph is derived from them and can be rebuilt at any time, for example with a better
  model.
- **Provenance on every claim.** Every concept cites its source with a footnote,
  down to the video timestamp (`&t=754s`) or the article section (`#heading`).
- **Plain files, no services.** The graph is Markdown with YAML frontmatter in the
  [Open Knowledge Format (OKF v0.3)](https://github.com/open-knowledge-format/open-knowledge-format).
  No database, no vector store, no server. Readable by humans, agents and any OKF tool,
  and rendered to static HTML for browsing.
- **Deterministic where possible, agentic where needed.** Python scripts fetch, hash,
  index, validate and search. LLM agents only extract and merge knowledge.
- **Separate domains, one stack.** Unrelated subjects (say AI, finance and games) each get
  their own independent knowledge base, with their own concept types. The skills are
  shared and search covers all of them.
- **Honest answers.** The agent answers from the knowledge base only, checks each
  claim against its source, and says plainly what the knowledge base doesn't contain.

## How it works

```
YouTube lists ─yt-likes─╮
YouTube video ──────────┴─yt-transcribe─┐
                                        ├──▶ raw/ ──raw-to-knowledge-base──▶ knowledge/ ──▶ ask questions
Web article ─────────────web-transcribe─┘   (inputs)    (parallel subagents)  (OKF graph)
                                                                                  ├──knowledge-to-html──▶ site/ (browse + search)
                                                                                  └──summary-to-telegram──▶ Telegram
```

| Skill | Does |
|---|---|
| `yt-transcribe` | YouTube URL → timestamped transcript with metadata in `raw/`. |
| `yt-likes` | Lists the videos added to each domain's playlist (or liked) since a date, via the YouTube Data API; guides the one-time OAuth setup. |
| `web-transcribe` | Article URL(s) → standalone HTML with its images and a metadata sidecar in `raw/`. |
| `raw-to-knowledge-base` | Ingests new or changed files from `raw/`: one extraction subagent per file in parallel, then merge, index, validate and a self-check with probe questions. |
| `knowledge-to-html` | Renders each domain's `knowledge/` as a static HTML site in its `site/` with backlinks, linked footnotes and in-browser BM25 search. Runs after every ingest. |
| `summary-to-telegram` | Posts a short summary of each newly ingested source to Telegram (optional). |

Everything from `raw/` to `site/` exists once per domain, in `domains/<domain>/` (see
[Domains](#domains)).

Questions are answered by the agent itself: in Claude Code a prompt hook runs a BM25
search over the knowledge base on every question and hands the hits to the agent,
which reads the concepts and, where needed, the raw source.

## Requirements

- An agent harness with skills and subagents. The repo is set up for
  [Claude Code](https://docs.claude.com/en/docs/claude-code) (skills, prompt hook and
  default model in `.claude/`); other harnesses can follow `AGENTS.md`.
- [uv](https://docs.astral.sh/uv/). Each script declares its Python dependencies
  inline, so there is no virtualenv to set up (Python 3.12+ is fetched by uv if needed).
- For YouTube: [Deno](https://deno.com/) or Node.js, which `yt-dlp` needs as its
  JavaScript runtime.
- For YouTube playlists (optional): a free Google Cloud project with the YouTube Data
  API v3 enabled (one-time setup of about 5 minutes, guided by the agent).
- For Telegram (optional): a bot token and a group chat ID.

## Quick start

```bash
git clone <this repo> && cd personal-knowledge-assistant
cp .env.sample .env        # only if you want Telegram summaries; then fill it in
claude                     # start Claude Code in the repo
```

Then just talk to the agent. Start with a first domain:

| You say | What happens |
|---|---|
| "Add a domain for board games" | `kb.py add-domain` creates `domains/board-games/`; you agree on its scope and concept types. |
| "Transcribe https://www.youtube.com/watch?v=… for AI" | `yt-transcribe` writes `raw/<date>-<channel>-<title>--<id>.md`. |
| "What's new in my YouTube playlists?" | `yt-likes` lists the new videos per domain and marks the ones already in `raw/`; it asks for credentials, playlists and start date on first use. |
| "Check my playlists and ingest the new videos" | `yt-likes` lists them, `yt-transcribe` saves each one, then `raw-to-knowledge-base` ingests them. |
| "Save https://example.com/blog/post to financial" | `web-transcribe` writes `raw/<date>-<site>-<title>--<key>.html` (+ `.html.json`, `.assets/`). |
| "Add the latest 5 posts of example.com/blog" | The agent reads the blog's RSS feed and saves all five. |
| "Update the knowledge base" | `raw-to-knowledge-base` ingests everything pending into `knowledge/`, rebuilds `site/` and sends the Telegram summaries. |
| "Rebuild the HTML site" | `knowledge-to-html` re-renders `site/` (only changed files are written). |
| "What does my knowledge base say about …?" | The agent searches, reads, checks and answers with citations and a `Found via:` line. |

A fresh clone starts without domains. The first ingest of a domain creates its
`knowledge/` and `evals/`. Any other file (notes, PDFs, …) can be dropped into a domain's
`raw/` directly; binary files need a sidecar `raw/<file>.json` with at least `source_url`,
`retrieved_at` and `title`.

## Domains

```
domains/
  ai/         domain.md  raw/  knowledge/  evals/  site/
  financial/  domain.md  raw/  knowledge/  evals/  site/
  games/      …
```

- `domain.md` holds the title, the scope, extra concept types (e.g. `Game`, `Mechanic`) and
  hints for the extractor (e.g. "date every interest rate").
- A source belongs to the domain it is saved in: by its YouTube playlist, by the domain
  you name, or by the folder you drop it into. The agent asks rather than guesses.
- Domains never link to or merge with each other. Search covers all of them, or one with
  `--domain`.
- Use a few broad domains. They organize, they don't protect: keep private data in a
  separate clone.

Upgrading a clone from before domains, and the reasons behind this:
[ADR-0016](concept/adr/0016-knowledge-domains.md).

## Browsing the knowledge base

| Overview | Search (press `/`) |
|---|---|
| ![Overview page with concept counts per type, most connected concepts and latest sources](docs/images/site-overview.png) | ![Search dropdown ranking concepts for "prompt caching cost"](docs/images/site-search.png) |

![Source page with the article's summary, metadata, links to the original and the saved copy, and the concepts extracted from it](docs/images/site-source.png)

Open `domains/<domain>/site/index.html` in a browser; the header links to the other domains. It works from the filesystem (`file://`), with
no server and no network; from Windows under WSL use
`\\wsl.localhost\<distro>\<repo path>\domains\<domain>\site\index.html`.

The site has one page per concept with a type sidebar and a rail (outline, sources,
"linked from", "links to"), plus type pages, a tag index, the change log and an
overview. Footnotes link to their Source concept, and Source pages link to the
original URL and the saved raw copy (transcripts with timestamp anchors). The search
box (press `/`) ranks concepts and raw text with the same BM25 as `kb.py search`,
computed in the browser from an index built with the site. Pages read fine without
JavaScript.

`site/` is derived, gitignored and rebuilt by every ingest; never edit it by hand.
Details: [ADR-0013](concept/adr/0013-static-html-site-with-browser-bm25.md).

## YouTube playlists (optional)

Your YouTube playlists are your reading list. Create one per domain (e.g. "KB AI", "KB
Games"; they can be private) and add videos from your phone or TV. Then tell the agent
"check my playlists and ingest the new videos": it lists the videos added since your start
date, transcribes the new ones into the playlist's domain and ingests them. Nothing is
ingested without being asked: `yt-likes` only lists, and marks the videos that are
already in `raw/`.

```
$ uv run .agent/skills/yt-likes/scripts/yt_likes.py list
{"ok": true, "since": "2026-12-11", "domains": [
  {"domain": "ai", "playlist": "PL…", "count": 1, "videos": [
    {"title": "AI Evals Full Course: …", "channel": "…", "added_at": "2026-12-11T20:11:26Z",
     "url": "https://www.youtube.com/watch?v=…", "in_raw": false}]}], "without_playlist": []}
```

- **What it watches:** one playlist of yours per domain. *Liked videos* (`likes`) works too.
- **From when:** only videos added on or after a start date (`today` by default), so
  your liking history from earlier years isn't pulled in.
- **Setup:** on first use the agent walks you through it: create a Google Cloud
  project, enable the YouTube Data API v3, publish the OAuth consent screen (so the
  token doesn't expire after 7 days), create a *TVs and Limited Input devices* client
  and hand over its JSON file. You then sign in once by entering a code on the
  Google page the agent shows you. The script stores the client, refresh token,
  playlists and start date in `.env` itself; you never edit it.
- **Access:** read-only (`youtube.readonly`), to your own account only.

Change a playlist or the start date any time:
`yt_likes.py set --domain <domain> --playlist likes|<id>|<url>`, `yt_likes.py set --since today|YYYY-MM-DD`.
Details: [ADR-0015](concept/adr/0015-youtube-likes-as-ingest-trigger.md).

## Telegram setup (optional)

1. Create a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add the bot to a group and get the group's chat ID (it is negative, e.g.
   `-100…`).
3. Put both into `.env` (copied from [`.env.sample`](.env.sample)):
   `TELEGRAM_BOT_TOKEN=…` and `TELEGRAM_CHAT_ID=…`.

Each new source is sent once, as a short message with title, `#<domain>` hashtag, channel
or author, date, description, link and summary. Ask for "details" to also get an HTML page with the key
points. Sent sources are tracked in `domains/<domain>/.telegram-sent.json`.

## Running the scripts by hand

Everything the skills do can also be run directly from the repo root:

```bash
uv run .agent/skills/yt-transcribe/scripts/yt_transcribe.py "https://www.youtube.com/watch?v=…" --domain ai
uv run .agent/skills/web-transcribe/scripts/web_transcribe.py "<url>" ["<url>" …] --domain ai
uv run .agent/skills/yt-likes/scripts/yt_likes.py list                  # new videos per domain since YT_SINCE
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py status          # what is pending? (all domains, or --domain ai)
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py validate        # OKF + project rules
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py search "<question>"
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py eval-search     # search recall over the probes
uv run .agent/skills/knowledge-to-html/scripts/build_site.py              # render every domain's site/
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py --dry-run   # preview messages
uv run .agent/skills/knowledge-to-html/scripts/screenshots.py              # refresh the README images in docs/images/
```

The extraction itself needs an agent; see the `raw-to-knowledge-base` skill.

## Repository layout

| Path | Purpose | In git |
|---|---|---|
| `.agent/skills/` | The six skills, each with its scripts and tests (`.claude/skills` is a symlink). | yes |
| `docs/images/` | README screenshots of the HTML site ([ADR-0014](concept/adr/0014-readme-screenshots.md)). | yes |
| `concept/` | Architecture: [design](concept/design.md) and [decision records (ADRs)](concept/adr/). | yes |
| `AGENTS.md` | Instructions and rules for agents working in this repo (`CLAUDE.md` points to it). | yes |
| `.claude/settings.json` | Claude Code default model and the search prompt hook. | yes |
| `.env.sample` | Template for `.env`. | yes |
| `domains/<domain>/domain.md` | Scope, extra concept types and extraction hints of a domain. | **no** |
| `…/raw/` | Your inputs and their metadata, never edited. | **no** |
| `…/knowledge/` | The domain's knowledge graph. Start reading at `knowledge/index.md`. | **no** |
| `…/site/` | HTML site rendered from `knowledge/`. Open `site/index.html`. | **no** |
| `…/evals/probes/` | Probe questions per source, used to check ingest and search. | **no** |
| `.env` | Telegram and YouTube secrets, playlists. | **no** |

Your data never goes into git, so this repo can be shared without it. **Back up
`domains/` yourself** (a private repo, a synced folder or an archive).
`knowledge/` can be rebuilt from `raw/`, but that means a full re-ingest.

## Tests

```bash
uv run --no-project --with pytest --with pyyaml --with beautifulsoup4 --with pillow \
  --with readability-lxml --with lxml_html_clean --with markdown-it-py --with mdit-py-plugins \
  pytest .agent/skills -q
```

## Contributing

Read [`concept/design.md`](concept/design.md) and [`AGENTS.md`](AGENTS.md) first.
Structural changes (a new concept type, metadata key, tool or service) need an ADR in
`concept/adr/` and an update to the design.

## License

[MIT](LICENSE). The license covers the solution stack in this repo, not the content
you put in `raw/` or the knowledge graph built from it.
