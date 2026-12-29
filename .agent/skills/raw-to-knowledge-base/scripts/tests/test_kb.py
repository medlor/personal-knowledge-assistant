"""Unit tests for kb.py. Run:
uv run --no-project --with pytest --with pyyaml --with beautifulsoup4 --with pillow pytest .agent/skills/raw-to-knowledge-base/scripts/tests -q
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kb  # noqa: E402


def make_domain(root, name, front=None):
    d = root / "domains" / name
    (d / "raw").mkdir(parents=True)
    (d / "domain.md").write_text(f"---\n{front or f'title: {name}'}\n---\n", encoding="utf-8")
    return d


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """The directory of domain "ai" in a scratch repo."""
    monkeypatch.setattr(kb, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(kb.kb_domains, "DOMAINS_DIR", tmp_path / "domains")
    for name in ("DOMAIN", "RAW_DIR", "KB_DIR", "STAGING_DIR", "EVALS_DIR", "TYPES"):
        monkeypatch.setattr(kb, name, getattr(kb, name))  # restore after use_domain()
    d = make_domain(tmp_path, "ai")
    (d / "knowledge" / "sources").mkdir(parents=True)
    kb.use_domain("ai")
    return d


def write_source(repo, raw_name, digest, slug="src-a"):
    (repo / "knowledge/sources" / f"{slug}.md").write_text(
        "---\ntype: Source\ntitle: A\ndescription: d\nresource: https://x.test\n"
        f"generated: {{by: test/1}}\nx-pka-raw: {{file: {raw_name}, sha256: {digest}}}\n---\n"
        "Body.\n",
        encoding="utf-8",
    )


def test_status_new_changed_ingested(repo):
    (repo / "raw/a.md").write_text("A")
    (repo / "raw/b.md").write_text("B")
    (repo / "raw/c.pdf").write_bytes(b"%PDF")
    (repo / "raw/c.pdf.json").write_text("{}")  # sidecar, not a unit
    write_source(repo, "a.md", kb.sha256(repo / "raw/a.md"), "a")
    write_source(repo, "b.md", "stale", "b")
    write_source(repo, "gone.md", "x", "gone")
    st = kb.compute_status()
    assert [e["file"] for e in st["new"]] == ["domains/ai/raw/c.pdf"]
    assert st["new"][0]["metadata"] == "domains/ai/raw/c.pdf.json"
    assert [e["file"] for e in st["changed"]] == ["domains/ai/raw/b.md"]
    assert [e["file"] for e in st["ingested"]] == ["domains/ai/raw/a.md"]
    assert [e["file"] for e in st["missing_raw"]] == ["domains/ai/raw/gone.md"]
    assert len(st["pending"]) == 2
    assert st["new"][0]["source_concept"] == "domains/ai/knowledge/sources/c-pdf.md"
    assert kb.source_slug("2026-01-01-x--AbC_123.md") == "2026-01-01-x-abc-123"


def test_apply_staging_moves_new_reports_conflicts(repo):
    stage = repo / "knowledge/.staging/a/people"
    stage.mkdir(parents=True)
    (stage / "new-person.md").write_text("---\ntype: Person\n---\n")
    (stage / "old-person.md").write_text("---\ntype: Person\n---\nnew facts\n")
    (repo / "knowledge/people").mkdir()
    (repo / "knowledge/people/old-person.md").write_text("---\ntype: Person\n---\n")
    out = kb.apply_staging()
    assert out["moved"] == ["domains/ai/knowledge/people/new-person.md"]
    assert out["conflicts"][0]["target"] == "domains/ai/knowledge/people/old-person.md"
    assert (repo / "knowledge/.staging/a/people/old-person.md").exists()


EXISTING_TOOL = """---
type: Tool
title: Thing
description: Existing description.
tags: [tools, alpha]
generated: { by: test/1, at: "2026-01-01T00:00:00Z" }
sources:
  - id: src-a
    resource: /sources/a.md
    title: "A: first"
x-custom: keep me
---

Old fact.[^src-a]

[^src-a]: Author A, "A: first", 2026-01-01
"""

STAGED_TOOL = """---
type: Tool
title: Thing
description: "New view: with a colon"
tags: [tools, beta]
generated: { by: test/2, at: "2026-02-02T00:00:00Z" }
sources:
  - id: src-b
    resource: /sources/b.md
    title: "B: second"
---

## Section (Author B)

- New fact.[^src-b]

[^src-b]: Author B, "B: second", 2026-02-02
"""


def test_apply_staging_merges_contribution_from_new_source(repo):
    (repo / "knowledge/tools").mkdir()
    target = repo / "knowledge/tools/thing.md"
    target.write_text(EXISTING_TOOL)
    stage = repo / "knowledge/.staging/b/tools"
    stage.mkdir(parents=True)
    (stage / "thing.md").write_text(STAGED_TOOL)

    out = kb.apply_staging()
    assert out["conflicts"] == []
    assert out["merged"] == [{"target": "domains/ai/knowledge/tools/thing.md", "sources_added": ["src-b"],
                              "staged_description": "New view: with a colon"}]
    assert not (repo / "knowledge/.staging").exists()

    fm, body, err = kb.read_concept(target)
    assert err is None
    assert fm["description"] == "Existing description."  # kept, orchestrator decides
    assert fm["tags"] == ["tools", "alpha", "beta"]
    assert fm["generated"] == {"by": "test/2", "at": "2026-02-02T00:00:00Z"}
    assert [s["id"] for s in fm["sources"]] == ["src-a", "src-b"]
    assert fm["sources"][1]["title"] == "B: second"
    assert fm["x-custom"] == "keep me"
    assert "generated: { by:" in target.read_text()  # existing style kept
    # new section sits before the footnote block; definitions stay at the end
    assert body.index("Old fact.") < body.index("## Section (Author B)") < body.index("[^src-a]:")
    assert body.rstrip().endswith('[^src-b]: Author B, "B: second", 2026-02-02')


def test_apply_staging_leaves_reingested_source_as_conflict(repo):
    (repo / "knowledge/tools").mkdir()
    (repo / "knowledge/tools/thing.md").write_text(EXISTING_TOOL)
    stage = repo / "knowledge/.staging/a/tools"
    stage.mkdir(parents=True)
    (stage / "thing.md").write_text(STAGED_TOOL.replace("src-b", "src-a"))
    out = kb.apply_staging()
    assert out["merged"] == []
    assert out["conflicts"][0]["target"] == "domains/ai/knowledge/tools/thing.md"
    assert (repo / "knowledge/tools/thing.md").read_text() == EXISTING_TOOL


def test_merge_frontmatter_falls_back_on_block_layout():
    raw = "type: Tool\ntitle: T\ntags:\n  - x\nsources:\n  - id: a\n    resource: /s/a.md"
    fm = kb.yaml.safe_load(raw)
    text = kb._merge_frontmatter(raw, fm, [{"id": "b", "resource": "/s/b.md"}], ["x", "y"],
                                 {"by": "t/1"})
    data = kb.yaml.safe_load(text)
    assert data["tags"] == ["x", "y"] and [s["id"] for s in data["sources"]] == ["a", "b"]
    assert data["generated"] == {"by": "t/1"}


def test_index_and_validate(repo):
    (repo / "raw/a.md").write_text("A")
    write_source(repo, "a.md", kb.sha256(repo / "raw/a.md"), "a")
    (repo / "knowledge/people").mkdir()
    (repo / "knowledge/people/jane-doe.md").write_text(
        "---\ntype: Person\ntitle: Jane Doe\ndescription: An engineer.\n"
        "generated: {by: test/1}\nsources:\n  - {id: a, resource: /sources/a.md}\n---\n"
        "Jane said X.[^a] See [A](../sources/a.md).\n\n[^a]: A\n",
        encoding="utf-8",
    )
    kb.build_indexes()
    root = (repo / "knowledge/index.md").read_text()
    assert 'okf_version: \'0.3\'' in root or 'okf_version: "0.3"' in root
    assert "[People](people/)" in root
    assert "[Jane Doe](jane-doe.md) - An engineer." in (repo / "knowledge/people/index.md").read_text()
    res = kb.validate()
    assert res["ok"], res
    assert res["warnings"] == []


def test_index_creates_missing_knowledge_dir(repo):
    import shutil
    shutil.rmtree(repo / "knowledge")  # fresh clone: knowledge/ is gitignored
    kb.build_indexes()
    assert (repo / "knowledge/index.md").read_text().count("_Empty._") == 1


def test_validate_catches_violations(repo):
    (repo / "knowledge/topics").mkdir()
    (repo / "knowledge/topics/Bad_Name.md").write_text("---\ntype: Topic\n---\n[[wiki]]\n")
    (repo / "knowledge/topics/wrong-type.md").write_text(
        "---\ntype: Gadget\nsources: [{resource: x}]\n---\n")
    res = kb.validate()
    joined = "\n".join(res["errors"])
    assert not res["ok"]
    assert "kebab-case" in joined
    assert "wikilinks" in joined
    assert "must cite at least one source" in joined
    assert "'Gadget' not in allowed set" in joined


# --------------------------------------------------------------------------- text / web pages

PAGE = """<!doctype html><html><head><style>body{}</style></head><body><article>
<header><h1>Post</h1><p class="pka-meta">Jane · <a href="https://x.test/p">https://x.test/p</a></p></header>
<h2 id="setup">Setup</h2><p>Use <strong>uv</strong>, see <a href="https://docs.test">docs</a>.</p>
<ul><li>one<ul><li>nested</li></ul></li><li>two</li></ul>
<figure><svg role="img" aria-label="Line rises from 1 to 9"><rect width="1"/></svg>
<figcaption>Fig 1</figcaption></figure>
<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>
<img src="https://cdn.test/x.png" alt="diagram"><pre>code  here</pre>
<h3>No id</h3><p>End.</p></article></body></html>"""


def test_text_converts_html_with_section_citations(repo):
    page = repo / "raw/p.html"
    page.write_text(PAGE, encoding="utf-8")
    (repo / "raw/p.html.json").write_text('{"source_url": "https://x.test/p"}', encoding="utf-8")
    text = kb.raw_text(page)
    assert text.startswith("# Post\n\nJane · [https://x.test/p](https://x.test/p)\n\n")
    assert "## Setup\ncite: [§ Setup](https://x.test/p#setup)" in text
    assert "Use **uv**, see [docs](https://docs.test)." in text
    assert "- one\n  - nested\n- two" in text
    assert "[Figure: Line rises from 1 to 9]" in text and "Fig 1" in text
    assert "| A | B |\n| 1 | 2 |" in text
    assert '[Image not downloaded: https://cdn.test/x.png | alt: "diagram"]' in text
    assert "```\ncode  here\n```" in text
    assert "### No id\n\nEnd." in text  # no id -> no cite line
    assert "body{}" not in text and "<" not in text


def test_text_passes_markdown_through(repo):
    md = repo / "raw/a.md"
    md.write_text("---\ntitle: A\n---\nBody [x](y)\n", encoding="utf-8")
    assert kb.raw_text(md) == "---\ntitle: A\n---\nBody [x](y)\n"


def test_status_ignores_assets_dir_and_sidecar(repo):
    (repo / "raw/p.html").write_text(PAGE, encoding="utf-8")
    (repo / "raw/p.html.json").write_text("{}", encoding="utf-8")
    (repo / "raw/p.assets").mkdir()
    (repo / "raw/p.assets/abc.png").write_bytes(b"png")
    st = kb.compute_status()
    assert [e["file"] for e in st["new"]] == ["domains/ai/raw/p.html"]
    assert st["new"][0]["metadata"] == "domains/ai/raw/p.html.json"
    assert st["new"][0]["source_concept"] == "domains/ai/knowledge/sources/p-html.md"


def _png(path, w, h):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (w, h)).save(path)


def test_text_selects_images_to_view(repo, monkeypatch):
    monkeypatch.setattr(kb, "MAX_IMAGES", 2)
    a = repo / "raw/p.assets"
    _png(a / "og.png", 1200, 630)      # preview -> dropped
    _png(a / "logo.png", 60, 40)       # decorative -> dropped
    _png(a / "small.png", 300, 200)    # 3rd largest -> over the limit
    _png(a / "big.png", 1000, 800)
    _png(a / "mid.png", 600, 400)
    (repo / "raw/p.html").write_text(
        '<article><header><img src="p.assets/og.png"></header>'
        '<h2 id="s">S</h2><p><img src="p.assets/logo.png"> text</p>'
        '<figure><img src="p.assets/small.png" alt="Small"></figure>'
        '<figure><img src="p.assets/big.png" alt="Arch diagram"></figure>'
        '<p><img src="p.assets/mid.png"></p></article>', encoding="utf-8")
    (repo / "raw/p.html.json").write_text(
        '{"source_url": "https://x.test/p", "image": "https://x.test/og.png",'
        ' "assets": [{"file": "p.assets/og.png", "url": "https://x.test/og.png"}]}', encoding="utf-8")
    text = kb.raw_text(repo / "raw/p.html")
    assert "og.png" not in text and "logo.png" not in text
    assert '[Image: domains/ai/raw/p.assets/big.png | alt: "Arch diagram"]' in text
    assert "[Image: domains/ai/raw/p.assets/mid.png]" in text
    assert '[Image not viewed (limit 2 per source) | alt: "Small"]' in text
    assert text.index("Small") < text.index("big.png")  # document order kept


# --------------------------------------------------------------------------- search


def write_concept(repo, rel, title, desc, body, sources="[{id: s, resource: /sources/a.md}]"):
    p = repo / "knowledge" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"---\ntype: Practice\ntitle: {title}\ndescription: {desc}\n"
                 f"sources: {sources}\n---\n{body}\n", encoding="utf-8")
    return p


@pytest.fixture
def corpus(repo):
    write_concept(repo, "practices/review-by-risk.md", "Review by risk",
                  "Route human review by risk.", "Classify each change as high or low risk.")
    write_concept(repo, "practices/tiny-mention.md", "Unrelated practice",
                  "Something else.", "Mentions review once among many other words " * 5)
    write_concept(repo, "practices/tests.md", "Deterministic checks",
                  "Turn corrections into tests.", "Every correction becomes a failing test.")
    lines = ["---", "title: Talk", "---", "# Transcript"]
    lines += [f"[00:{i:02d}] filler line {i}" for i in range(50)]
    lines += ["[01:00] seventy percent of tokens go to verification"]
    (repo / "raw/talk.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (repo / "raw/blob.pdf").write_bytes(b"%PDF verification")  # binary: not searched
    return repo


def test_query_terms_drop_stopwords_and_dupes():
    assert kb.query_terms("What does the Review say about REVIEW risks?") == ["review", "risks"]
    assert kb.query_terms("the a of") == []


def test_search_ranks_title_and_description_matches_first(corpus):
    hits = kb.search("which changes need human review?", include_raw=False)
    assert hits[0]["path"] == "domains/ai/knowledge/practices/review-by-risk.md"
    assert set(hits[0]["matched"]) == {"changes", "human", "review"}  # stemmed: change(s)
    assert "domains/ai/knowledge/practices/tiny-mention.md" in [h["path"] for h in hits]
    assert all(h["kind"] == "concept" for h in hits)


def test_search_stems_terms(corpus):
    hits = kb.search("failed tests", include_raw=False)
    assert hits[0]["path"] == "domains/ai/knowledge/practices/tests.md"


def test_search_raw_chunks_report_file_lines(corpus):
    hits = kb.search("verification tokens percent")
    raw = [h for h in hits if h["kind"] == "raw"]
    assert [h["path"] for h in raw] == ["domains/ai/raw/talk.md"]  # one hit per path, pdf skipped
    a, b = (int(x) for x in raw[0]["loc"][1:].split("-"))
    text = (corpus / "raw/talk.md").read_text().split("\n")
    assert any("seventy percent" in line for line in text[a - 1:b])
    assert raw[0]["section"] == "Transcript"


def test_search_ranks_concepts_before_raw_with_separate_quotas(corpus):
    hits = kb.search("review risk verification tokens", limit=1, raw_limit=1)
    assert [h["kind"] for h in hits] == ["concept", "raw"]
    assert [h["kind"] for h in kb.search("verification", raw_limit=0)] == []


def test_search_without_terms_returns_nothing(corpus):
    assert kb.search("what is it?") == []
    assert "No knowledge-base hits" in kb.format_hits("x", [])


def test_hook_only_answers_questions_with_relevant_hits(corpus):
    out = kb.hook_context({"prompt": "How should humans review risky changes?"})
    assert out["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "practices/review-by-risk.md" in out["hookSpecificOutput"]["additionalContext"]
    assert out["systemMessage"].startswith("kb search:")
    assert kb.hook_context({"prompt": "fix the failing test in review"}) is None  # no question
    assert kb.hook_context({"prompt": "/web-transcribe how to review?"}) is None
    assert kb.hook_context({"prompt": "what is the capital of France?"}) is None
    assert kb.hook_context({}) is None


def test_hook_cli_never_fails(corpus, monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO("not json"))
    assert kb.main(["search", "--hook"]) == 0
    assert capsys.readouterr().out == ""


def test_eval_search_recall_and_misses(corpus):
    d = corpus / "evals/probes"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps({"source": "knowledge/practices/tests.md", "probes": [
        {"q": "Who decides which changes need human review?",
         "paths": ["knowledge/practices/review-by-risk.md"]},
        {"q": "Which corrections become failing tests?", "paths": []},  # -> Source
        {"q": "Which colour is the logo?", "paths": ["knowledge/practices/tests.md"]},
    ]}))
    out = kb.eval_search(k=3)
    assert out["probes"] == 3
    assert out["recall_at_k"] == round(2 / 3, 3)
    assert [m["q"] for m in out["misses"]] == ["Which colour is the logo?"]


# --------------------------------------------------------------------------- domains


GAMES = """title: Games
description: Video games.
types:
  Game: {dir: games, description: A game.}"""


def test_domain_types_and_separate_bundles(repo):
    root = repo.parents[1]
    games = make_domain(root, "games", GAMES)
    write_concept(games, "games/chess.md", "Chess", "A board game.", "Mate.")
    concept = games / "knowledge/games/chess.md"
    concept.write_text(concept.read_text().replace("type: Practice", "type: Game"))
    kb.use_domain("games")
    kb.build_indexes()
    index = (games / "knowledge/index.md").read_text()
    assert "[Games](games/) - 1 `Game`" in index and "Personal knowledge graph: Games" in index
    assert kb.validate()["ok"]
    kb.use_domain("ai")  # the extra type is only valid in its own domain
    assert "Game" not in kb.TYPES and kb.KB_DIR == repo / "knowledge"


@pytest.mark.parametrize("types", [
    "Topic: {dir: other}", "Game: {dir: topics}", "Game: {}", "game: {dir: games}", "Game: {dir: ../x}"])
def test_invalid_domain_types_are_rejected(repo, types):
    make_domain(repo.parents[1], "bad", "title: b\ntypes:\n  " + types)
    with pytest.raises(kb.kb_domains.DomainError):
        kb.use_domain("bad")


def test_search_covers_all_domains_or_one(corpus):
    games = make_domain(corpus.parents[1], "games")
    write_concept(games, "practices/review-replays.md", "Review replays", "Learn from replays.",
                  "Review each lost match.")
    (games / "raw/patch.md").write_text("# Patch\nreview of balance changes\n")
    assert {h["domain"] for h in kb.search("review")} == {"ai", "games"}
    hits = kb.search("review", domains=["games"])
    assert {h["path"] for h in hits} == {"domains/games/knowledge/practices/review-replays.md",
                                         "domains/games/raw/patch.md"}
    assert "games: practices/review-replays.md" in kb.hook_context(
        {"prompt": "how to review replays?"})["systemMessage"]


def test_cli_runs_all_domains_or_the_named_one(repo, capsys):
    games = make_domain(repo.parents[1], "games")
    (games / "raw/g.md").write_text("G")
    assert kb.main(["status"]) == 0
    out = json.loads(capsys.readouterr().out)["domains"]
    assert set(out) == {"ai", "games"} and out["ai"]["pending"] == []
    assert out["games"]["new"][0]["source_concept"] == "domains/games/knowledge/sources/g.md"
    assert kb.main(["status", "--domain", "games"]) == 0
    assert set(json.loads(capsys.readouterr().out)["domains"]) == {"games"}
    assert kb.main(["status", "--domain", "nope"]) == 1
    assert "known: ai, games" in json.loads(capsys.readouterr().out)["error"]


def test_validate_exit_code_reflects_any_domain(repo, capsys):
    games = make_domain(repo.parents[1], "games")
    write_concept(games, "topics/x.md", "X", "d", "[[wiki]]")
    assert kb.main(["validate"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["domains"]["ai"]["ok"] and not out["domains"]["games"]["ok"]


def test_add_domain(repo, capsys):
    assert kb.main(["add-domain", "board-games", "--description", "Rules: all of them"]) == 0
    capsys.readouterr()
    assert (repo.parent / "board-games/raw").is_dir()
    kb.use_domain("board-games")
    assert kb.domain_config("board-games") == {
        "title": "Board games", "description": "Rules: all of them", "types": {}}
    assert kb.main(["add-domain", "board-games"]) == 1  # never overwritten
    assert kb.main(["add-domain", "../evil"]) == 1


def test_pick_needs_a_name_when_ambiguous(repo):
    assert kb.kb_domains.pick(None) == "ai"
    make_domain(repo.parents[1], "games")
    assert kb.kb_domains.pick("games") == "games"
    with pytest.raises(kb.kb_domains.DomainError):
        kb.kb_domains.pick(None)
