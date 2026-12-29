"""Tests for build_site.py. Run (from the repo root):
uv run --no-project --with pytest --with pyyaml --with beautifulsoup4 --with pillow \
  --with markdown-it-py --with mdit-py-plugins pytest .agent/skills/knowledge-to-html/scripts/tests -q
The browser-search parity tests need `node` and are skipped without it.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import build_site  # noqa: E402
import kb  # noqa: E402  (put on sys.path by build_site)

CONCEPTS = {
    "sources/s1.md": """---
type: Source
title: "Caching talk"
description: A talk about prompt caching.
resource: https://example.com/talk
tags: [caching]
sources:
  - id: s1
    resource: https://example.com/talk
    title: Caching talk
x-pka-raw: { file: talk.md, sha256: abc }
x-pka-source: { kind: youtube-video, channel: "Chan", published: "2026-01-02" }
---

# Summary

[Prompt caching](/topics/prompt-caching.md) saves money ([0:10](https://youtu.be/x?t=10s)).[^s1]

[^s1]: Chan, "Caching talk", 2026-01-02
""",
    "topics/prompt-caching.md": """---
type: Topic
title: Prompt caching
description: Reusing computation for a repeated prompt prefix.
tags: [caching]
sources:
  - id: s1
    resource: /sources/s1.md
    title: Caching talk
---

Cached prefixes are cheaper, see [the person](../people/ann.md).[^s1]

## Details

Running agents cache aggressively.[^s1]

[^s1]: Chan, "Caching talk", 2026-01-02
""",
    "people/ann.md": """---
type: Person
title: Ann
description: Engineer who talks about caching.
sources:
  - id: s1
    resource: /sources/s1.md
    title: Caching talk
---

Ann explains [prompt caching](/topics/prompt-caching.md).[^s1]

[^s1]: Chan, "Caching talk", 2026-01-02
""",
}
RAW = """---
title: Caching talk
source_url: https://youtu.be/x
channel: Chan
---

# Caching talk

## Transcript

[00:10](https://youtu.be/x&t=10s) Prompt caching makes repeated prefixes cheap.

[00:40](https://youtu.be/x&t=40s) Agents that run for hours depend on the cache.
"""


def make_domain(root, name, concepts=CONCEPTS):
    d = root / "domains" / name
    (d / "raw").mkdir(parents=True)
    (d / "domain.md").write_text(f"---\ntitle: {name.upper()}\n---\n", encoding="utf-8")
    for rel, text in concepts.items():
        p = d / "knowledge" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    (d / "raw" / "talk.md").write_text(RAW, encoding="utf-8")
    return d


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The directory of domain "ai" in a scratch repo."""
    monkeypatch.setattr(kb, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(kb.kb_domains, "DOMAINS_DIR", tmp_path / "domains")
    for name in ("DOMAIN", "RAW_DIR", "KB_DIR", "STAGING_DIR", "EVALS_DIR", "TYPES"):
        monkeypatch.setattr(kb, name, getattr(kb, name))  # restore after use_domain()
    d = make_domain(tmp_path, "ai")
    kb.use_domain("ai")
    return d


def test_resolve_link():
    assert build_site.resolve_link("/people/x.md", "topics/a") == "people/x"
    assert build_site.resolve_link("../people/x.md#s", "topics/a") == "people/x"
    assert build_site.resolve_link("b.md", "topics/a") == "topics/b"
    assert build_site.resolve_link("https://x.org/a.md", "topics/a") is None
    assert build_site.resolve_link("#fn1", "topics/a") is None


def test_render_markdown_links_headings_footnotes():
    body = "# Summary\n\nSee [A](/people/a.md) and [web](https://x.org/#s).[^f]\n\n[^f]: note\n"
    out, links, toc = build_site.render_markdown(body, "topics/t")
    assert 'href="kb:people/a"' in out
    assert 'target="_blank"' in out and 'class="cite"' in out
    assert '<h2 id="summary">Summary</h2>' in out
    assert links == ["people/a"] and toc == [[2, "summary", "Summary"]]
    assert '<a href="#fn1" id="fnref1">1</a>' in out


def test_collect_backlinks_and_footnote_source_links(repo):
    g = build_site.collect()["concepts"]
    assert set(g) == {"sources/s1", "topics/prompt-caching", "people/ann"}
    topic = g["topics/prompt-caching"]
    assert "people/ann" in topic["out"] and "sources/s1" in topic["out"]
    assert set(topic["in"]) == {"people/ann", "sources/s1"}
    assert 'href="kb:sources/s1"' in topic["html"]  # footnote -> Source concept
    assert topic["toc"] == [[2, "details", "Details"]]
    assert g["sources/s1"]["date"] == "2026-01-02"
    assert g["sources/s1"]["meta"] == {"channel": "Chan", "published": "2026-01-02"}


def test_search_index_matches_fts5_weights(repo):
    g = build_site.collect()["concepts"]
    ix = build_site.search_index(g, {"talk.md": "raw/talk.md.html"})
    assert ix["n"] == len(ix["docs"]) == len(ix["dl"])
    kinds = {d["k"] for d in ix["docs"]}
    assert kinds == {"c", "r"}
    # "Prompt caching" is the topic's title: stem "cach" weighted 5 there
    topic = next(i for i, d in enumerate(ix["docs"]) if d["id"] == "topics/prompt-caching")
    post = ix["post"]["cach"]
    pairs = dict(zip(post[::2], post[1::2]))
    assert pairs[topic] >= 5
    raw = [d for d in ix["docs"] if d["k"] == "r"]
    assert any(d["h"].startswith("raw/talk.md.html#t-") for d in raw)


def test_build_site(repo):
    res = build_site.build(repo / "site")
    assert res["concepts"] == 3
    site = repo / "site"
    for f in ("index.html", "tags.html", "log.html", "topics/index.html", "assets/site.css"):
        assert (site / f).exists(), f
    assert 'id="t-10"' in (site / "raw" / "talk.md.html").read_text()
    page = (site / "topics" / "prompt-caching.html").read_text()
    assert 'href="../people/ann.html"' in page and "Linked from" in page
    assert 'href="../sources/s1.html"' in page  # footnote -> Source concept
    assert "kb:" not in page
    src = (site / "sources" / "s1.html").read_text()
    assert 'href="../raw/talk.md.html">Saved copy' in src
    assert (site / "assets" / "search-index.js").read_text().startswith("window.KB_INDEX=")


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _node(script: str, *args) -> str:
    return subprocess.run(["node", "-e", script, *args], check=True, capture_output=True,
                          text=True).stdout


@needs_node
def test_js_stemmer_matches_fts5(tmp_path):
    import sqlite3
    words = ("running caching cached agents technology analogy assembly possibly "
             "generalization relational conditional hopeful goodness formalize "
             "electricity triplicate adjustment dependent adoption controlling "
             "rolling sky skies dying lying agreed feed plastered motoring sing").split()
    con = sqlite3.connect(":memory:")
    con.execute("CREATE VIRTUAL TABLE d USING fts5(a, tokenize='porter unicode61')")
    con.executemany("INSERT INTO d(rowid, a) VALUES (?, ?)", [(i + 1, w) for i, w in enumerate(words)])
    con.execute("CREATE VIRTUAL TABLE v USING fts5vocab(d, 'instance')")
    want = {words[r - 1]: t for t, r, _, _ in con.execute("SELECT * FROM v")}
    got = json.loads(_node(
        f"require({json.dumps(str(HERE / 'web' / 'bm25.js'))});"
        "console.log(JSON.stringify(Object.fromEntries(process.argv.slice(1).map(w=>[w,KBSearch.stem(w)]))))",
        *words))
    assert got == want


@needs_node
def test_js_ranking_matches_kb_search(repo, tmp_path):
    build_site.build(repo / "site")
    assets = repo / "site" / "assets"
    for q in ("prompt caching", "agents running for hours", "engineer Ann"):
        py = kb.search(q, limit=8, raw_limit=3)
        want = [h["path"] for h in py]
        out = _node(
            "globalThis.window=globalThis;"
            f"require({json.dumps(str(assets / 'search-index.js'))});"
            f"require({json.dumps(str(assets / 'bm25.js'))});"
            "const r=KBSearch.search(process.argv[1],{limit:8,rawLimit:3});"
            "console.log(JSON.stringify([...r.concepts.map(x=>'domains/ai/knowledge/'+x.doc.id+'.md'),"
            "...r.raw.map(x=>'domains/ai/raw/'+x.doc.id)]))", q)
        assert json.loads(out) == want, q


def test_build_is_differential(repo):
    site = repo / "site"
    first = build_site.build(site)
    assert first["written"] > 0 and first["removed"] == 0
    page = site / "topics" / "prompt-caching.html"
    mtime = page.stat().st_mtime_ns
    (site / "stale.html").write_text("old")
    again = build_site.build(site)
    assert again["written"] == 0 and again["removed"] == 1
    assert again["unchanged"] == first["written"]
    assert page.stat().st_mtime_ns == mtime and not (site / "stale.html").exists()
    assert not (repo / ".site.tmp").exists()
    # removing a concept deletes its page and rewrites only pages that showed it
    (repo / "knowledge" / "people" / "ann.md").unlink()
    third = build_site.build(site)
    assert not (site / "people").exists()
    assert third["removed"] >= 2 and third["unchanged"] > 0


def test_sites_per_domain_link_to_each_other(repo, capsys):
    root = repo.parents[1]
    make_domain(root, "games", {"topics/chess.md": "---\ntype: Topic\ntitle: Chess\n---\nMate.\n"})
    make_domain(root, "empty", {})
    assert build_site.main([]) == 0
    assert set(json.loads(capsys.readouterr().out)) == {"ai", "games"}  # empty: no site
    page = (repo / "site/topics/prompt-caching.html").read_text()
    assert '<a href="../../../games/site/index.html">GAMES</a>' in page and "EMPTY" not in page
    assert (repo / "site/topics/../../../games/site/index.html").resolve().exists()
    index = (root / "domains/games/site/assets/search-index.js").read_text()
    assert "chess" in index and "topics/prompt-caching" not in index  # own domain only
