# ADR-0009: Short Telegram message, HTML page for details on request

Status: accepted · 2026-12-10 · amends [ADR-0005](0005-summary-to-telegram.md)

## Context

The ADR-0005 messages (header + Summary + Key points) are long. On a phone they become
several message bubbles that cannot be shown full screen. I only want to know what was
added to the knowledge base, and to read more only when I ask for it. We tried a
Telegraph page in Instant View (pages are public and can't be deleted, and image upload
is disabled) and an attached HTML file (private and needs no extra service).

## Decision

- **Default message:** the ADR-0005 header (title, channel/author · date, description,
  link to the original), then the Summary only. Key points are no longer in the message.
- **`--details`:** the same message, followed by an HTML file (`sendDocument`, sent as a
  reply to the message) that holds the header plus Summary and Key points. It is a
  standalone, mobile-friendly page (viewport meta, dark mode, no external resources)
  with the same graph-reference stripping. It is only used when the user asks for details.
  The file is generated in memory and is not stored anywhere.
- No new service: this is the same Telegram Bot API. Telegraph was rejected.

## Consequences

- The default feed is short. Details cost one more command, run on the user's request.
- To view the HTML page you download it and open it in a browser/viewer; on iOS this
  takes more steps than on Android.
- `--details` on an already sent Source re-sends its message too (same as passing its slug).
