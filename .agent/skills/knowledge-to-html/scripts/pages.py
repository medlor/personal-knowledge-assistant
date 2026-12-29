"""The HTML pages of the site: a classic multi-page documentation layout.

One static HTML file per concept, a type sidebar on every page, and a right rail with
the outline, the sources and the backlinks. Readable without JavaScript; JS only adds
the search box (index loaded on first use) and keyboard shortcuts.
"""

from __future__ import annotations

import functools
import html
import json
import os
import re
import shutil
from pathlib import Path

TYPE_ORDER = ["Source", "Topic", "Practice", "Tool", "Person", "Organization"]
KB_HREF_RE = re.compile(r'href="kb:([^"#]*)(#[^"]*)?"')
esc = html.escape


def js_assign(path: Path, var: str, obj) -> None:
    """A data file loadable by <script src> from file:// (fetch() is blocked there)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    path.write_text(f"window.{var}={data};\n", encoding="utf-8")


def map_links(body: str, fn) -> str:
    """Replace kb:<id> placeholders with fn(id) (+ fragment)."""
    return KB_HREF_RE.sub(lambda m: f'href="{fn(m.group(1))}{m.group(2) or ""}"', body)


def rel(target: Path, from_dir: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def by_type(concepts: dict) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {t: [] for t in TYPE_ORDER}
    for c in concepts.values():
        groups.setdefault(c["type"], []).append(c)
    for t, items in groups.items():
        if t == "Source":
            items.sort(key=lambda c: (c["date"], c["title"]), reverse=True)
        else:
            items.sort(key=lambda c: c["title"].lower())
    return {t: v for t, v in groups.items() if v}


def degree(c: dict) -> int:
    return len(c["in"]) + len(c["out"])


def _page(out: Path, path: Path, title: str, body: str, sidebar: str, rail: str = "", *,
          site: dict) -> None:
    d = path.parent
    a = rel(out / "assets", d)
    others = "".join(f'<a href="{rel(p, d)}">{esc(t)}</a>' for t, p in site["others"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html>
<html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{esc(title)} · {esc(site["title"])} · Knowledge</title>
<link rel=stylesheet href="{a}/site.css">
<script defer src="{a}/bm25.js"></script><script defer src="{a}/site.js"></script>
</head><body data-root="{rel(out, d)}">
<header class=top>
  <a class=brand href="{rel(out / 'index.html', d)}"><span class=logo></span> {esc(site["title"])}</a>
  <div class=search><input id=q type=search placeholder="Search concepts and sources  ( / )"
    autocomplete=off aria-label=Search><div id=results hidden></div></div>
  <nav class=domains aria-label="Other domains">{others}</nav>
  <label class=menu for=nav-toggle aria-label=Menu></label>
</header>
<input type=checkbox id=nav-toggle hidden>
<div class=layout>
<nav class=side>{sidebar}</nav>
<main class=main>{body}</main>
<aside class=rail>{rail}</aside>
</div></body></html>""", encoding="utf-8")


def _sidebar(groups: dict, out: Path, d: Path, current: str | None, *, plural: dict) -> str:
    parts = [f'<a class="home" href="{rel(out / "index.html", d)}">Overview</a>']
    for t, items in groups.items():
        dirname = items[0]["dir"]
        is_open = " open" if current and current.split("/")[0] == dirname else ""
        links = "".join(
            f'<a href="{rel(out / (c["id"] + ".html"), d)}"'
            f'{" aria-current=page" if c["id"] == current else ""}>{esc(c["title"])}</a>'
            for c in items)
        parts.append(f'<details{is_open}><summary><span class="dot t-{t}"></span>'
                     f'{plural.get(t, t)}<span class=n>{len(items)}</span></summary>'
                     f'<div class=list>{links}</div></details>')
    parts.append(f'<a class="home" href="{rel(out / "tags.html", d)}">All tags</a>'
                 f'<a class="home" href="{rel(out / "log.html", d)}">Change log</a>')
    return "".join(parts)


def _chip(c: dict, out: Path, d: Path) -> str:
    return (f'<a class="ref" href="{rel(out / (c["id"] + ".html"), d)}" title="{esc(c["description"])}">'
            f'<span class="dot t-{c["type"]}"></span>{esc(c["title"])}</a>')


def write(out: Path, graph: dict, index: dict, web: Path, site: dict) -> None:
    """`site`: title, plural {type: heading} and others [(title, index.html path)]."""
    plural = site["plural"]
    page = functools.partial(_page, site=site)
    sidebar = functools.partial(_sidebar, plural=plural)
    concepts = graph["concepts"]
    groups = by_type(concepts)
    assets = out / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for f in ("site.css", "site.js", "bm25.js"):
        shutil.copy(web / f, assets / f)
    js_assign(assets / "search-index.js", "KB_INDEX", index)
    js_assign(assets / "titles.js", "KB_TITLES",
              {cid: [c["title"], c["type"]] for cid, c in concepts.items()})

    # concept pages
    for c in concepts.values():
        path = out / (c["id"] + ".html")
        d = path.parent
        link = lambda cid: rel(out / (cid + ".html"), d)  # noqa: E731
        body_html = map_links(c["html"], link)
        meta = []
        if c["date"]:
            meta.append(f'<span>{esc(c["date"])}</span>')
        for k in ("site", "channel", "author"):
            if c["meta"].get(k):
                meta.append(f'<span>{esc(c["meta"][k])}</span>')
        if c["resource"].startswith("http"):
            meta.append(f'<a href="{esc(c["resource"])}" target=_blank rel=noopener>Original ↗</a>')
        if c.get("rawHref"):
            meta.append(f'<a href="{esc(rel(out / c["rawHref"], d))}">Saved copy</a>')
        tags = "".join(f'<a class=tag href="{rel(out / "tags.html", d)}#tag-{esc(t)}">#{esc(t)}</a>'
                       for t in c["tags"])
        body = (f'<div class=crumbs><a href="{rel(out / "index.html", d)}">Overview</a> / '
                f'<a href="{rel(out / c["dir"] / "index.html", d)}">{plural.get(c["type"], c["type"])}</a></div>'
                f'<h1><span class="badge t-{c["type"]}">{esc(c["type"])}</span>{esc(c["title"])}</h1>'
                f'<p class=lead>{esc(c["description"])}</p>'
                f'<div class=meta>{" · ".join(meta)}</div><div class=tags>{tags}</div>'
                f'<article class=prose>{body_html}</article>')
        rail = []
        if len(c["toc"]) > 1:
            rail.append("<h4>On this page</h4><ul class=toc>" + "".join(
                f'<li class="l{lvl}"><a href="#{hid}">{esc(txt)}</a></li>' for lvl, hid, txt in c["toc"])
                + "</ul>")
        src_ids = [s["id"] for s in c["sources"] if s["id"] in concepts and s["id"] != c["id"]]
        if src_ids:
            rail.append(f"<h4>Sources <span class=n>{len(src_ids)}</span></h4>"
                        + "".join(_chip(concepts[s], out, d) for s in src_ids))
        backs = [concepts[i] for i in c["in"] if i not in src_ids]
        if backs:
            backs.sort(key=lambda x: (x["type"], x["title"].lower()))
            rail.append(f"<h4>Linked from <span class=n>{len(backs)}</span></h4>"
                        + "".join(_chip(x, out, d) for x in backs))
        outs = [concepts[i] for i in c["out"] if i not in src_ids and i not in c["in"]]
        if outs:
            rail.append(f"<h4>Links to <span class=n>{len(outs)}</span></h4>"
                        + "".join(_chip(x, out, d) for x in outs))
        page(out, path, c["title"], body, sidebar(groups, out, d, c["id"]), "".join(rail))

    # type pages
    for t, items in groups.items():
        path = out / items[0]["dir"] / "index.html"
        d = path.parent
        rows = "".join(
            f'<a class=row href="{rel(out / (c["id"] + ".html"), d)}"><span class=rt>{esc(c["title"])}</span>'
            f'<span class=rd>{esc(c["description"])}</span>'
            f'<span class=rm>{esc(c["date"]) if t == "Source" else str(degree(c)) + " links"}</span></a>'
            for c in items)
        body = (f'<div class=crumbs><a href="{rel(out / "index.html", d)}">Overview</a></div>'
                f'<h1><span class="badge t-{t}">{len(items)}</span>{plural.get(t, t)}</h1>'
                f'<div class=rows>{rows}</div>')
        page(out, path, plural.get(t, t), body, sidebar(groups, out, d, items[0]["dir"] + "/"))

    # home
    d = out
    cards = "".join(
        f'<a class="card t-{t}" href="{rel(out / items[0]["dir"] / "index.html", d)}">'
        f'<span class=cn>{len(items)}</span><span class=ct>{plural.get(t, t)}</span>'
        f'<span class=cs>{esc(", ".join(c["title"] for c in sorted(items, key=degree, reverse=True)[:3]))}</span></a>'
        for t, items in groups.items())
    latest = "".join(
        f'<a class=row href="{c["id"]}.html"><span class=rt>{esc(c["title"])}</span>'
        f'<span class=rd>{esc(c["description"])}</span><span class=rm>{esc(c["date"])}</span></a>'
        for c in groups.get("Source", [])[:8])
    hubs = "".join(_chip(c, out, d) for c in sorted(
        (c for c in concepts.values() if c["type"] != "Source"), key=degree, reverse=True)[:16])
    body = (f'<h1 class=hero>{esc(site["title"])}</h1><p class=lead>{len(concepts)} concepts from '
            f'{len(groups.get("Source", []))} sources. Press <kbd>/</kbd> to search.</p>'
            f'<div class=cards>{cards}</div><h2>Most connected</h2><div class=hubs>{hubs}</div>'
            f'<h2>Latest sources</h2><div class=rows>{latest}</div>')
    page(out, out / "index.html", "Overview", body, sidebar(groups, out, d, None))

    # tags
    tagmap: dict[str, list[dict]] = {}
    for c in concepts.values():
        for t in c["tags"]:
            tagmap.setdefault(t, []).append(c)
    cloud = "".join(f'<a class=tag href="#tag-{esc(t)}">#{esc(t)} <span class=n>{len(v)}</span></a>'
                    for t, v in sorted(tagmap.items(), key=lambda kv: -len(kv[1])))
    sections = "".join(
        f'<section id="tag-{esc(t)}" class=tagsec><h3>#{esc(t)}</h3>'
        + "".join(_chip(c, out, d) for c in sorted(v, key=lambda c: c["title"].lower())) + "</section>"
        for t, v in sorted(tagmap.items()))
    page(out, out / "tags.html", "Tags", f'<h1>Tags</h1><div class=tags>{cloud}</div>{sections}',
          sidebar(groups, out, d, None))
    log = map_links(graph["log"], lambda cid: cid + ".html")
    page(out, out / "log.html", "Change log", f'<h1>Change log</h1><article class=prose>{log}</article>',
          sidebar(groups, out, d, None))
