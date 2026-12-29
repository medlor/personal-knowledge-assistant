# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""List the videos added to each domain's YouTube playlist since a date.

Reads your playlists through the YouTube Data API v3 with OAuth (scope youtube.readonly,
Google's device flow, so no local web server is needed). See
concept/adr/0015-youtube-likes-as-ingest-trigger.md and 0016-knowledge-domains.md.

Usage (from the repo root):
    uv run .agent/skills/yt-likes/scripts/yt_likes.py list [--domain <name>]
    uv run .agent/skills/yt-likes/scripts/yt_likes.py auth --client-json <file>   # step 1
    uv run .agent/skills/yt-likes/scripts/yt_likes.py auth --device-code <code>   # step 2
    uv run .agent/skills/yt-likes/scripts/yt_likes.py set [--domain <name> --playlist likes|<id>|<url>] [--since today|YYYY-MM-DD]

Config in <repo>/.env (written by `auth` and `set`; environment variables override it):
YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN, YT_SINCE and one YT_PLAYLIST_<DOMAIN> per domain
(upper case, "-" as "_").

Prints one JSON object. `list` answers {"ok": false, "need": "auth"|"playlist"|"since", ...}
when something must be set up first. Exit code 1 on any failure.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "raw-to-knowledge-base" / "scripts"))
import kb_domains  # noqa: E402

ENV_FILE = kb_domains.REPO_ROOT / ".env"
PLAYLIST_PREFIX = "YT_PLAYLIST_"
KEYS = ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "YT_SINCE")
SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
DEVICE_URL = "https://oauth2.googleapis.com/device/code"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
LIKES = "LL"  # the authorized user's "Liked videos" playlist
MAX_PAGES = 100  # 50 items per page
AUTH_HINT = "Run the OAuth setup: see 'Set up credentials' in .agent/skills/yt-likes/SKILL.md."


class ApiError(Exception):
    def __init__(self, status: int, body: dict):
        self.status, self.body = status, body
        err = body.get("error")
        if isinstance(err, dict):  # YouTube API style
            self.code, msg = err.get("status", ""), err.get("message")
        else:  # OAuth style
            self.code, msg = err or "", body.get("error_description")
        super().__init__(f"HTTP {status}: {msg or self.code or body}")


# --------------------------------------------------------------------------- .env


def load_env(path: Path | None = None) -> dict[str, str]:
    """KEY=VALUE lines from .env, overridden by real environment variables."""
    path = path or ENV_FILE
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            env[key.strip().removeprefix("export ").strip()] = value.strip().strip("'\"")
    for key, value in os.environ.items():
        if value and (key in KEYS or key.startswith(PLAYLIST_PREFIX)):
            env[key] = value
    return env


def playlist_key(domain: str) -> str:
    return PLAYLIST_PREFIX + domain.upper().replace("-", "_")


def save_env(updates: dict[str, str], path: Path | None = None) -> None:
    """Set keys in .env in place (replacing existing lines), append the rest; mode 600."""
    path = path or ENV_FILE
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    todo = dict(updates)
    for i, line in enumerate(lines):
        key = line.partition("=")[0].strip().removeprefix("export ").strip()
        if "=" in line and not line.lstrip().startswith("#") and key in todo:
            lines[i] = f"{key}={todo.pop(key)}"
    lines += [f"{k}={v}" for k, v in todo.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


# --------------------------------------------------------------------------- http


def http(url: str, data: dict | None = None, token: str | None = None) -> dict:
    """GET (data None) or form POST; returns the JSON body or raises ApiError."""
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read())
        except ValueError:
            payload = {"error": e.reason}
        raise ApiError(e.code, payload) from None


# --------------------------------------------------------------------------- auth


def read_client_json(path: Path) -> tuple[str, str]:
    """client_id/client_secret from a Google OAuth client JSON (any top-level key)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    for block in [data, *(v for v in data.values() if isinstance(v, dict))]:
        if block.get("client_id") and block.get("client_secret"):
            return block["client_id"], block["client_secret"]
    raise ValueError(f"no client_id/client_secret in {path}")


def auth_start(client_json: Path) -> dict:
    client_id, secret = read_client_json(client_json)
    save_env({"YT_CLIENT_ID": client_id, "YT_CLIENT_SECRET": secret})
    r = http(DEVICE_URL, {"client_id": client_id, "scope": SCOPE})
    return {"ok": True, "step": "approve", "verification_url": r.get("verification_url") or r.get("verification_uri"),
            "user_code": r["user_code"], "device_code": r["device_code"],
            "expires_in": r["expires_in"]}


def auth_finish(device_code: str, env: dict, timeout: int = 600, sleep=time.sleep) -> dict:
    data = {"client_id": env.get("YT_CLIENT_ID", ""), "client_secret": env.get("YT_CLIENT_SECRET", ""),
            "device_code": device_code, "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}
    interval, waited = 5, 0
    while waited <= timeout:
        try:
            r = http(TOKEN_URL, data)
        except ApiError as e:
            if e.code == "authorization_pending":
                pass
            elif e.code == "slow_down":
                interval += 5
            else:  # access_denied, expired_token, invalid_client, ...
                return {"ok": False, "need": "auth", "reason": str(e), "hint": AUTH_HINT}
        else:
            save_env({"YT_REFRESH_TOKEN": r["refresh_token"]})
            return {"ok": True, "step": "done"}
        sleep(interval)
        waited += interval
    return {"ok": False, "need": "auth", "reason": "not approved in time", "hint": AUTH_HINT}


def access_token(env: dict) -> str:
    """Fresh access token from the stored refresh token; ApiError/KeyError if unusable."""
    missing = [k for k in KEYS[:3] if not env.get(k)]
    if missing:
        raise KeyError(", ".join(missing) + " not set")
    r = http(TOKEN_URL, {"client_id": env["YT_CLIENT_ID"], "client_secret": env["YT_CLIENT_SECRET"],
                         "refresh_token": env["YT_REFRESH_TOKEN"], "grant_type": "refresh_token"})
    return r["access_token"]


# --------------------------------------------------------------------------- list


def parse_playlist(value: str) -> str:
    """'likes' / 'LL' / playlist id / any URL with ?list=<id> -> playlist id."""
    value = value.strip()
    if value.lower() in ("likes", "liked", "ll", ""):
        return LIKES
    m = re.search(r"[?&]list=([\w-]+)", value)
    return m.group(1) if m else value


def parse_since(value: str, today: dt.date | None = None) -> str:
    if value.strip().lower() == "today":
        return (today or dt.date.today()).isoformat()
    return dt.date.fromisoformat(value.strip()).isoformat()


def fetch_items(playlist: str, since: str, token: str, raw_dir: Path) -> list[dict]:
    """Playlist entries added on or after `since` (YYYY-MM-DD), as the API orders them."""
    out, page = [], None
    for _ in range(MAX_PAGES):
        params = {"part": "snippet,contentDetails", "playlistId": playlist, "maxResults": 50}
        if page:
            params["pageToken"] = page
        r = http(f"{ITEMS_URL}?{urllib.parse.urlencode(params)}", token=token)
        older = False
        for item in r.get("items", []):
            sn = item["snippet"]
            added = sn.get("publishedAt", "")
            if added[:10] < since:
                older = True
                continue
            if "videoOwnerChannelTitle" not in sn:  # private or deleted video
                continue
            vid = item["contentDetails"]["videoId"]
            out.append({
                "video_id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": sn.get("title", ""),
                "channel": sn["videoOwnerChannelTitle"],
                "added_at": added,
                "published_at": item["contentDetails"].get("videoPublishedAt", ""),
                "in_raw": any(raw_dir.glob(f"*--{vid}.md")),
            })
        page = r.get("nextPageToken")
        # likes are newest first: once we see an older one, the rest is older too
        if not page or (older and playlist == LIKES):
            break
    return out


def cmd_list(env: dict, domain: str | None = None) -> dict:
    domains = kb_domains.select(domain)
    try:
        token = access_token(env)
    except KeyError as e:
        return {"ok": False, "need": "auth", "reason": f"no credentials yet ({e.args[0]})", "hint": AUTH_HINT}
    except ApiError as e:
        reason = {"invalid_grant": "refresh token expired or revoked",
                  "invalid_client": "client id/secret rejected",
                  "unauthorized_client": "client id/secret rejected"}.get(e.code, str(e))
        return {"ok": False, "need": "auth", "reason": reason, "hint": AUTH_HINT}
    playlists = {d: parse_playlist(env[playlist_key(d)]) for d in domains if env.get(playlist_key(d))}
    missing = [d for d in domains if d not in playlists]
    if not playlists:
        return {"ok": False, "need": "playlist", "domains": missing,
                "hint": "Ask which playlist feeds which domain, then run `set --domain <name> --playlist`."}
    since = env.get("YT_SINCE")
    if not since:
        return {"ok": False, "need": "since", "hint": "Ask whether to start from today, then run `set --since`."}
    results = []
    for d, playlist in playlists.items():  # one bad playlist doesn't hide the others
        entry = {"domain": d, "playlist": playlist}
        try:
            entry["videos"] = fetch_items(playlist, since, token, kb_domains.path(d, "raw"))
            entry["count"] = len(entry["videos"])
        except ApiError as e:
            entry["error"] = f"playlist {playlist}: {e}"
        results.append(entry)
    return {"ok": not any("error" in r for r in results), "since": since, "domains": results,
            "without_playlist": missing}


# --------------------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list", help="list videos added since YT_SINCE, per domain")
    ls.add_argument("--domain", help="only this domain (default: all)")
    a = sub.add_parser("auth", help="OAuth device flow: --client-json, then --device-code")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--client-json", type=Path, help="OAuth client JSON downloaded from Google Cloud")
    g.add_argument("--device-code", help="device_code from step 1; waits until approved")
    s = sub.add_parser("set", help="store a domain's playlist / the start date in .env")
    s.add_argument("--domain", help="the domain the playlist feeds")
    s.add_argument("--playlist", help="likes, a playlist id or URL")
    s.add_argument("--since", help="today or YYYY-MM-DD")
    args = ap.parse_args(argv)

    try:
        if args.cmd == "list":
            result = cmd_list(load_env(), args.domain)
        elif args.cmd == "auth" and args.client_json:
            result = auth_start(args.client_json)
        elif args.cmd == "auth":
            result = auth_finish(args.device_code, load_env())
        else:
            updates = {}
            if args.playlist is not None:
                updates[playlist_key(kb_domains.pick(args.domain))] = parse_playlist(args.playlist)
            if args.since is not None:
                updates["YT_SINCE"] = parse_since(args.since)
            if not updates:
                raise ValueError("set needs --playlist and/or --since")
            save_env(updates)
            result = {"ok": True, "set": updates}
    except (ApiError, ValueError, OSError) as e:
        result = {"ok": False, "error": str(e)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
