# ADR-0005: Push new Source summaries to a Telegram group

Status: accepted · 2026-12-09 · message content amended by [ADR-0009](0009-short-telegram-message-and-html-details.md)

## Context

New knowledge only reaches me when I open `knowledge/`. I want a human-readable digest
of each newly ingested source on my phone. The Summary and Key points of a Source
concept are already that digest; they only need their graph plumbing removed. Later the
same channel may become a two-way Q&A bot, but that is out of scope now.

## Decision

- **New skill `summary-to-telegram`** with one stdlib + PyYAML `uv run` script,
  `scripts/send_summaries.py`. It is outbound only: one `sendMessage` call per message
  to the Bot API. No bot framework, no polling, no webhook.
- **Target: one Telegram group** (bot added as member), not a private chat, so the
  feed can later be shared and the same bot can answer questions there.
- **Trigger:** the last step of `raw-to-knowledge-base` (after `validate` passes). It
  can also be run by hand to catch up. A send failure never fails the ingest; the
  unsent Sources simply stay pending.
- **Sent state:** gitignored `.telegram-sent.json` at the repo root, a list of sent
  Source slugs. A Source is sent **once**; a changed Source on re-ingest is not resent.
  No key is written into `knowledge/` (rule 2, rebuild safety). On a fresh clone, run
  `--mark-sent` to avoid re-sending everything.
- **Message content** (Telegram `parse_mode=HTML`, English like the graph):
  - Header: title (bold), channel/author · published date, description (italic), link
    to the original resource (YouTube URL).
  - Body: `# Summary` and `# Key points` only. "People and concepts mentioned" is dropped.
  - Stripped: internal concept links (kept as plain text), timestamp links, footnote
    references and definitions.
  - Over 4096 characters: split into several messages at paragraph or list-item
    boundaries; the header is only in the first message.
- **Header fields** come from `x-pka-source` (`channel`, `published`) with fallbacks to
  OKF keys (`sources[0].author`, `sources[0].last_modified`, `resource`), so non-YouTube
  Sources work too.
- **Secrets:** `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in a gitignored `.env` at the
  repo root; real environment variables override it.

## Consequences

- One external service (Telegram Bot API) and one local state file are added.
- Losing `.telegram-sent.json` means a re-send; `--mark-sent` is the recovery path.
- Corrections to an already sent Source don't reach the group.
- Two-way Q&A later needs a long-running process (polling or webhook) and a new ADR.
  For it, either disable the bot's privacy mode in BotFather or address it with
  `@mention` / commands in the group.
