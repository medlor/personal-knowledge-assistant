"""Unit tests for yt_likes.py (no network). Run:
uv run --no-project --with pytest pytest .agent/skills/yt-likes/scripts/tests -q
"""

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yt_likes as yl  # noqa: E402

CREDS = {"YT_CLIENT_ID": "cid", "YT_CLIENT_SECRET": "sec", "YT_REFRESH_TOKEN": "rt"}


def add_domain(root, name):
    d = root / "domains" / name
    (d / "raw").mkdir(parents=True)
    (d / "domain.md").write_text("---\ntitle: x\n---\n")
    return d


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(yl, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(yl.kb_domains, "DOMAINS_DIR", tmp_path / "domains")
    add_domain(tmp_path, "ai")
    for k in (*yl.KEYS, "YT_PLAYLIST_AI", "YT_PLAYLIST_BOARD_GAMES"):
        monkeypatch.delenv(k, raising=False)


def fake_http(routes):
    """routes: list of callables(url, data, token) -> dict, or ApiError to raise, consumed in order."""
    calls = []

    def http(url, data=None, token=None):
        calls.append((url, data, token))
        r = routes.pop(0)
        if isinstance(r, Exception):
            raise r
        return r(url, data, token) if callable(r) else r

    http.calls = calls
    return http


def item(vid, added, title="T", private=False):
    sn = {"title": title, "publishedAt": added}
    if not private:
        sn["videoOwnerChannelTitle"] = "Chan"
    return {"snippet": sn, "contentDetails": {"videoId": vid, "videoPublishedAt": "2026-01-01T00:00:00Z"}}


# ------------------------------------------------------------------ .env


def test_save_env_replaces_and_appends_keeps_comments():
    yl.ENV_FILE.write_text("# c\nTELEGRAM_CHAT_ID=1\nYT_SINCE=2020-01-01\n")
    yl.save_env({"YT_SINCE": "2026-12-11", "YT_PLAYLIST_AI": "LL"})
    assert yl.ENV_FILE.read_text() == "# c\nTELEGRAM_CHAT_ID=1\nYT_SINCE=2026-12-11\nYT_PLAYLIST_AI=LL\n"
    assert yl.ENV_FILE.stat().st_mode & 0o777 == 0o600
    assert yl.load_env()["YT_PLAYLIST_AI"] == "LL"


def test_env_var_overrides_file(monkeypatch):
    yl.save_env({"YT_PLAYLIST_AI": "LL"})
    monkeypatch.setenv("YT_PLAYLIST_AI", "PLx")
    assert yl.load_env()["YT_PLAYLIST_AI"] == "PLx"


# ------------------------------------------------------------------ parsing


@pytest.mark.parametrize("value,expected", [
    ("likes", "LL"), ("LL", "LL"), ("", "LL"), ("PLabc_-1", "PLabc_-1"),
    ("https://www.youtube.com/playlist?list=PLabc", "PLabc"),
    ("https://www.youtube.com/watch?v=x&list=PLdef&index=2", "PLdef"),
])
def test_parse_playlist(value, expected):
    assert yl.parse_playlist(value) == expected


def test_parse_since():
    assert yl.parse_since("today", dt.date(2026, 12, 11)) == "2026-12-11"
    assert yl.parse_since("2026-01-02") == "2026-01-02"
    with pytest.raises(ValueError):
        yl.parse_since("yesterday")


def test_read_client_json(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
    assert yl.read_client_json(p) == ("a", "b")
    p.write_text("{}")
    with pytest.raises(ValueError):
        yl.read_client_json(p)


# ------------------------------------------------------------------ list: guidance


def test_list_without_credentials_asks_for_auth():
    r = yl.cmd_list({})
    assert r["ok"] is False and r["need"] == "auth" and "SKILL.md" in r["hint"]


def test_list_with_revoked_token_asks_for_auth(monkeypatch):
    monkeypatch.setattr(yl, "http", fake_http([yl.ApiError(400, {"error": "invalid_grant"})]))
    r = yl.cmd_list(dict(CREDS))
    assert r["need"] == "auth" and "expired or revoked" in r["reason"]


def test_list_asks_playlist_then_since(monkeypatch):
    monkeypatch.setattr(yl, "http", fake_http([{"access_token": "at"}, {"access_token": "at"}]))
    assert yl.cmd_list(dict(CREDS))["need"] == "playlist"
    assert yl.cmd_list({**CREDS, "YT_PLAYLIST_AI": "LL"})["need"] == "since"


# ------------------------------------------------------------------ list: fetching


def test_list_filters_by_since_and_stops_early_for_likes(monkeypatch):
    (yl.kb_domains.path("ai", "raw") / "2026-x--v1.md").write_text("")
    page1 = {"items": [item("v1", "2026-12-11T08:00:00Z"), item("vp", "2026-12-11T07:00:00Z", private=True),
                       item("v2", "2026-12-10T23:00:00Z")], "nextPageToken": "p2"}
    http = fake_http([{"access_token": "at"}, page1])  # no page 2 requested
    monkeypatch.setattr(yl, "http", http)
    r = yl.cmd_list({**CREDS, "YT_PLAYLIST_AI": "LL", "YT_SINCE": "2026-12-11"})
    assert r["ok"] and r["domains"][0]["count"] == 1
    v = r["domains"][0]["videos"][0]
    assert v["video_id"] == "v1" and v["in_raw"] is True and v["url"].endswith("v=v1")
    assert http.calls[1][2] == "at" and "playlistId=LL" in http.calls[1][0]


def test_list_reads_all_pages_for_other_playlists(monkeypatch):
    page1 = {"items": [item("old", "2020-01-01T00:00:00Z")], "nextPageToken": "p2"}
    page2 = {"items": [item("new", "2026-12-11T00:00:00Z")]}
    http = fake_http([{"access_token": "at"}, page1, page2])
    monkeypatch.setattr(yl, "http", http)
    r = yl.cmd_list({**CREDS, "YT_PLAYLIST_AI": "PLx", "YT_SINCE": "2026-12-01"})
    videos = r["domains"][0]["videos"]
    assert [v["video_id"] for v in videos] == ["new"] and videos[0]["in_raw"] is False
    assert "pageToken=p2" in http.calls[2][0]


def test_list_reports_playlist_error(monkeypatch):
    err = yl.ApiError(404, {"error": {"status": "NOT_FOUND", "message": "playlist not found"}})
    monkeypatch.setattr(yl, "http", fake_http([{"access_token": "at"}, err]))
    r = yl.cmd_list({**CREDS, "YT_PLAYLIST_AI": "PLx", "YT_SINCE": "2026-12-01"})
    assert r["ok"] is False and "playlist not found" in r["domains"][0]["error"]


# ------------------------------------------------------------------ auth


def test_auth_start_stores_client_and_returns_code(tmp_path, monkeypatch):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}}))
    monkeypatch.setattr(yl, "http", fake_http([{"device_code": "dc", "user_code": "ABC-DEF",
                                               "verification_url": "https://www.google.com/device",
                                               "expires_in": 1800, "interval": 5}]))
    r = yl.auth_start(p)
    assert r["user_code"] == "ABC-DEF" and r["device_code"] == "dc"
    assert yl.load_env()["YT_CLIENT_ID"] == "cid"


def test_auth_finish_polls_until_approved(monkeypatch):
    pending = yl.ApiError(428, {"error": "authorization_pending"})
    monkeypatch.setattr(yl, "http", fake_http([pending, pending, {"refresh_token": "new", "access_token": "at"}]))
    r = yl.auth_finish("dc", CREDS, sleep=lambda s: None)
    assert r == {"ok": True, "step": "done"} and yl.load_env()["YT_REFRESH_TOKEN"] == "new"


def test_auth_finish_denied(monkeypatch):
    monkeypatch.setattr(yl, "http", fake_http([yl.ApiError(403, {"error": "access_denied"})]))
    r = yl.auth_finish("dc", CREDS, sleep=lambda s: None)
    assert r["ok"] is False and r["need"] == "auth"


def test_main_set(capsys):
    assert yl.main(["set", "--playlist", "likes", "--since", "2026-12-11"]) == 0
    assert json.loads(capsys.readouterr().out)["set"] == {"YT_PLAYLIST_AI": "LL", "YT_SINCE": "2026-12-11"}
    assert yl.main(["set"]) == 1


def test_list_reads_each_domains_playlist(tmp_path, monkeypatch, capsys):
    games = add_domain(tmp_path, "board-games")
    add_domain(tmp_path, "empty")
    assert yl.main(["set", "--playlist", "PLg"]) == 1  # which domain?
    assert yl.main(["set", "--playlist", "PLg", "--domain", "board-games"]) == 0
    capsys.readouterr()
    assert yl.load_env()["YT_PLAYLIST_BOARD_GAMES"] == "PLg"
    (games / "raw" / "2026-x--v1.md").write_text("")
    err = yl.ApiError(404, {"error": {"status": "NOT_FOUND", "message": "gone"}})
    http = fake_http([{"access_token": "at"}, err, {"items": [item("v1", "2026-12-11T08:00:00Z")]}])
    monkeypatch.setattr(yl, "http", http)
    r = yl.cmd_list({**CREDS, **yl.load_env(), "YT_PLAYLIST_AI": "PLa", "YT_SINCE": "2026-12-01"})
    assert r["ok"] is False and "gone" in r["domains"][0]["error"]  # the other one still lists
    assert r["domains"][1]["domain"] == "board-games" and r["domains"][1]["videos"][0]["in_raw"]
    assert r["without_playlist"] == ["empty"]
