---
name: yt-likes
description: >
  List the YouTube videos the user liked (or added to a chosen playlist) since a
  start date, through the YouTube Data API with OAuth, and show them so they can be
  picked for ingest. Guides the user through the one-time Google credential setup and
  asks for the playlist and start date when they are not configured. Use it when the
  user asks for their YouTube likes, liked videos, new videos in their watch/KB
  playlist, or what is new to ingest from YouTube. It does not ingest anything.
---

# yt-likes

Reads one playlist of the user's YouTube account (default: **Liked videos**, id `LL`)
and lists the entries added on or after a start date. It only reads and lists: it
writes nothing to `raw/`. Rationale: `concept/adr/0015-youtube-likes-as-ingest-trigger.md`.

Config is kept in `<repo>/.env`. The script writes it, so the user never edits it:
`YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`, `YT_PLAYLIST`, `YT_SINCE`.

```bash
S=.agent/skills/yt-likes/scripts/yt_likes.py
uv run $S list                                        # main entry
uv run $S auth --client-json <file>                   # auth step 1
uv run $S auth --device-code <device_code>            # auth step 2 (waits up to 10 min)
uv run $S set --playlist likes|<id>|<url> --since today|YYYY-MM-DD
```

Each run prints one JSON object.

## Flow

Always start with `list` and act on its answer. Repeat until it returns `"ok": true`:

| `list` answers | Do |
|---|---|
| `"need": "auth"` | Tell the user the `reason` in one line (no credentials yet / token expired or revoked / client rejected), then follow **Set up credentials**. If a client is already configured and only the token is bad, skip to step 3 there. |
| `"need": "playlist"` | Ask which playlist to watch: **Liked videos (default)**, or another playlist (an ID or URL; a dedicated "to KB" playlist gives more control than likes). Run `set --playlist <answer>`. |
| `"need": "since"` | Ask: "Start from today (only videos added from now on), or from an earlier date?" Default: today. Run `set --since today` or `set --since YYYY-MM-DD`. |
| `"ok": true` | Present the videos (see **Present**). |
| `"error"` | Show it. A playlist error usually means a wrong ID or a private playlist on another account. |

## Set up credentials

Show these steps to the user (once only; they take ~5 minutes):

1. In <https://console.cloud.google.com/> create a project (any name), then go to
   **APIs & Services → Library** and enable **YouTube Data API v3**.
2. **APIs & Services → OAuth consent screen** (Google Auth Platform): user type
   **External**, add yourself as a test user. Under **Branding** fill in the app name,
   support email and developer email, plus an **app home page** and **privacy policy**
   URL: both are required to publish. Any page on a domain you own works (e.g.
   `https://<your-username>.github.io/`); Google doesn't review it for this use.
   Then, under **Audience**, click **Publish app** (status *In production*). Otherwise
   Google expires the token after 7 days. Your own account needs no verification; you
   click through an "unverified app" warning once. (Publishing only lets other people
   see the consent screen for *their* accounts; nobody gets access to yours.)
3. **Credentials → Create credentials → OAuth client ID**, type
   **TVs and Limited Input devices**. Tick **Use this client for an AI-powered agent**
   (an agent runs the script; the tag is a self-declaration and grants no extra
   scopes). If sign-in or `list` then fails with an invalid-token error, create a
   second client without the tick. Then **Download JSON**. Give me the file's path
   (on Windows it's usually `/mnt/c/Users/<you>/Downloads/client_secret_….json`) or
   attach the file.

Then:

- Run `auth --client-json <path>`. This stores the client ID and secret in `.env` and
  returns `verification_url` + `user_code`.
- Show the user both values in full (use `send_to_user` where it's available):
  "Open <verification_url>, enter **<user_code>**, choose your YouTube account and allow
  read access."
- Right away, run `auth --device-code <device_code>` (Bash timeout 600000). It returns
  as soon as the user approves. On `"need": "auth"` (denied or timed out), show the
  reason and offer to retry.
- If a client is already configured (step 3 in the table above), run step 1 again
  with the same JSON file. If the file is gone, ask for it again.
- Then run `list` again.

Never print the client secret or the refresh token, and never ask the user to edit `.env`.

## Present

Show a short table, newest first: added date, title (linked to `url`), channel, and
whether the video is already in `raw/` (`in_raw`). Give the total. Mention the playlist
and the start date (`since`) so the user knows what was checked. If the list is
empty, say so: with `since` = today, only videos liked from now on show up.

Stop here. Don't run `yt-transcribe` or the ingest unless the user asks. The video
URLs can be handed to `yt-transcribe` as they are.

## Tests

```bash
uv run --no-project --with pytest pytest .agent/skills/yt-likes/scripts/tests -q
```
