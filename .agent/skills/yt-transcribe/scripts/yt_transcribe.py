# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "yt-dlp[default]>=2026.12.6",
#     "youtube-transcript-api>=1.2",
#     "pyyaml>=6",
# ]
# ///
"""Transcribe a YouTube video into a raw Markdown file with YAML metadata.

Usage:
    uv run yt_transcribe.py <url_or_id> [--domain NAME | --out DIR] [--lang en] [--force]

Output: <out>/<upload-date>-<channel>-<title>--<video_id>.md
Default <out> is domains/<domain>/raw. If a file for the video id already exists it is
reused (cache hit) unless --force is given.

Adapted from web-container/container/yt-transcriber/data/src/app/transcriber.py.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import textwrap
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "raw-to-knowledge-base" / "scripts"))
import kb_domains  # noqa: E402

TOOL_VERSION = "yt-transcribe/0.2.0"
PARAGRAPH_SECONDS = 30.0


@dataclass
class Segment:
    start: float  # seconds
    text: str


# --------------------------------------------------------------------------- parsing helpers


def parse_video_id(value: str) -> str:
    """Extract video ID from a full YouTube URL or return the bare ID as-is."""
    match = re.search(r"(?:v=|youtu\.be/|embed/|shorts/|live/)([a-zA-Z0-9_-]{11})", value)
    if match:
        return match.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", value):
        return value
    raise ValueError(f"Cannot parse video ID from: {value!r}")


def _sanitize(value: str) -> str:
    """Lowercase, replace whitespace/special chars with hyphens, collapse runs."""
    value = value.lower()
    value = re.sub(r"[^\w\s-]", "", value)
    value = re.sub(r"[\s_]+", "-", value)
    value = re.sub(r"-+", "-", value)
    return value.strip("-")


def _iso_date(raw: str | None) -> str | None:
    try:
        return datetime.strptime(raw or "", "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def build_filename(meta: dict) -> str:
    """Build <date>-<channel>-<title>--<id>.md from yt-dlp metadata."""
    date = _iso_date(meta.get("upload_date")) or "unknown-date"
    author = _sanitize(meta.get("channel") or meta.get("uploader") or "unknown-author")[:50]
    title = _sanitize(meta.get("title") or "unknown-title")[:100]
    vid = meta.get("id") or "unknown-id"
    return f"{date}-{author or 'unknown-author'}-{title or 'unknown-title'}--{vid}.md"


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&amp;", "&").replace("&gt;", ">").replace("&lt;", "<")
    text = text.replace("\n", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_vtt(content: str) -> list[Segment]:
    """Parse a (YouTube auto-sub) VTT into deduplicated, timestamped segments."""
    segments: list[Segment] = []
    seen: set[str] = set()
    current_start: float | None = None
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")):
            continue
        m = re.match(r"^(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s+-->", line)
        if m:
            h, mi, s, ms = map(int, m.groups())
            current_start = h * 3600 + mi * 60 + s + ms / 1000
            continue
        if re.fullmatch(r"\d+", line):
            continue
        text = _clean(line)
        if text and text not in seen:
            seen.add(text)
            segments.append(Segment(current_start or 0.0, text))
    return segments


def group_paragraphs(segments: list[Segment], window: float = PARAGRAPH_SECONDS) -> list[Segment]:
    """Merge segments into ~window-second paragraphs, each keeping its first start time."""
    paragraphs: list[Segment] = []
    for seg in segments:
        if paragraphs and seg.start - paragraphs[-1].start < window:
            paragraphs[-1].text += " " + seg.text
        else:
            paragraphs.append(Segment(seg.start, seg.text))
    return paragraphs


# --------------------------------------------------------------------------- markdown


def build_markdown(meta: dict, paragraphs: list[Segment], transcript_info: dict) -> str:
    """Assemble YAML frontmatter (provenance metadata) + timestamped transcript body."""
    vid = meta.get("id", "")
    url = f"https://www.youtube.com/watch?v={vid}"
    front = {
        "source_kind": "youtube-transcript",
        "source_url": url,
        "video_id": vid,
        "title": meta.get("title"),
        "channel": meta.get("channel") or meta.get("uploader"),
        "channel_id": meta.get("channel_id"),
        "channel_url": meta.get("channel_url") or meta.get("uploader_url"),
        "upload_date": _iso_date(meta.get("upload_date")),
        "duration_seconds": meta.get("duration"),
        "tags": meta.get("tags") or [],
        "chapters": [
            {"start": fmt_ts(c.get("start_time", 0)), "title": c.get("title")}
            for c in (meta.get("chapters") or [])
        ],
        "transcript_language": transcript_info.get("language"),
        "transcript_generated": transcript_info.get("generated"),
        "transcript_method": transcript_info.get("method"),
        "retrieved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieved_by": TOOL_VERSION,
        "description": (meta.get("description") or "").strip(),
    }
    header = yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=100)
    body = [f"# {meta.get('title', vid)}", "", "## Transcript", ""]
    for p in paragraphs:
        wrapped = textwrap.fill(p.text, width=120)
        body.append(f"[{fmt_ts(p.start)}]({url}&t={int(p.start)}s) {wrapped}")
        body.append("")
    return f"---\n{header}---\n\n" + "\n".join(body).rstrip() + "\n"


# --------------------------------------------------------------------------- network


def _ydl_opts(**extra) -> dict:
    opts: dict = {"quiet": True, "no_warnings": True, "skip_download": True}
    if shutil.which("node") and not shutil.which("deno"):
        opts["js_runtimes"] = {"node": {}}
    opts.update(extra)
    return opts


def fetch_metadata(video_id: str) -> dict:
    """Fetch video metadata via yt-dlp (no download)."""
    import yt_dlp

    url = f"https://www.youtube.com/watch?v={video_id}"
    with yt_dlp.YoutubeDL(_ydl_opts()) as ydl:
        info = ydl.extract_info(url, download=False)
    return ydl.sanitize_info(info)


def fetch_transcript_api(video_id: str, lang: str) -> tuple[list[Segment], dict]:
    """Primary path: youtube-transcript-api (robust against yt-dlp subtitle 429s)."""
    from youtube_transcript_api import YouTubeTranscriptApi

    fetched = YouTubeTranscriptApi().fetch(video_id, languages=[lang, "en"])
    segs, seen = [], set()
    for s in fetched.snippets:
        text = _clean(s.text)
        if text and text not in seen:
            seen.add(text)
            segs.append(Segment(s.start, text))
    info = {
        "language": fetched.language_code,
        "generated": fetched.is_generated,
        "method": "youtube-transcript-api",
    }
    return segs, info


def fetch_transcript_ytdlp(video_id: str, lang: str) -> tuple[list[Segment], dict]:
    """Fallback path: yt-dlp auto-subtitles as VTT."""
    import yt_dlp

    url = f"https://www.youtube.com/watch?v={video_id}"
    with tempfile.TemporaryDirectory() as tmp:
        opts = _ydl_opts(
            writesubtitles=True,
            writeautomaticsub=True,
            subtitleslangs=[lang],
            subtitlesformat="vtt",
            outtmpl=str(Path(tmp) / "transcript"),
        )
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        matches = sorted(Path(tmp).glob("transcript*.vtt"))
        if not matches:
            raise RuntimeError("VTT file not found after yt-dlp run")
        segs = parse_vtt(matches[0].read_text(encoding="utf-8"))
    return segs, {"language": lang, "generated": None, "method": "yt-dlp-vtt"}


def fetch_transcript(video_id: str, lang: str) -> tuple[list[Segment], dict]:
    errors = []
    for fn in (fetch_transcript_api, fetch_transcript_ytdlp):
        try:
            segs, info = fn(video_id, lang)
            if segs:
                return segs, info
            errors.append(f"{fn.__name__}: empty transcript")
        except Exception as exc:  # noqa: BLE001 - try next method
            errors.append(f"{fn.__name__}: {type(exc).__name__}: {exc}")
    raise RuntimeError("No transcript available:\n  " + "\n  ".join(errors))


# --------------------------------------------------------------------------- pipeline


def find_cached(video_id: str, out_dir: Path) -> Path | None:
    matches = sorted(out_dir.glob(f"*--{video_id}.md"))
    return matches[0] if matches else None


def transcribe(video_id: str, out_dir: Path, lang: str = "en",
               force: bool = False) -> tuple[Path, bool]:
    """Full pipeline. Returns (markdown_path, was_cached)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cached = find_cached(video_id, out_dir)
    if cached and not force:
        return cached, True

    meta = fetch_metadata(video_id)
    segments, info = fetch_transcript(video_id, lang)
    markdown = build_markdown(meta, group_paragraphs(segments), info)
    out_path = out_dir / build_filename(meta)
    if cached and cached != out_path:
        cached.unlink()
    out_path.write_text(markdown, encoding="utf-8")
    return out_path, False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("video", help="YouTube URL or 11-char video id")
    ap.add_argument("--domain", help="save into domains/<domain>/raw/ (required if there are several)")
    ap.add_argument("--out", type=Path, help="save here instead")
    ap.add_argument("--lang", default="en", help="preferred transcript language (default: en)")
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    args = ap.parse_args(argv)
    try:
        video_id = parse_video_id(args.video)
        out = args.out or kb_domains.path(kb_domains.pick(args.domain), "raw")
        path, cached = transcribe(video_id, out, args.lang, args.force)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"ok": True, "file": str(path), "cached": cached}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
