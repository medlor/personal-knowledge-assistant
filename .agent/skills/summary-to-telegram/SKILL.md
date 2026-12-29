---
name: summary-to-telegram
description: >
  Send the summaries of newly ingested sources (Source concepts of all knowledge domains)
  to the user's Telegram group as short human-readable messages: title, domain
  hashtag, channel or author · site, date, description and original link, then the Summary, with all knowledge-graph
  references stripped. With --details it also attaches a standalone HTML page with the
  Key points. Use it as the last step of raw-to-knowledge-base, or when the user asks to
  send, push, post or re-send summaries (or their details) to Telegram.
---

# summary-to-telegram

Outbound only: no polling, no replies. Design and rationale are in
`concept/adr/0005-summary-to-telegram.md` and `concept/adr/0009-short-telegram-message-and-html-details.md`.

## Run

From the repo root:

```bash
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py            # all unsent Sources
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py --dry-run  # preview, no send
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py <slug>     # (re-)send one Source
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py --mark-sent  # record without sending
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py <slug> --details  # message + HTML page
```

- It covers all domains; `--domain <name>` limits it to one. Each message carries the hashtag
  `#<domain>`, which filters the group when tapped. A slug that exists in two domains needs
  `--domain`.
- By default, a message has the header and the Summary only. Use `--details` only when the
  user explicitly asks for more detail on a source. It sends the same message plus an HTML
  file (Summary and Key points) as a reply, which the user downloads and opens.

- "Sent" is tracked per domain in the gitignored `domains/<domain>/.telegram-sent.json` (Source slugs). A Source
  is sent once; a later change to it is not resent unless you pass its slug.
- Config comes from `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in the gitignored `.env`
  (environment variables override it). Never print or commit the token.
- On a fresh clone, run `--mark-sent` first unless the user wants everything resent.

## Output

One JSON object: `{"ok": true, "sent": ["<domain>/<slug>"], "failed": {"<domain>/<slug>": error}}`. Exit 1 if
something failed. Failed Sources stay unsent and are retried on the next run. Report
what was sent and any failures to the user. When it is called from an ingest, a
failure here doesn't make the ingest fail.

Common errors: `chat not found` means the bot isn't in the group or the chat id is
wrong. `Unauthorized` means a bad token. `group chat was upgraded to a supergroup`
means `TELEGRAM_CHAT_ID` must be updated to the new `-100…` id.
