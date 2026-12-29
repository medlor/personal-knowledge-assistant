"""Unit tests for send_summaries.py. Run:
uv run --no-project --with pytest --with pyyaml pytest .agent/skills/summary-to-telegram/scripts/tests -q
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import send_summaries as ss  # noqa: E402

YT = "https://www.youtube.com/watch?v=abc"

SOURCE = f"""---
type: Source
title: "A & B <Talk>"
description: Short description.
resource: {YT}
sources:
  - {{id: s1, resource: "{YT}", author: "Fallback Author", last_modified: "2026-01-01"}}
x-pka-source: {{kind: youtube-transcript, channel: "Chan | Nel", published: "2026-12-05"}}
---

# Summary

[Jane Doe](/people/jane-doe.md) says X ([00:32]({YT}&t=32s), [01:02]({YT}&t=62s)).[^s1] Rules span ([02:35]({YT}&t=155s)–[08:44]({YT}&t=524s)).[^s1] See [docs](https://example.com/a?b=1&c=2). See [AI verification](/topics/ai-verification.md).

# Key points

1. Rule 1 - [Done means proven](/practices/done-means-proven.md): **prove** it ([02:35]({YT}&t=155s)).[^s1]
2. Second point.

# People and concepts mentioned

* [Jane Doe](/people/jane-doe.md) - someone

[^s1]: Chan, "Talk", 2026-12-05
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(ss.kb_domains, "DOMAINS_DIR", tmp_path / "domains")
    monkeypatch.setattr(ss, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)

    def no_network(*a, **k):
        raise AssertionError("tests must not reach the network")

    monkeypatch.setattr(ss.urllib.request, "urlopen", no_network)
    return add_domain(tmp_path, "ai")


def add_domain(root, name):
    d = root / "domains" / name
    (d / "knowledge/sources").mkdir(parents=True)
    (d / "domain.md").write_text("---\ntitle: x\n---\n")
    (d / "knowledge/sources/src-a.md").write_text(SOURCE, encoding="utf-8")
    (d / "knowledge/sources/index.md").write_text("# Sources\n", encoding="utf-8")
    return d


def rendered(repo) -> str:
    meta, body = ss.read_source(repo / "knowledge/sources/src-a.md")
    return "\n\n".join(ss.render(meta, body))


def test_header_has_relevant_metadata_escaped(repo):
    out = rendered(repo)
    assert out.startswith("<b>A &amp; B &lt;Talk&gt;</b>\nChan | Nel · 2026-12-05\n<i>Short description.</i>\n")
    assert f'<a href="{YT}">' in out
    assert "Fallback Author" not in out  # x-pka-source wins over sources[0]


def test_header_falls_back_to_okf_keys():
    meta = {"title": "T", "sources": [{"author": "Au", "last_modified": "2025-01-01", "resource": "https://x.test"}]}
    assert ss.header(meta) == '<b>T</b>\nAu · 2025-01-01\n<a href="https://x.test">https://x.test</a>'


def test_graph_references_are_stripped(repo):
    out = rendered(repo)
    assert "Jane Doe says X. Rules span." in out
    assert "/people/" not in out and "/topics/" not in out and "/practices/" not in out
    assert "[^" not in out and "&t=" not in out and "00:32" not in out
    assert "AI verification" not in out  # "See <concept>." cross-reference dropped
    assert "People and concepts" not in out and "someone" not in out


def test_external_links_kept(repo):
    out = rendered(repo)
    assert 'See <a href="https://example.com/a?b=1&amp;c=2">docs</a>.' in out


def test_message_has_summary_but_no_key_points(repo):
    out = rendered(repo)
    assert "<b>Summary</b>\nJane Doe says X." in out
    assert "Key points" not in out and "Second point" not in out


def test_html_page_has_summary_and_key_points(repo):
    meta, body = ss.read_source(repo / "knowledge/sources/src-a.md")
    page = ss.render_html(meta, body)
    assert page.startswith("<!doctype html>") and 'name="viewport"' in page
    assert "<h1>A &amp; B &lt;Talk&gt;</h1>" in page and "Chan | Nel · 2026-12-05" in page
    assert f'<a href="{YT}">Original' in page
    assert "<p>Jane Doe says X. Rules span." in page
    assert "<ol><li>Rule 1 - Done means proven: <b>prove</b> it.</li><li>Second point.</li></ol>" in page
    assert "/people/" not in page and "[^" not in page and "someone" not in page
    assert "http" not in page.split("<main>")[0]  # no external resources in <head>
    assert ss.html_filename(meta) == "a-b-talk.html"


def test_split_messages_respects_limit_and_tags():
    blocks = ["<b>H</b>"] + [f'Para {i} <a href="https://x.test/{i}">link {i}</a> ' + "word " * 30 for i in range(20)]
    msgs = ss.split_messages(blocks, limit=300)
    assert len(msgs) > 1 and msgs[0].startswith("<b>H</b>")
    for m in msgs:
        assert ss.tg_len(m) <= 300
        assert m.count("<a ") == m.count("</a>")


def test_oversize_block_is_hard_split():
    block = "Sentence one is here. " * 40
    msgs = ss.split_messages([block.strip()], limit=200)
    assert all(ss.tg_len(m) <= 200 for m in msgs)
    assert " ".join(msgs).split() == block.split()


def test_load_env_and_override(repo, monkeypatch):
    (repo / ".env").write_text('# c\nTELEGRAM_BOT_TOKEN="1:abc"\nexport TELEGRAM_CHAT_ID=-5\n')
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-7")
    assert ss.load_env(repo / ".env") == {"TELEGRAM_BOT_TOKEN": "1:abc", "TELEGRAM_CHAT_ID": "-7"}


def test_send_once_and_state(repo, monkeypatch, capsys):
    ss.ENV_FILE.write_text("TELEGRAM_BOT_TOKEN=1:abc\nTELEGRAM_CHAT_ID=-5\n")
    calls = []
    monkeypatch.setattr(ss, "send_message", lambda t, c, text, preview: calls.append(preview))
    monkeypatch.setattr(ss, "send_document", lambda *a, **k: pytest.fail("no document by default"))
    assert ss.main([]) == 0
    assert calls and calls[0] is True and not any(calls[1:])
    assert json.loads((repo / ".telegram-sent.json").read_text()) == {"sent": ["src-a"]}
    calls.clear()
    assert ss.main([]) == 0 and calls == []  # already sent
    assert ss.main(["src-a"]) == 0 and calls  # explicit slug re-sends


def test_details_sends_message_then_document_reply(repo, monkeypatch, capsys):
    ss.ENV_FILE.write_text("TELEGRAM_BOT_TOKEN=1:abc\nTELEGRAM_CHAT_ID=-5\n")
    calls = []
    monkeypatch.setattr(ss, "send_message", lambda t, c, text, preview: calls.append("msg") or 42)
    monkeypatch.setattr(ss, "send_document",
                        lambda t, c, name, content, caption="", reply_to=None:
                        calls.append((name, "Second point" in content, reply_to)))
    assert ss.main(["src-a", "--details"]) == 0
    assert calls == ["msg", ("a-b-talk.html", True, 42)]


def test_dry_run_details_includes_document(repo, capsys):
    assert ss.main(["--dry-run", "--details"]) == 0
    doc = json.loads(capsys.readouterr().out)["documents"]["ai/src-a"]
    assert doc["filename"] == "a-b-talk.html" and "Second point" in doc["html"]


def test_failure_keeps_source_pending(repo, monkeypatch, capsys):
    ss.ENV_FILE.write_text("TELEGRAM_BOT_TOKEN=1:abc\nTELEGRAM_CHAT_ID=-5\n")

    def boom(*a, **k):
        raise RuntimeError("Telegram: chat not found")

    monkeypatch.setattr(ss, "send_message", boom)
    assert ss.main([]) == 1
    assert json.loads(capsys.readouterr().out)["failed"] == {"ai/src-a": "Telegram: chat not found"}
    assert not (repo / ".telegram-sent.json").exists()


def test_mark_sent_and_dry_run(repo, capsys):
    assert ss.main(["--dry-run"]) == 0
    assert "ai/src-a" in json.loads(capsys.readouterr().out)["messages"]
    assert not (repo / ".telegram-sent.json").exists()
    assert ss.main(["--mark-sent"]) == 0
    assert ss.load_state("ai") == ["src-a"]


def test_missing_config_fails(repo, monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert ss.main([]) == 1


def test_web_page_header_and_section_links_stripped():
    meta = {"title": "Post", "resource": "https://x.test/p",
            "x-pka-source": {"kind": "web-page", "author": "Jane", "site": "X Blog", "published": "2026-12-08"}}
    body = ("# Summary\n\nReverts fell by two thirds "
            "([§ The outer loop](https://x.test/p#outer-loop))[^x-p].\n\n"
            "# Key points\n\n1. Point ([§ A](https://x.test/p#a), [§ B](https://x.test/p#b)).\n")
    out = "\n\n".join(ss.render(meta, body))
    assert out.startswith("<b>Post</b>\nJane · X Blog · 2026-12-08\n")
    assert "Reverts fell by two thirds." in out and "Point" not in out
    assert "#outer-loop" not in out and "§" not in out


def test_domains_have_separate_state_and_hashtags(repo, capsys):
    games = add_domain(repo.parents[1], "board-games")
    assert ss.main(["--mark-sent", "--domain", "ai"]) == 0
    assert (repo / ".telegram-sent.json").exists() and not (games / ".telegram-sent.json").exists()
    capsys.readouterr()
    assert ss.main(["--dry-run"]) == 0
    msgs = json.loads(capsys.readouterr().out)["messages"]
    assert list(msgs) == ["board-games/src-a"]
    assert "\n#board_games · Chan | Nel · 2026-12-05\n" in msgs["board-games/src-a"][0]
    assert ss.main(["src-a", "--dry-run"]) == 1  # same slug in two domains
    assert "pass --domain" in json.loads(capsys.readouterr().out)["error"]
    assert ss.main(["src-a", "--dry-run", "--domain", "ai"]) == 0
