---
name: yt-transcribe
description: >
  Transcribe a YouTube video into a raw source file (Markdown + YAML provenance
  metadata, timestamped transcript) in the raw/ folder of a knowledge domain. Invoke this skill
  whenever the user provides a YouTube URL or video ID and wants a transcript, a
  note, or the video's knowledge ingested — even if they don't use the word
  "transcribe". Also invoke when the user runs /yt-transcribe with a URL or ID.
---

# yt-transcribe

Turns a YouTube video into one immutable raw input file for the knowledge graph
(see `concept/` and `AGENTS.md`). It only writes to `raw/`. Building knowledge
from that file is done by the `raw-to-knowledge-base` skill.

## Arguments

1. `<url_or_id>` (required): a full YouTube URL or an 11-character video ID.
2. `--domain <name>` (required when there are several domains): the file goes to
   `domains/<name>/raw/`. Use the domain of the playlist the video came from, else the one
   the user names; if they name none, ask. `kb.py domains` lists them.
3. `--lang <code>`: the language spoken in the video, e.g. `de` (default `en`).

## Run

Requires `uv` (dependencies are declared inline in the script, PEP 723). From the repo root:

```bash
uv run .agent/skills/yt-transcribe/scripts/yt_transcribe.py "<url_or_id>" --domain <name> [--lang en] [--force]
```

The script prints one JSON line: `{"ok": true, "file": "...", "cached": false}`,
or `{"ok": false, "error": "..."}` and exits with code 1.

- **Cache:** if `raw/*--<video_id>.md` already exists, it is returned (`cached: true`).
  Use `--force` to re-fetch. The old file is then replaced, so the source counts as
  *changed* for the next ingest.
- **How it fetches:** metadata comes from `yt-dlp`, using Node as the JS runtime when
  Deno is missing. The transcript comes from `youtube-transcript-api`, with `yt-dlp`
  auto-subtitles as a fallback. YouTube often answers yt-dlp subtitle requests with
  HTTP 429.

## Output format

`raw/<upload-date>-<channel>-<title>--<video_id>.md`:

- YAML frontmatter with provenance: `source_kind: youtube-transcript`, `source_url`,
  `video_id`, `title`, `channel`, `channel_id`, `channel_url`, `upload_date`,
  `duration_seconds`, `chapters`, `transcript_language`, `transcript_generated`,
  `transcript_method`, `retrieved_at`, `retrieved_by`, `description`.
- Body: `## Transcript` with ~30 s paragraphs. Each paragraph is prefixed with a
  deep link `[mm:ss](https://www.youtube.com/watch?v=<id>&t=<s>s)`, so knowledge
  can cite the exact moment.

## Reporting back

Tell the user:
- the path of the raw file,
- whether it was cached or freshly downloaded,
- on error, the error text and the likely cause: no transcript in that language,
  a private or unavailable video, rate limiting (429; retry later), or a network error.

Then suggest running `raw-to-knowledge-base` to ingest it.

## Tests

```bash
uv run --no-project --with pytest --with pyyaml pytest .agent/skills/yt-transcribe/scripts/tests -q
```
