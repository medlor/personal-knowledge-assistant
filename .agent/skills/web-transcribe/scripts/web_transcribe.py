# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "beautifulsoup4>=4.12",
#     "readability-lxml>=0.8.4",
#     "lxml_html_clean>=0.4",
# ]
# ///
"""Save a web article as a standalone HTML page in raw/ (see concept/adr/0006).

Usage:
    uv run web_transcribe.py <url> [<url> ...] [--domain NAME | --out DIR] [--force]

Prints one JSON line per URL; exits 1 if any URL failed.

Output (default DIR is <repo>/raw):
    <published>-<site>-<title>--<urlkey>.html         article only, no scripts, offline
    <published>-<site>-<title>--<urlkey>.html.json    metadata sidecar
    <published>-<site>-<title>--<urlkey>.assets/      images, content-hash file names

<urlkey> = first 10 hex chars of sha256(normalized canonical URL). If a page with
that key exists it is reused (cache hit) unless --force is given.

Steps (deterministic): normalize URL -> cache check -> fetch -> metadata ->
readability article -> clean (drop active/external content, absolutize links) ->
download images -> inline used CSS variables -> write html, assets, sidecar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import shutil
import sys
import urllib.request
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup, UnicodeDammit
from readability import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "raw-to-knowledge-base" / "scripts"))
import kb_domains  # noqa: E402

TOOL_VERSION = "web-transcribe/0.1.0"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
MIN_WORDS = 150
TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid", "_hsenc", "_hsmi"}
# Active or externally loaded content; links (<a href>) are kept.
DROP_TAGS = ["script", "noscript", "iframe", "frame", "object", "embed", "form", "button",
             "input", "select", "textarea", "link", "meta", "video", "audio", "source", "track",
             "canvas", "template", "dialog"]
CSS = """body{max-width:44rem;margin:2rem auto;padding:0 1rem;font:17px/1.6 system-ui,sans-serif;color:#1f1e1d;background:#fff}
img,svg{max-width:100%;height:auto}figure{margin:2rem 0}figcaption{font-size:.9em;color:#555}
pre{overflow-x:auto;background:#f5f4f0;padding:1rem}table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:.3rem .5rem}
.pka-meta{color:#555;font-size:.9em}"""


# --------------------------------------------------------------------------- url helpers


def normalize_url(url: str) -> str:
    """Canonical form for duplicate detection: lowercase scheme/host, no default port,
    no fragment, no tracking params, sorted query, no trailing slash."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError(f"Not an http(s) URL: {url!r}")
    host = parts.hostname.lower()
    if parts.port and parts.port != {"http": 80, "https": 443}[parts.scheme]:
        host = f"{host}:{parts.port}"
    query = sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS)
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))


def url_key(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()[:10]


def _sanitize(value: str) -> str:
    value = re.sub(r"[^\w\s-]", "", value.lower())
    value = re.sub(r"[\s_]+", "-", value)
    return re.sub(r"-+", "-", value).strip("-")


def build_stem(meta: dict, key: str) -> str:
    date = meta.get("published") or "unknown-date"
    site = _sanitize(meta.get("site_name") or "")[:40] or "unknown-site"
    title = _sanitize(meta.get("title") or "")[:90].strip("-") or "unknown-title"
    return f"{date}-{site}-{title}--{key}"


# --------------------------------------------------------------------------- network


def fetch(url: str) -> tuple[str, str, bytes]:
    """GET url -> (final_url, content_type, body). Plain HTTP, no JS."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.geturl(), resp.headers.get("Content-Type", ""), resp.read()


def decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type or "")
    return UnicodeDammit(body, [m.group(1)] if m else []).unicode_markup


# --------------------------------------------------------------------------- metadata


def _meta(soup: BeautifulSoup, *keys: str) -> str | None:
    for key in keys:
        tag = soup.find("meta", attrs={"property": key}) or soup.find("meta", attrs={"name": key})
        if tag and tag.get("content", "").strip():
            return tag["content"].strip()
    return None


def _jsonld(soup: BeautifulSoup) -> dict:
    """First JSON-LD object with a datePublished/author (Article-like), else {}."""
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for item in items:
            if isinstance(item, dict) and ("datePublished" in item or "author" in item):
                return item
    return {}


def _ld_author(ld: dict) -> str | None:
    a = ld.get("author")
    a = a[0] if isinstance(a, list) and a else a
    return (a.get("name") if isinstance(a, dict) else a) or None


def _date(value: str | None) -> str | None:
    m = re.match(r"\d{4}-\d{2}-\d{2}", value or "")
    return m.group(0) if m else None


def extract_meta(soup: BeautifulSoup, final_url: str, title: str) -> dict:
    ld = _jsonld(soup)
    canon = soup.find("link", rel="canonical")
    canonical = urljoin(final_url, canon["href"]) if canon and canon.get("href") else final_url
    time_tag = soup.find("time", datetime=True)
    image = _meta(soup, "og:image", "twitter:image")
    site = _meta(soup, "og:site_name") or urlsplit(canonical).hostname
    # "Title / Site", "Title | Site", "Title - Site" -> "Title"
    title = re.sub(rf"\s*[|/·:–—-]\s*{re.escape(site)}\s*$", "", title, flags=re.I) or title
    return {
        "source_url": normalize_url(canonical),
        "title": title,
        "author": _meta(soup, "author", "article:author") or _ld_author(ld),
        "site_name": site,
        "published": _date(_meta(soup, "article:published_time", "date", "dc.date")
                           or ld.get("datePublished")
                           or (time_tag["datetime"] if time_tag else None)),
        "description": _meta(soup, "description", "og:description"),
        "language": (soup.html.get("lang") if soup.html else None) or None,
        "image": urljoin(final_url, image) if image else None,
    }


# --------------------------------------------------------------------------- article


MEDIA_TOKEN = "PKAMEDIA{}PKAMEDIA"
MEDIA_TOKEN_RE = re.compile(r"PKAMEDIA(\d+)PKAMEDIA")


def extract_article(html: str) -> tuple[str, str]:
    """Readability main-content extraction -> (title, article html fragment).

    Readability strips style/width/height (which empties inline SVG charts) and drops
    text-less wrappers (which loses diagram <img>s). So each <svg> and <img> is swapped
    for a text token before and restored verbatim after.
    """
    soup = BeautifulSoup(html, "html.parser")
    media = []
    for el in soup.find_all(["svg", "img"]):
        if el.find_parent("svg"):
            continue
        if el.name == "svg":
            # keep a chart's accessible description (often on a role="img" wrapper)
            holders = [el, el.parent, el.parent.parent if el.parent else None]
            label = next((h.get("aria-label") for h in holders
                          if h is not None and h.get("aria-label")), None)
            if label:
                el["aria-label"], el["role"] = label, "img"
                el.attrs.pop("aria-hidden", None)
        media.append(str(el))
        token = soup.new_string(MEDIA_TOKEN.format(len(media) - 1))
        el.replace_with(token)
        # readability penalizes wrapper classes like "media"/"figure-column"; neutralize
        # the small wrappers (figure, caption box) so the figure stays in place
        parent = token.parent
        while parent is not None and parent.name not in ("body", "article", "[document]") \
                and len(parent.get_text()) < 300:
            parent.attrs.pop("class", None)
            parent.attrs.pop("id", None)
            parent = parent.parent
    doc = Document(str(soup))
    fragment = MEDIA_TOKEN_RE.sub(lambda m: media[int(m.group(1))], doc.summary(html_partial=True))
    return doc.short_title().strip(), fragment


def clean_article(fragment: str, base_url: str) -> BeautifulSoup:
    """Drop active/external content and event handlers, absolutize links."""
    soup = BeautifulSoup(fragment, "html.parser")
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        for attr in [a for a in tag.attrs if a.lower().startswith("on")]:
            del tag[attr]
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith(("javascript:", "data:")):
            a.unwrap()
        elif not href.startswith("#"):
            a["href"] = urljoin(base_url, href)
    return soup


def _img_url(img) -> str | None:
    """Best source of an <img>: largest srcset candidate, else src / lazy-load attrs."""
    srcset = img.get("srcset") or img.get("data-srcset")
    if srcset:
        best = max((c.strip().split() for c in srcset.split(",") if c.strip()),
                   key=lambda c: float(re.sub(r"[^\d.]", "", c[1]) or 0) if len(c) > 1 else 0)
        return best[0]
    for attr in ("src", "data-src", "data-original", "data-lazy-src"):
        if img.get(attr) and not img[attr].startswith("data:"):
            return img[attr]
    return None


def _ext(content_type: str, url: str) -> str:
    ext = mimetypes.guess_extension((content_type or "").split(";")[0].strip()) or ""
    if not ext:
        ext = Path(urlsplit(url).path).suffix.lower()
    return {".jpe": ".jpg", ".jpeg": ".jpg"}.get(ext, ext) or ".bin"


def download_assets(soup: BeautifulSoup, base_url: str, hero: str | None,
                    fetch_fn=fetch) -> tuple[dict[str, tuple[str, bytes]], list[dict], str | None]:
    """Download every <img> (and the hero image) -> content-hash named files.

    Rewrites img src to "<assets-dir>/<name>" placeholders ("{ASSETS}/<name>").
    Returns (files {name: (url, bytes)}, failures, hero placeholder or None).
    """
    files: dict[str, tuple[str, bytes]] = {}
    failed: list[dict] = []
    cache: dict[str, str | None] = {}

    def get(url: str) -> str | None:
        url = urljoin(base_url, url)
        if url not in cache:
            try:
                _, ctype, body = fetch_fn(url)
                if not ctype.startswith("image/"):
                    raise ValueError(f"not an image: {ctype!r}")
                name = hashlib.sha256(body).hexdigest()[:16] + _ext(ctype, url)
                files[name] = (url, body)
                cache[url] = "{ASSETS}/" + name
            except Exception as exc:  # noqa: BLE001 - recorded in the sidecar
                failed.append({"url": url, "error": f"{type(exc).__name__}: {exc}"})
                cache[url] = None
        return cache[url]

    for img in soup.find_all("img"):
        url = _img_url(img)
        local = get(url) if url else None
        for attr in ("srcset", "data-srcset", "sizes", "loading", "data-src",
                     "data-original", "data-lazy-src", "decoding"):
            img.attrs.pop(attr, None)
        if local:
            img["src"] = local
        elif url:
            img["src"] = urljoin(base_url, url)  # stays remote; listed in assets_failed
        else:
            img.decompose()
    return files, failed, (get(hero) if hero else None)


# --------------------------------------------------------------------------- css variables

VAR_RE = re.compile(r"var\(\s*(--[\w-]+)")


DECL_RE = re.compile(r"(--[\w-]+)\s*:\s*([^;{}]+)")


def css_custom_properties(css: str) -> dict[str, str]:
    """Custom properties for a light page: declarations from plain rules, overridden
    by those in "light" contexts (selector or @media). "dark" contexts and other
    @media blocks are skipped. Later declarations win, like the cascade."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    base: dict[str, str] = {}
    light: dict[str, str] = {}
    stack: list[str] = []
    buf = ""

    def emit(decls: str) -> None:
        ctx = " ".join(stack).lower()
        if not stack or "dark" in ctx or ("@media" in ctx and "light" not in ctx):
            return
        target = light if "light" in ctx else base
        for name, value in DECL_RE.findall(decls):
            target[name] = value.strip()

    for ch in css:
        if ch == "{":
            decls, _, prelude = buf.rpartition(";")
            emit(decls)
            stack.append(prelude.strip())
            buf = ""
        elif ch == "}":
            emit(buf)
            if stack:
                stack.pop()
            buf = ""
        else:
            buf += ch
    return base | light


def css_variables(page: BeautifulSoup, article_html: str, base_url: str, fetch_fn=fetch) -> str:
    """A :root{} block with the custom properties the article uses (transitively)."""
    used = set(VAR_RE.findall(article_html))
    if not used:
        return ""
    declared: dict[str, str] = {}
    sheets = [s.get_text() for s in page.find_all("style")]
    for link in page.find_all("link", href=True):
        if "stylesheet" in (link.get("rel") or []):
            try:
                _, ctype, body = fetch_fn(urljoin(base_url, link["href"]))
                sheets.append(decode(body, ctype))
            except Exception:  # noqa: BLE001 - colors are cosmetic
                continue
    for sheet in sheets:
        declared.update(css_custom_properties(sheet))
    todo, keep = list(used), {}
    while todo:
        name = todo.pop()
        if name in declared and name not in keep:
            keep[name] = declared[name]
            todo.extend(VAR_RE.findall(declared[name]))
    return ":root{" + ";".join(f"{k}:{v}" for k, v in sorted(keep.items())) + "}" if keep else ""


# --------------------------------------------------------------------------- output


def build_html(meta: dict, article: str, css_vars: str, hero: str | None) -> str:
    byline = " · ".join(escape(x) for x in (meta.get("author"), meta.get("site_name"),
                                            meta.get("published")) if x)
    src = escape(meta["source_url"], quote=True)
    head = [f'<h1>{escape(meta["title"])}</h1>',
            f'<p class="pka-meta">{byline}{" · " if byline else ""}<a href="{src}">{src}</a></p>']
    if meta.get("description"):
        head.append(f'<p class="pka-meta"><em>{escape(meta["description"])}</em></p>')
    if hero:
        head.append(f'<img src="{escape(hero, quote=True)}" alt="">')
    lang = f' lang="{escape(meta["language"], quote=True)}"' if meta.get("language") else ""
    return (f"<!doctype html>\n<html{lang}>\n<head>\n<meta charset=\"utf-8\">\n"
            f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{escape(meta['title'])}</title>\n<style>{CSS}\n{css_vars}</style>\n</head>\n"
            f"<body>\n<article>\n<header>\n" + "\n".join(head) + "\n</header>\n"
            f"{article.strip()}\n</article>\n</body>\n</html>\n")


def find_cached(key: str, out_dir: Path) -> Path | None:
    matches = sorted(out_dir.glob(f"*--{key}.html"))
    return matches[0] if matches else None


def remove_page(html_path: Path) -> None:
    html_path.unlink(missing_ok=True)
    html_path.with_name(html_path.name + ".json").unlink(missing_ok=True)
    shutil.rmtree(html_path.with_suffix(".assets"), ignore_errors=True)


def transcribe(url: str, out_dir: Path, force: bool = False,
               fetch_fn=fetch, now: datetime | None = None) -> tuple[Path, bool]:
    """Full pipeline. Returns (html_path, was_cached)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    requested = normalize_url(url)
    cached = find_cached(url_key(requested), out_dir)
    if cached and not force:
        return cached, True

    final_url, ctype, body = fetch_fn(url)
    if "html" not in ctype:
        raise ValueError(f"not an HTML page: {ctype!r}")
    html = decode(body, ctype)
    page = BeautifulSoup(html, "html.parser")
    title, fragment = extract_article(html)
    meta = extract_meta(page, final_url, title)
    key = url_key(meta["source_url"])
    cached = cached or find_cached(key, out_dir)
    if cached and not force:
        return cached, True

    article = clean_article(fragment, final_url)
    words = len(article.get_text(" ").split())
    if words < MIN_WORDS:
        raise ValueError(f"only {words} words of article text (< {MIN_WORDS}); "
                         "likely JS-rendered, paywalled or not an article")
    files, failed, hero = download_assets(article, final_url, meta.get("image"), fetch_fn)
    article_html = str(article)
    css_vars = css_variables(page, article_html, final_url, fetch_fn)

    stem = build_stem(meta, key)
    out_html = out_dir / f"{stem}.html"
    assets_dir = out_dir / f"{stem}.assets"
    if cached:
        remove_page(cached)
    remove_page(out_html)
    if files:
        assets_dir.mkdir()
        for name, (_, data) in sorted(files.items()):
            (assets_dir / name).write_bytes(data)
    rel = assets_dir.name
    page_html = build_html(meta, article_html.replace("{ASSETS}", rel), css_vars,
                           hero.replace("{ASSETS}", rel) if hero else None)
    out_html.write_text(page_html, encoding="utf-8")
    sidecar = {
        "source_kind": "web-page",
        **meta,
        "requested_url": url,
        "url_key": key,
        "word_count": words,
        "assets": [{"file": f"{rel}/{n}", "url": u} for n, (u, _) in sorted(files.items())],
        "assets_failed": failed,
        "retrieved_at": (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieved_by": TOOL_VERSION,
    }
    out_html.with_name(out_html.name + ".json").write_text(
        json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_html, False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("urls", nargs="+", metavar="url", help="http(s) URL(s) of the article(s)")
    ap.add_argument("--domain", help="save into domains/<domain>/raw/ (required if there are several)")
    ap.add_argument("--out", type=Path, help="save here instead")
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    args = ap.parse_args(argv)
    try:
        out = args.out or kb_domains.path(kb_domains.pick(args.domain), "raw")
    except kb_domains.DomainError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    failed = False
    for url in args.urls:  # one JSON line per URL; a failure doesn't stop the rest
        try:
            path, cached = transcribe(url, out, args.force)
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"ok": False, "url": url, "error": f"{type(exc).__name__}: {exc}"}),
                  flush=True)
            failed = True
            continue
        print(json.dumps({"ok": True, "url": url, "file": str(path), "cached": cached}), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
