"""Unit tests for web_transcribe.py (offline: fetch is faked). Run:
uv run --no-project --with pytest --with beautifulsoup4 --with readability-lxml --with lxml_html_clean \
    pytest .agent/skills/web-transcribe/scripts/tests -q
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import web_transcribe as wt  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
URL = "https://blog.example.com/posts/hello/?utm_source=tw#intro"
PARA = "<p>" + " ".join(f"word{i}" for i in range(80)) + "</p>"
PAGE = f"""<!doctype html><html lang="en"><head>
<title>Hello World / Example Blog</title>
<meta name="author" content="Jane Doe">
<meta property="og:site_name" content="Example Blog">
<meta property="article:published_time" content="2026-12-01T10:00:00Z">
<meta name="description" content="A post about things.">
<meta property="og:image" content="/og.png">
<link rel="canonical" href="https://blog.example.com/posts/hello/">
<link rel="stylesheet" href="/site.css">
<script>alert(1)</script></head><body>
<nav><a href="/">Home</a> <a href="/about">About</a></nav>
<article><h1>Hello World</h1>
<h2 id="part-one">Part one</h2>{PARA}
<p>See <a href="/other">the other post</a> and <a href="javascript:x()">this</a>.</p>
<figure><img src="/img/a.png" srcset="/img/a-small.png 300w, /img/a.png 1200w" alt="A chart" onclick="x()">
<figcaption>Figure 1</figcaption></figure>
<figure><div role="img" aria-label="Bars rise from 1 to 9"><svg aria-hidden="true" viewBox="0 0 10 10">
<rect width="5" height="5" style="fill:var(--viz-a)"/></svg></div></figure>
<iframe src="https://ads.example.net"></iframe><button>Share</button>
<h2 id="part-two">Part two</h2>{PARA}{PARA}
</article><footer>Copyright</footer></body></html>"""
CSS = """:root{--viz-a:var(--blue);--blue:#00f;--unused:#000}
@media (prefers-color-scheme:dark){:root{--blue:#008}}
html[data-scheme=light] .viz{--blue:#33f}"""


def make_fetch(page=PAGE, calls=None):
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url.endswith(".png"):
            return url, "image/png", PNG + url.encode()
        if url.endswith(".css"):
            return url, "text/css", CSS.encode()
        return "https://blog.example.com/posts/hello/", "text/html; charset=utf-8", page.encode()
    return fetch


NOW = datetime(2026, 12, 10, tzinfo=UTC)


def test_normalize_url():
    assert wt.normalize_url("HTTPS://Blog.Example.com:443/a/b/?utm_medium=x&z=1&a=2&fbclid=q#frag") \
        == "https://blog.example.com/a/b?a=2&z=1"
    assert wt.normalize_url("http://x.test:8080/") == "http://x.test:8080"
    with pytest.raises(ValueError):
        wt.normalize_url("ftp://x.test/file")
    assert wt.url_key("https://x.test/a/") == wt.url_key("https://X.test/a#b")


def test_build_stem():
    meta = {"published": "2026-12-01", "site_name": "Example Blog", "title": "Hello, World!"}
    assert wt.build_stem(meta, "abc") == "2026-12-01-example-blog-hello-world--abc"
    assert wt.build_stem({}, "abc") == "unknown-date-unknown-site-unknown-title--abc"


def test_css_custom_properties_prefers_light():
    props = wt.css_custom_properties(CSS)
    assert props["--blue"] == "#33f" and props["--viz-a"] == "var(--blue)"


def test_transcribe_end_to_end(tmp_path):
    out, cached = wt.transcribe(URL, tmp_path, fetch_fn=make_fetch(), now=NOW)
    assert not cached
    key = wt.url_key("https://blog.example.com/posts/hello")
    assert out.name == f"2026-12-01-example-blog-hello-world--{key}.html"
    html = out.read_text()
    # article only, no active or external content
    for gone in ("<script", "alert(1)", "<nav", "Copyright", "<iframe", "<button", "onclick",
                 "javascript:", "srcset"):
        assert gone not in html
    # links absolute, svg intact with its label, used css vars inlined (light theme)
    assert 'href="https://blog.example.com/other"' in html
    assert 'width="5"' in html and 'aria-label="Bars rise from 1 to 9"' in html
    assert ":root{--blue:#33f;--viz-a:var(--blue)}" in html and "--unused" not in html
    # images downloaded into the assets dir, content-hash names, referenced relatively
    assets = out.with_suffix(".assets")
    names = sorted(p.name for p in assets.iterdir())
    assert len(names) == 2 and all(n.endswith(".png") and len(n) == 20 for n in names)
    for n in names:
        assert f'src="{assets.name}/{n}"' in html
    meta = json.loads(out.with_name(out.name + ".json").read_text())
    assert meta["source_kind"] == "web-page"
    assert meta["source_url"] == "https://blog.example.com/posts/hello"
    assert (meta["author"], meta["site_name"], meta["published"]) == ("Jane Doe", "Example Blog", "2026-12-01")
    assert meta["requested_url"] == URL and meta["url_key"] == key
    assert {a["url"] for a in meta["assets"]} == {"https://blog.example.com/og.png",
                                                  "https://blog.example.com/img/a.png"}
    assert meta["retrieved_at"] == "2026-12-10T00:00:00Z" and meta["assets_failed"] == []


def test_cache_and_force(tmp_path):
    first, _ = wt.transcribe(URL, tmp_path, fetch_fn=make_fetch(), now=NOW)
    digest = first.read_bytes()
    calls = []
    again, cached = wt.transcribe("https://blog.example.com/posts/hello", tmp_path,
                                  fetch_fn=make_fetch(calls=calls))
    assert cached and again == first and calls == []  # no network on a cache hit
    forced, cached = wt.transcribe(URL, tmp_path, force=True, fetch_fn=make_fetch(), now=NOW)
    assert not cached and forced == first
    assert forced.read_bytes() == digest  # deterministic: unchanged page -> unchanged hash
    assert len(list(tmp_path.glob("*.html"))) == 1


def test_cache_hit_via_canonical_url(tmp_path):
    wt.transcribe(URL, tmp_path, fetch_fn=make_fetch(), now=NOW)
    _, cached = wt.transcribe("https://blog.example.com/?p=123", tmp_path, fetch_fn=make_fetch())
    assert cached  # different input URL, same canonical -> duplicate
    assert len(list(tmp_path.glob("*.html"))) == 1


def test_failed_image_is_recorded(tmp_path):
    def fetch(url):
        if url.endswith("a.png"):
            raise OSError("boom")
        return make_fetch()(url)
    out, _ = wt.transcribe(URL, tmp_path, fetch_fn=fetch, now=NOW)
    meta = json.loads(out.with_name(out.name + ".json").read_text())
    assert meta["assets_failed"][0]["url"] == "https://blog.example.com/img/a.png"
    assert 'src="https://blog.example.com/img/a.png"' in out.read_text()


def test_too_little_text_fails(tmp_path):
    page = "<html><body><div id='root'></div><p>Loading…</p></body></html>"
    with pytest.raises(ValueError, match="JS-rendered"):
        wt.transcribe("https://spa.example.com/x", tmp_path, fetch_fn=make_fetch(page))
    assert list(tmp_path.iterdir()) == []


def test_images_in_media_wrappers_survive_readability(tmp_path):
    """Readability drops wrappers with classes like "media-column"; images must stay in place."""
    fig = ('<div class="post-media-column"><figure class="imageWithCaption">'
           '<img src="/img/{n}.png" width="2401" height="1000" alt=""><figcaption>Diagram {n}'
           '</figcaption></figure></div>')
    body = "".join(f'<h2 id="s{n}">Section {n}</h2>{PARA}' + fig.format(n=n) for n in range(3))
    page = f'<html><head><title>T</title></head><body><article><div class="body">{body}</div></article></body></html>'
    out, _ = wt.transcribe("https://blog.example.com/m", tmp_path, fetch_fn=make_fetch(page), now=NOW)
    html = out.read_text()
    assert html.count("<img") == 3 and "Diagram 2" in html
    assert html.index("Section 1") < html.index("Diagram 1") < html.index("Section 2")


def test_main_handles_several_urls(tmp_path, monkeypatch, capsys):
    def fake(url, out_dir, force=False):
        if "bad" in url:
            raise ValueError("too little text")
        return out_dir / f"{url[-1]}.html", url.endswith("2")
    monkeypatch.setattr(wt, "transcribe", fake)
    code = wt.main(["https://x.test/1", "https://x.test/bad", "https://x.test/2",
                    "--out", str(tmp_path)])
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines()]
    assert code == 1
    assert [(l["ok"], l["url"]) for l in lines] == [
        (True, "https://x.test/1"), (False, "https://x.test/bad"), (True, "https://x.test/2")]
    assert lines[1]["error"] == "ValueError: too little text"
    assert lines[2]["cached"] is True
    assert wt.main(["https://x.test/1", "--out", str(tmp_path)]) == 0
