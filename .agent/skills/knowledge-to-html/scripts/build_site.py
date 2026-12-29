# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6", "beautifulsoup4>=4.12", "pillow>=10",
#                 "markdown-it-py>=3", "mdit-py-plugins>=0.4"]
# ///
"""Render each domain's knowledge graph (an OKF bundle) as static HTML in its site/.

The pages open straight from the filesystem (file://): no server, no network, no
external resources. Search is BM25 in the browser over the same documents, weights
and Porter stems as `kb.py search` (ADR-0013); the postings are precomputed here with
SQLite FTS5 so both rank alike.

    uv run .agent/skills/knowledge-to-html/scripts/build_site.py [--domain NAME [--out DIR]]

Every run renders the whole site, then writes only the files that changed and deletes
the ones no longer produced (it is derived, like knowledge/).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
sys.path.insert(0, str(HERE.parents[1] / "raw-to-knowledge-base" / "scripts"))
sys.path.insert(0, str(HERE))
import kb  # noqa: E402
import kb_domains  # noqa: E402
import pages  # noqa: E402

HREF_RE = re.compile(r'href="([^"]*)"')
HEADING_RE = re.compile(r"<h([1-6])>(.*?)</h\1>", re.S)
TAG_RE = re.compile(r"<[^>]+>")
TS_PARA_RE = re.compile(r'<p><a href="[^"]*(?:[?&]|&amp;)t=(\d+)s"[^>]*>')


# --------------------------------------------------------------------------- markdown


def _md():
    from markdown_it import MarkdownIt  # noqa: PLC0415
    from mdit_py_plugins.footnote import footnote_plugin  # noqa: PLC0415
    return MarkdownIt("commonmark", {"html": False}).enable("table").use(footnote_plugin)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", html.unescape(TAG_RE.sub("", text)))
    return re.sub(r"[^a-z0-9]+", "-", text.encode("ascii", "ignore").decode().lower()).strip("-")


def resolve_link(href: str, concept_id: str) -> str | None:
    """Concept id ("people/x") for an internal bundle link, else None.
    Handles bundle-absolute (/people/x.md) and relative (../people/x.md, x.md) links."""
    if re.match(r"^[a-z]+:", href) or href.startswith("#"):
        return None
    path = href.split("#", 1)[0]
    if not path.endswith(".md"):
        return None
    if path.startswith("/"):
        target = path[1:]
    else:
        target = os.path.normpath(os.path.join(os.path.dirname(concept_id), path))
    return target[:-3]


FOOTDEF_RE = re.compile(r"^\[\^([^\]]+)\]:(.*)$", re.M)
FOOTREF_RE = re.compile(r'(<sup class="footnote-ref"><a [^>]*>)\[(\d+)(?::\d+)?\](</a></sup>)')


def link_footnotes(body: str, sources: dict[str, str]) -> str:
    """Append a link to the cited Source concept to each footnote definition."""
    def sub(m: re.Match) -> str:
        res = sources.get(m.group(1))
        return m.group(0) + (f" [→ source]({res})" if res else "")
    return FOOTDEF_RE.sub(sub, body)


def render_markdown(body: str, concept_id: str, md=None) -> tuple[str, list[str], list[list]]:
    """Body Markdown -> (html, outgoing concept ids, toc). Internal links become
    `kb:<id>` placeholders (pages.py maps them to page paths), external links open in a new tab,
    h1 sections are demoted one level (the page title is the h1); headings get ids."""
    md = md or _md()
    out_ids: list[str] = []

    def href(m: re.Match) -> str:
        url = html.unescape(m.group(1))
        target = resolve_link(url, concept_id)
        if target is not None:
            if target not in out_ids:
                out_ids.append(target)
            return f'href="kb:{html.escape(target)}"'
        if re.match(r"^https?:", url):
            cls = ' class="cite"' if ("#" in url or "t=" in url) else ""
            return f'href="{m.group(1)}" target="_blank" rel="noopener"{cls}'
        return m.group(0)

    out = HREF_RE.sub(href, md.render(body))
    out = FOOTREF_RE.sub(r"\1\2\3", out)
    toc: list[list] = []
    used: set[str] = set()

    shift = 1 if "<h1>" in out else 0  # the page title is the only h1

    def heading(m: re.Match) -> str:
        level = min(int(m.group(1)) + shift, 6)
        hid = base = slugify(m.group(2)) or "section"
        n = 2
        while hid in used:
            hid, n = f"{base}-{n}", n + 1
        used.add(hid)
        toc.append([level, hid, html.unescape(TAG_RE.sub("", m.group(2)))])
        return f'<h{level} id="{hid}">{m.group(2)}</h{level}>'

    out = HEADING_RE.sub(heading, out)
    return out, out_ids, toc


def plain(markdown: str) -> str:
    """Readable plain text of concept Markdown, for search snippets."""
    t = re.sub(r"\[\^[^\]]+\]:?", "", markdown)
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[*_`#>|]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


# --------------------------------------------------------------------------- graph


def _date(fm: dict) -> str:
    xs = fm.get("x-pka-source") or {}
    for v in (xs.get("published"), xs.get("upload_date")):
        if v:
            return str(v)
    gen = fm.get("generated") or {}
    return str(gen.get("at") or "")[:10]


def collect() -> dict:
    """Every concept with metadata, rendered body, links and backlinks."""
    md = _md()
    concepts: dict[str, dict] = {}
    for p in kb.bundle_concepts():
        if p.name in kb.RESERVED:
            continue
        fm, body, _ = kb.read_concept(p)
        fm = fm or {}
        cid = p.relative_to(kb.KB_DIR).with_suffix("").as_posix()
        fnmap = {str(s.get("id")): str(s.get("resource")) for s in fm.get("sources") or []
                 if str(s.get("resource") or "").startswith("/") and resolve_link(
                     str(s.get("resource")), cid) != cid}
        body_html, out_ids, toc = render_markdown(link_footnotes(body, fnmap), cid, md)
        srcs = []
        for s in fm.get("sources") or []:
            res = str(s.get("resource") or "")
            srcs.append({"fn": str(s.get("id") or ""), "title": str(s.get("title") or res),
                         "id": resolve_link(res, cid) if res.startswith("/") else None,
                         "url": res if res.startswith("http") else None})
        xs = fm.get("x-pka-source") or {}
        raw = (fm.get(kb.EXT_RAW) or {}).get("file")
        concepts[cid] = {
            "id": cid, "type": str(fm.get("type") or "Concept"), "dir": cid.split("/")[0],
            "title": str(fm.get("title") or p.stem),
            "description": str(fm.get("description") or ""),
            "tags": [str(t) for t in fm.get("tags") or []],
            "date": _date(fm), "resource": str(fm.get("resource") or ""),
            "meta": {k: str(v) for k, v in xs.items() if k != "kind"} if xs else {},
            "kind": str(xs.get("kind") or ""), "raw": raw,
            "sources": srcs, "out": out_ids, "in": [], "toc": toc, "html": body_html,
            "text": plain(body),
        }
    for c in concepts.values():
        c["out"] = [o for o in c["out"] if o in concepts and o != c["id"]]
        for s in c["sources"]:
            if s["id"] in concepts and s["id"] not in c["out"]:
                c["out"].append(s["id"])
        for o in c["out"]:
            if c["id"] not in concepts[o]["in"]:
                concepts[o]["in"].append(c["id"])
    log_html = ""
    if (kb.KB_DIR / "log.md").exists():
        _, log_body, _ = kb.read_concept(kb.KB_DIR / "log.md")
        log_html, _, _ = render_markdown(log_body, "log", md)
    return {"concepts": concepts, "log": log_html}


# --------------------------------------------------------------------------- raw files


def raw_anchor_map(path: Path) -> dict[str, str]:
    """Heading text -> element id of a raw HTML page (for section deep links)."""
    from bs4 import BeautifulSoup  # noqa: PLC0415
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    return {h.get_text(" ", strip=True): h["id"]
            for h in soup.find_all(re.compile(r"^h[1-6]$")) if h.get("id")}


def render_raw_md(path: Path, out_file: Path, css: str) -> None:
    """A text raw file (YouTube transcript) as a readable standalone page. Timestamp
    paragraphs get ids t-<seconds> so search hits can deep-link into them."""
    fm, body, _ = kb.split_frontmatter(path.read_text(encoding="utf-8"))
    fm = fm or {}
    body_html = _md().render(body)
    body_html = TS_PARA_RE.sub(lambda m: f'<p id="t-{m.group(1)}">' + m.group(0)[3:], body_html)
    body_html = HREF_RE.sub(lambda m: m.group(0) + ' target="_blank" rel="noopener"'
                            if m.group(1).startswith("http") else m.group(0), body_html)
    meta = " · ".join(str(fm[k]) for k in ("channel", "upload_date") if fm.get(k))
    src = fm.get("source_url")
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,"
        f"initial-scale=1'><title>{html.escape(str(fm.get('title') or path.name))}</title>"
        f"<style>{css}</style><main class=raw><p class=rawmeta>Raw source · {html.escape(meta)}"
        + (f" · <a href='{html.escape(src)}' target=_blank rel=noopener>original</a>" if src else "")
        + f"</p>{body_html}</main>", encoding="utf-8")


def raw_targets(out: Path, css: str) -> dict[str, Path]:
    """raw file name -> file to open for it: HTML pages as saved, text files rendered."""
    targets = {}
    for unit in kb.raw_units():
        suf = unit.suffix.lower()
        if suf in (".html", ".htm"):
            targets[unit.name] = unit
        elif suf in kb.TEXT_SUFFIXES:
            dest = out / "raw" / (unit.name + ".html")
            render_raw_md(unit, dest, css)
            targets[unit.name] = dest
    return targets


def chunk_anchor(raw_path: Path, heading: str, text: str, anchors: dict) -> str:
    if raw_path.suffix.lower() in (".html", ".htm"):
        amap = anchors.setdefault(raw_path.name, raw_anchor_map(raw_path))
        return amap.get(heading, "")
    m = re.search(r"[?&]t=(\d+)s", text)
    return f"t-{m.group(1)}" if m else ""


# --------------------------------------------------------------------------- search index


def search_index(concepts: dict, raw_hrefs: dict[str, str]) -> dict:
    """BM25 data for the browser, built from the same documents and FTS5 tokenizer
    (unicode61 + Porter) as `kb.py search`, so in-page ranking matches it. Per doc:
    weighted term frequency (title 5, description 3, body 1) and token count."""
    docs = kb.search_documents(include_raw=True, domains=[kb.DOMAIN])
    con = sqlite3.connect(":memory:")
    con.execute("CREATE VIRTUAL TABLE d USING fts5(title, description, body,"
                " tokenize='porter unicode61')")
    con.executemany("INSERT INTO d(rowid, title, description, body) VALUES (?, ?, ?, ?)",
                    [(i + 1, x["title"], x["description"], x["body"]) for i, x in enumerate(docs)])
    con.execute("CREATE VIRTUAL TABLE v USING fts5vocab(d, 'instance')")
    weight = dict(zip(("title", "description", "body"), kb.BM25_WEIGHTS))
    tf: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    dl = [0] * len(docs)
    for term, row, col, _ in con.execute("SELECT term, doc, col, offset FROM v"):
        tf[term][row - 1] += weight[col]
        dl[row - 1] += 1
    con.close()
    anchors: dict = {}
    meta = []
    for x in docs:
        p = kb.REPO_ROOT / x["path"]
        if x["kind"] == "concept":
            cid = p.relative_to(kb.KB_DIR).with_suffix("").as_posix()
            c = concepts.get(cid, {})
            meta.append({"k": "c", "id": cid, "t": x["title"], "d": x["description"],
                         "y": c.get("type", ""), "x": c.get("text", "")})
        else:
            a = chunk_anchor(p, x["description"], x["body"], anchors)
            meta.append({"k": "r", "id": p.name, "t": x["title"], "d": x["description"],
                         "loc": x["loc"], "h": raw_hrefs.get(p.name, "") + (f"#{a}" if a else ""),
                         "x": re.sub(r"\s+", " ", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1",
                                                         x["body"]))})
    postings = {t: [v for d, w in sorted(rows.items()) for v in (d, round(w, 2))]
                for t, rows in sorted(tf.items())}
    n = len(docs)
    return {"n": n, "avgdl": (sum(dl) / n) if n else 1.0, "dl": dl, "docs": meta,
            "post": postings, "stop": sorted(kb.STOPWORDS)}


# --------------------------------------------------------------------------- output


def relhref(target: Path, from_dir: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def sync(src: Path, dst: Path) -> dict:
    """Make dst equal to src, touching only what differs: write new and changed files,
    delete files (and then empty dirs) that are no longer produced."""
    stats = {"written": 0, "unchanged": 0, "removed": 0}
    want = {p.relative_to(src) for p in src.rglob("*") if p.is_file()}
    for rel_path in sorted(want):
        new, old = src / rel_path, dst / rel_path
        data = new.read_bytes()
        if old.is_file() and old.read_bytes() == data:
            stats["unchanged"] += 1
            continue
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_bytes(data)
        stats["written"] += 1
    if dst.exists():
        for p in sorted(dst.rglob("*"), reverse=True):  # children before their dirs
            if p.is_file() and p.relative_to(dst) not in want:
                p.unlink()
                stats["removed"] += 1
            elif p.is_dir() and not any(p.iterdir()):
                p.rmdir()
    return stats


def has_concepts(domain: str) -> bool:
    return any(p.name not in kb.RESERVED
               for p in kb.bundle_concepts(kb_domains.path(domain, "knowledge")))


def site_info() -> dict:
    """Title of the current domain, headings of its types, and the other domains' sites."""
    def title(d: str) -> str:
        return str(kb.domain_config(d).get("title") or d)
    return {"title": title(kb.DOMAIN),
            "plural": {t: kb.dir_title(d) for t, d in kb.TYPES.items()},
            "others": [(title(d), kb_domains.path(d, "site", "index.html"))
                       for d in kb_domains.names() if d != kb.DOMAIN and has_concepts(d)]}


def build(out: Path) -> dict:
    """Render the current domain's whole site into a scratch dir next to `out`, then sync it into `out`
    so only changed pages are written (ADR-0013). Pages embed the sidebar and
    backlinks, so everything is rendered each time; that takes a few seconds."""
    tmp = out.with_name(f".{out.name}.tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        graph = collect()
        raw_css = (WEB / "raw.css").read_text(encoding="utf-8")
        targets = raw_targets(tmp, raw_css)
        # hrefs are computed against the final location, not the scratch dir
        raw_hrefs = {name: relhref(out / t.relative_to(tmp) if t.is_relative_to(tmp) else t, out)
                     for name, t in targets.items()}
        index = search_index(graph["concepts"], raw_hrefs)
        for c in graph["concepts"].values():
            c["rawHref"] = raw_hrefs.get(c["raw"] or "", "")
        pages.write(tmp, graph, index, WEB, site_info())
        stats = sync(tmp, out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"out": str(out), "concepts": len(graph["concepts"]), "search_docs": index["n"],
            **stats}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--domain", help="only this domain (default: all that have concepts)")
    ap.add_argument("--out", type=Path, help="default: domains/<domain>/site; needs --domain")
    a = ap.parse_args(argv)
    if a.out and not a.domain:
        ap.error("--out needs --domain")
    results = {}
    try:
        for domain in kb_domains.select(a.domain):
            if has_concepts(domain):
                kb.use_domain(domain)
                results[domain] = build(a.out or kb_domains.path(domain, "site"))
    except kb_domains.DomainError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
