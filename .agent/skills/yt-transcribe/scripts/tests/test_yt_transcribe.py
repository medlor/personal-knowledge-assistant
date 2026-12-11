"""Unit tests for yt_transcribe (offline; network functions are mocked).

Run: uv run --with pytest --with pyyaml pytest .agent/skills/yt-transcribe/scripts/tests -q
"""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yt_transcribe as t  # noqa: E402

META = {
    "id": "abc12345678",
    "title": "Test Video: Rules!",
    "channel": "Test Channel",
    "channel_url": "https://www.youtube.com/@test",
    "upload_date": "20260414",
    "duration": 125,
    "description": "Line1\nLine2",
    "chapters": [{"start_time": 0, "title": "Intro"}],
}


@pytest.mark.parametrize("value", [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s",
    "https://youtu.be/dQw4w9WgXcQ",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "dQw4w9WgXcQ",
])
def test_parse_video_id(value):
    assert t.parse_video_id(value) == "dQw4w9WgXcQ"


@pytest.mark.parametrize("value", ["not-a-video-id", "short"])
def test_parse_video_id_invalid(value):
    with pytest.raises(ValueError):
        t.parse_video_id(value)


def test_build_filename():
    assert t.build_filename(META) == "2026-04-14-test-channel-test-video-rules--abc12345678.md"


def test_build_filename_missing_fields():
    assert t.build_filename({}) == "unknown-date-unknown-author-unknown-title--unknown-id.md"


def test_fmt_ts():
    assert t.fmt_ts(5.9) == "00:05"
    assert t.fmt_ts(3725) == "1:02:05"


def test_parse_vtt_dedup_and_timestamps():
    vtt = (
        "WEBVTT\nKind: captions\nLanguage: en\n\n"
        "00:00:01.000 --> 00:00:02.000\n<c.colorCCCCCC>Hello</c> world\n\n"
        "00:00:03.000 --> 00:00:04.000\nHello world\n\n"
        "00:00:05.500 --> 00:00:06.000\nGoodbye &amp; thanks\n"
    )
    segs = t.parse_vtt(vtt)
    assert [s.text for s in segs] == ["Hello world", "Goodbye & thanks"]
    assert segs[1].start == 5.5


def test_group_paragraphs():
    segs = [t.Segment(0, "a"), t.Segment(10, "b"), t.Segment(31, "c")]
    paras = t.group_paragraphs(segs, window=30)
    assert [(p.start, p.text) for p in paras] == [(0, "a b"), (31, "c")]


def test_build_markdown_frontmatter_roundtrip():
    md = t.build_markdown(META, [t.Segment(65, "hello")],
                          {"language": "en", "generated": True, "method": "x"})
    _, front, body = md.split("---\n", 2)
    data = yaml.safe_load(front)
    assert data["source_url"] == "https://www.youtube.com/watch?v=abc12345678"
    assert data["channel"] == "Test Channel"
    assert data["upload_date"] == "2026-04-14"
    assert data["description"] == "Line1\nLine2"
    assert data["chapters"] == [{"start": "00:00", "title": "Intro"}]
    assert "[01:05](https://www.youtube.com/watch?v=abc12345678&t=65s) hello" in body


def test_transcribe_writes_and_caches(tmp_path, monkeypatch):
    calls = {"meta": 0}

    def fake_meta(vid):
        calls["meta"] += 1
        return META

    monkeypatch.setattr(t, "fetch_metadata", fake_meta)
    monkeypatch.setattr(t, "fetch_transcript",
                        lambda vid, lang: ([t.Segment(0, "hi")], {"method": "fake"}))
    path, cached = t.transcribe("abc12345678", tmp_path)
    assert not cached and path.exists() and path.parent == tmp_path
    path2, cached2 = t.transcribe("abc12345678", tmp_path)
    assert cached2 and path2 == path and calls["meta"] == 1


def test_fetch_transcript_falls_back(monkeypatch):
    def boom(vid, lang):
        raise RuntimeError("429")

    monkeypatch.setattr(t, "fetch_transcript_api", boom)
    monkeypatch.setattr(t, "fetch_transcript_ytdlp",
                        lambda vid, lang: ([t.Segment(0, "x")], {"method": "yt-dlp-vtt"}))
    segs, info = t.fetch_transcript("abc12345678", "en")
    assert info["method"] == "yt-dlp-vtt"
