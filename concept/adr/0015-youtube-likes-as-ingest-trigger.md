# ADR-0015: YouTube likes as an ingest trigger

Status: accepted (step 1: list only) · 2026-12-11 · one playlist per domain since [ADR-0016](0016-knowledge-domains.md)

## Context

Liking a video on YouTube is the most natural way to mark it as worth keeping. YouTube
has no push or webhook for likes (PubSubHubbub covers only channel uploads), so the
likes have to be polled. `raw/` and `knowledge/` stay local (ADR-0012), so the poller
has to run on this machine, not as a cloud job. There are two ways to read likes:
yt-dlp with exported browser cookies, which needs no setup but the cookies expire
silently and are hard to reach from WSL, or the YouTube Data API v3 with OAuth.

## Decision

- **New skill `yt-likes`** (`scripts/yt_likes.py`, standard library only). It reads one
  playlist through the Data API (`playlistItems.list`), scope `youtube.readonly`. The
  default is the user's *Liked videos* (`LL`). Any playlist ID or URL can be set
  instead, for example a dedicated "to KB" playlist. It lists the entries **added** on
  or after a start date (`snippet.publishedAt` of the playlist item = like/add time),
  skips private and deleted videos, and marks the ones already in `raw/`.
- **OAuth device flow** (client type "TVs and Limited Input devices"): no local
  redirect server, so it works from WSL and from an agent session. The user opens a
  Google URL and types a code, while `auth --device-code` waits for approval.
- **Config lives in `.env`**, which only the script writes: `YT_CLIENT_ID`,
  `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `YT_PLAYLIST`, `YT_SINCE`. `list` reports
  what is missing (`need: auth|playlist|since`). The skill then guides the user:
  credential setup, which playlist (default: likes), start date (default: today).
- **Step 1 only lists.** Nothing is transcribed or ingested yet. Next steps, still
  open: hand new IDs to `yt-transcribe`, then run the ingest headless from a local
  timer (cron / systemd / Task Scheduler).

## Consequences

- One-time Google Cloud setup (project, API, consent screen, OAuth client). The
  consent screen is **External** and must be *published* (In production), which needs
  a home page and privacy policy URL (any page on a domain the user owns, e.g.
  `<user>.github.io`). Verification isn't needed for the owner's own account. In
  *Testing* status Google expires the refresh token after 7 days; `list` then answers
  `need: auth` (`invalid_grant`). The *Personal* user type did not work for this setup.
- Each run costs a few API quota units (1 per 50 items) out of the free 10,000 per
  day. Likes come newest first, so paging stops at the first entry older than
  `YT_SINCE`. Other playlists are read in full.
- Not tested against the live API in CI; the tests mock HTTP.
