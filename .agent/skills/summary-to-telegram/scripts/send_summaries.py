# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6"]
# ///
"""Send not-yet-sent Source summaries of all domains to a Telegram group.

Each Source becomes a short human-readable message (Telegram HTML): a header with title,
domain hashtag, channel/author, date, description and original link, then the Summary, with all graph
references removed (concept links -> plain text, timestamp and "§ section" citation links
and footnotes dropped). With --details the same message is followed by an attached
standalone HTML page that also holds the Key points.
See concept/adr/0005-summary-to-telegram.md and concept/adr/0009-short-telegram-message-and-html-details.md.

Usage (from the repo root):
    uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py [slug ...]
        [--domain <name>] [--details] [--dry-run] [--mark-sent]

    (no args)    send every Source not listed in its domain's .telegram-sent.json
    --domain     only this domain (default: all)
    slug ...     only these Sources; sent even if already sent before
    --details    also attach an HTML page with Summary and Key points
    --dry-run    print the messages, send nothing, record nothing
    --mark-sent  record as sent without sending (backfill / fresh clone)

Config: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID from the environment or <repo>/.env.
Prints one JSON object; exits 1 if anything failed.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "raw-to-knowledge-base" / "scripts"))
import kb_domains  # noqa: E402

ENV_FILE = kb_domains.REPO_ROOT / ".env"
API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4000  # Telegram allows 4096 UTF-16 units; keep headroom
MESSAGE_SECTIONS = ("Summary",)
DETAIL_SECTIONS = ("Summary", "Key points")

LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
TIMESTAMP_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?$")
FOOTREF_RE = re.compile(r"\[\^[^\]]+\]")
FOOTDEF_RE = re.compile(r"^\[\^[^\]]+\]:.*$", re.M)
TS = "\x00"  # placeholder for a removed timestamp link
TS_GROUP_RE = re.compile(r"\s*\(\s*\x00(?:\s*[,;–—-]\s*\x00)*\s*\)")
BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
LIST_RE = re.compile(r"^(\s*)([*-]|\d+\.)\s+")
ITEM_RE = re.compile(r"^(•|\d+\.) ")
# "See [X](/topics/x.md)." cross-references only point into the graph
SEE_RE = re.compile(r"\s*See (?:also )?\[[^\]]+\]\(/[^)]+\)(?:(?:,| and) \[[^\]]+\]\(/[^)]+\))*\.")


# --------------------------------------------------------------------------- config / state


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
    for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def state_file(domain: str) -> Path:
    return kb_domains.path(domain, ".telegram-sent.json")


def load_state(domain: str) -> list[str]:
    path = state_file(domain)
    if not path.exists():
        return []
    return list(json.loads(path.read_text(encoding="utf-8")).get("sent", []))


def mark_sent(domain: str, slug: str) -> None:
    sent = sorted({*load_state(domain), slug})
    state_file(domain).write_text(json.dumps({"sent": sent}, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- parsing


def read_source(path: Path) -> tuple[dict, str] | None:
    """Return (frontmatter, body) of a Source concept, or None if it isn't one."""
    text = path.read_text(encoding="utf-8")
    m = re.match(r"---\r?\n(.*?)\r?\n---\r?\n?(.*)", text, re.S)
    if not m:
        return None
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict) or meta.get("type") != "Source":
        return None
    return meta, m.group(2)


def sections(body: str) -> dict[str, str]:
    """Top-level '# Heading' sections of a body, by heading text."""
    out: dict[str, str] = {}
    for m in re.finditer(r"^# (.+?)\s*\n(.*?)(?=^# |\Z)", body, re.S | re.M):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def clean_inline(text: str) -> str:
    """Markdown line -> Telegram HTML without graph references."""
    text = SEE_RE.sub("", FOOTREF_RE.sub("", text))
    links: list[str] = []

    def repl(m: re.Match) -> str:
        label, target = m.group(1), m.group(2)
        if TIMESTAMP_RE.match(label.strip()) or label.lstrip().startswith("§"):
            return TS  # citation deep link (video timestamp or "§ Section" of a web page)
        if target.startswith(("http://", "https://")):
            links.append(f'<a href="{html.escape(target, quote=True)}">{html.escape(label)}</a>')
            return f"\x01{len(links) - 1}\x01"
        return label  # internal concept link -> plain text

    text = LINK_RE.sub(repl, text)
    text = TS_GROUP_RE.sub("", text)
    text = text.replace(TS, "")
    text = html.escape(text, quote=False)
    text = BOLD_RE.sub(r"<b>\1</b>", text)
    text = re.sub(r"\x01(\d+)\x01", lambda m: links[int(m.group(1))], text)
    text = re.sub(r"[ \t]+([.,;:!?])", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def clean_block(md: str) -> list[str]:
    """A section body -> list of HTML paragraphs / list items."""
    md = FOOTDEF_RE.sub("", md)
    blocks: list[str] = []
    for para in re.split(r"\n\s*\n", md):
        for line in para.splitlines() if LIST_RE.match(para) else [para.replace("\n", " ")]:
            if not line.strip():
                continue
            m = LIST_RE.match(line)
            if m:
                bullet = m.group(2) if m.group(2)[0].isdigit() else "•"
                blocks.append(f"{bullet} {clean_inline(line[m.end():])}")
            else:
                blocks.append(clean_inline(line))
    return [b for b in blocks if b.strip(" •")]


def source_info(meta: dict) -> tuple[str, str, str]:
    """(byline, published, original url) from x-pka-source with OKF fallbacks."""
    src = (meta.get("sources") or [{}])[0] or {}
    ext = meta.get("x-pka-source") or {}
    # video: channel; web page: "author · site"
    who = ext.get("channel") or " · ".join(
        str(x) for x in (ext.get("author") or src.get("author"), ext.get("site")) if x)
    when = ext.get("published") or src.get("last_modified")
    url = meta.get("resource") or src.get("resource")
    return str(who or ""), str(when or ""), str(url or "")


def header(meta: dict, domain: str = "") -> str:
    who, when, url = source_info(meta)
    lines = [f"<b>{html.escape(str(meta.get('title', '')))}</b>"]
    tag = "#" + domain.replace("-", "_") if domain else ""  # tappable filter in Telegram
    byline = " · ".join(html.escape(x) for x in (tag, who, when) if x)
    if byline:
        lines.append(byline)
    if meta.get("description"):
        lines.append(f"<i>{html.escape(str(meta['description']))}</i>")
    if url:
        lines.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(url)}</a>')
    return "\n".join(lines)


def render(meta: dict, body: str, domain: str = "") -> list[str]:
    """One Source -> list of Telegram HTML messages (header only in the first)."""
    secs = sections(body)
    blocks = [header(meta, domain)]
    for name in MESSAGE_SECTIONS:
        if secs.get(name):
            parts = clean_block(secs[name])
            if parts:
                blocks.append(f"<b>{name}</b>\n" + parts[0])
                blocks.extend(parts[1:])
    return split_messages(blocks)


PAGE_CSS = """
:root { --bg:#fbfaf7; --fg:#1d1d1f; --muted:#6b6b70; --accent:#2f6f9f; --rule:#e4e1da; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#17181a; --fg:#e8e6e3; --muted:#9a9a9f; --accent:#7fb4dd; --rule:#2c2d30; } }
html { -webkit-text-size-adjust:100%; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:18px/1.6 Georgia, "Iowan Old Style", "Times New Roman", serif; }
main { max-width:40rem; margin:0 auto; padding:1.5rem 1.1rem 4rem; }
h1 { font:700 1.6rem/1.25 system-ui, -apple-system, sans-serif; margin:0 0 .4rem; }
.by { font:.9rem system-ui, sans-serif; color:var(--muted); margin:0 0 1.2rem; }
.desc { font-style:italic; border-left:3px solid var(--accent); margin:0 0 1rem; padding:.1rem 0 .1rem 1rem; }
.orig a { font:600 .95rem system-ui, sans-serif; }
h2 { font:700 1.15rem system-ui, sans-serif; margin:2.2rem 0 .6rem; padding-top:1rem;
  border-top:1px solid var(--rule); }
a { color:var(--accent); overflow-wrap:anywhere; }
ol, ul { padding-left:1.4rem; } li { margin:0 0 .9rem; }
li::marker { color:var(--muted); font-family:system-ui, sans-serif; }
"""


def render_html(meta: dict, body: str) -> str:
    """One Source -> standalone, mobile-friendly HTML page (no external resources)."""
    who, when, url = source_info(meta)
    title = html.escape(str(meta.get("title", "")))
    parts = [f"<h1>{title}</h1>"]
    byline = " · ".join(html.escape(x) for x in (who, when) if x)
    if byline:
        parts.append(f'<p class="by">{byline}</p>')
    if meta.get("description"):
        parts.append(f'<p class="desc">{html.escape(str(meta["description"]))}</p>')
    if url:
        parts.append(f'<p class="orig"><a href="{html.escape(url, quote=True)}">Original →</a></p>')
    secs = sections(body)
    for name in DETAIL_SECTIONS:
        blocks = clean_block(secs.get(name, ""))
        if not blocks:
            continue
        parts.append(f"<h2>{name}</h2>")
        items = [b for b in blocks if ITEM_RE.match(b)]
        if items and len(items) == len(blocks):
            tag = "ol" if blocks[0][0].isdigit() else "ul"
            lis = "".join(f"<li>{ITEM_RE.sub('', b)}</li>" for b in blocks)
            parts.append(f"<{tag}>{lis}</{tag}>")
        else:
            parts.extend(f"<p>{b}</p>" for b in blocks)
    return ("<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{title}</title>\n<style>{PAGE_CSS}</style></head>\n"
            "<body><main>\n" + "\n".join(parts) + "\n</main></body></html>\n")


def html_filename(meta: dict) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", str(meta.get("title", "")).lower()).strip("-")[:60].rstrip("-")
    return f"{stem or 'summary'}.html"


# --------------------------------------------------------------------------- splitting


def tg_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _hard_split(block: str, limit: int) -> list[str]:
    """Split an oversize block at sentence ends, else at spaces outside tags."""
    for pattern in (r"(?<=[.!?]) (?![^<]*>)", r" (?![^<]*>)"):
        words = re.split(pattern, block)
        if len(words) > 1 and all(tg_len(w) <= limit for w in words):
            break
    out, cur = [], ""
    for w in words:
        cand = f"{cur} {w}" if cur else w
        if tg_len(cand) > limit and cur:
            out.append(cur)
            cand = w
        cur = cand
    if cur:
        out.append(cur)
    return out


def split_messages(blocks: list[str], limit: int = LIMIT) -> list[str]:
    """Pack blocks into messages, never splitting inside a tag.

    Blocks are separated by a blank line, consecutive list items by a single newline.
    """
    msgs, cur = [], ""
    for block in blocks:
        pieces = [block] if tg_len(block) <= limit else _hard_split(block, limit)
        for piece in pieces:
            last = cur.rsplit("\n", 1)[-1]
            sep = "\n" if ITEM_RE.match(piece) and ITEM_RE.match(last) else "\n\n"
            cand = f"{cur}{sep}{piece}" if cur else piece
            if tg_len(cand) > limit and cur:
                msgs.append(cur)
                cand = piece
            cur = cand
    if cur:
        msgs.append(cur)
    return msgs


# --------------------------------------------------------------------------- telegram


def _call(token: str, method: str, data: bytes, content_type: str) -> dict:
    """POST to the Bot API with retry on rate limits; return the result object."""
    req = urllib.request.Request(
        API.format(token=token, method=method), data=data, headers={"Content-Type": content_type})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as exc:
            data = json.loads(exc.read() or b"{}")
        if data.get("ok"):
            return data.get("result") or {}
        retry = (data.get("parameters") or {}).get("retry_after")
        if retry and attempt < 2:
            time.sleep(int(retry) + 1)
            continue
        raise RuntimeError(f"Telegram: {data.get('description', 'unknown error')}")
    raise RuntimeError("Telegram: retries exhausted")


def send_message(token: str, chat_id: str, text: str, preview: bool) -> int | None:
    """Send one HTML message; return its message_id."""
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": not preview},
    }
    result = _call(token, "sendMessage", json.dumps(payload).encode(), "application/json")
    return result.get("message_id")


def send_document(token: str, chat_id: str, filename: str, content: str,
                  caption: str = "", reply_to: int | None = None) -> None:
    """Upload a text/html file as a document (multipart/form-data)."""
    fields = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if reply_to:
        fields["reply_parameters"] = json.dumps({"message_id": reply_to, "allow_sending_without_reply": True})
    boundary = uuid.uuid4().hex
    body = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in fields.items() if v)
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{filename}"\r\n'
             "Content-Type: text/html; charset=utf-8\r\n\r\n").encode() + content.encode() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    _call(token, "sendDocument", body, f"multipart/form-data; boundary={boundary}")


# --------------------------------------------------------------------------- main


def all_sources(domains: list[str]) -> dict[tuple[str, str], tuple[dict, str]]:
    """(domain, slug) -> (frontmatter, body)."""
    out = {}
    for domain in domains:
        for path in sorted(kb_domains.path(domain, "knowledge", "sources").glob("*.md")):
            if path.name == "index.md":
                continue
            parsed = read_source(path)
            if parsed:
                out[domain, path.stem] = parsed
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("slugs", nargs="*", help="only these Sources (re-sends if already sent)")
    ap.add_argument("--domain", help="only this domain (default: all)")
    ap.add_argument("--details", action="store_true",
                    help="also attach an HTML page with Summary and Key points")
    ap.add_argument("--dry-run", action="store_true", help="print messages, send nothing")
    ap.add_argument("--mark-sent", action="store_true", help="record as sent without sending")
    args = ap.parse_args(argv)

    try:
        domains = kb_domains.select(args.domain)
    except kb_domains.DomainError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    sources = all_sources(domains)
    if args.slugs:
        todo = []
        for slug in args.slugs:
            found = [key for key in sources if key[1] == slug]
            if len(found) != 1:
                error = (f"{slug} exists in several domains, pass --domain" if found
                         else f"unknown Source slug: {slug}")
                print(json.dumps({"ok": False, "error": error}))
                return 1
            todo += found
    else:
        sent = {d: set(load_state(d)) for d in domains}
        todo = [(d, s) for d, s in sources if s not in sent[d]]

    if args.dry_run:
        out = {"ok": True, "dry_run": True,
               "messages": {f"{d}/{s}": render(*sources[d, s], d) for d, s in todo}}
        if args.details:
            out["documents"] = {f"{d}/{s}": {"filename": html_filename(sources[d, s][0]),
                                             "html": render_html(*sources[d, s])} for d, s in todo}
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if args.mark_sent:
        for d, s in todo:
            mark_sent(d, s)
        print(json.dumps({"ok": True, "marked_sent": [f"{d}/{s}" for d, s in todo]}))
        return 0

    env = load_env()
    token, chat_id = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print(json.dumps({"ok": False, "error": "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing (.env)"}))
        return 1

    done, failed = [], {}
    for domain, slug in todo:
        try:
            meta, body = sources[domain, slug]
            first = None
            for i, msg in enumerate(render(meta, body, domain)):
                mid = send_message(token, chat_id, msg, preview=(i == 0))
                first = first or mid
                time.sleep(1)  # stay well below group rate limits
            if args.details:
                caption = f"<b>{html.escape(str(meta.get('title', '')))}</b>\nSummary and Key points"
                send_document(token, chat_id, html_filename(meta), render_html(meta, body),
                              caption=caption, reply_to=first)
                time.sleep(1)
        except Exception as exc:  # noqa: BLE001 - report and continue with the next Source
            failed[f"{domain}/{slug}"] = str(exc)
            continue
        done.append(f"{domain}/{slug}")
        mark_sent(domain, slug)  # persist after each Source so a crash doesn't cause resends
    print(json.dumps({"ok": not failed, "sent": done, "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
