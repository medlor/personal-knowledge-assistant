# /// script
# requires-python = ">=3.12"
# dependencies = ["pyyaml>=6", "beautifulsoup4>=4.12", "pillow>=10"]
# ///
"""Deterministic helpers for the knowledge graphs (one OKF v0.3 bundle per domain, in
domains/<domain>/knowledge/; see ADR-0016).

status, apply-staging, index, validate and eval-search run on every domain and print
{"ok": ..., "domains": {<domain>: result}}; `--domain <name>` limits them to one. search
covers all domains unless given --domain.

Subcommands (all print JSON or plain text, exit 1 on failure):
    domains            List the domains with title and description.
    add-domain <name>  Create domains/<name>/ with a domain.md to fill in.
    status             Which raw/ inputs are new / changed / ingested (derived from the graph).
    apply-staging      Move staged new concepts into the bundle, merge additions from new
                       sources into existing ones, report the rest as conflicts.
    index              Regenerate index.md for the bundle root and each type directory.
    validate           Check OKF conformance + project conventions (see concept/).
    sha256 <file>      Print the sha256 of a file (used in Source concepts).
    text <file>        Print a raw file as text for extraction. HTML pages (web-transcribe)
                       become Markdown with section citation links and [Image: ...] markers
                       for the images the extractor should view; other files as-is.
    search <query>     BM25-ranked paths for a question: top -n concepts, then top -r raw
                       files (best chunk). --no-raw; --json; --hook: Claude Code prompt hook.
                       Raw hits carry L<a>-<b>: lines of the file (of `kb.py text` for HTML).
    eval-search        Recall@k / MRR of `search` over the probe questions in evals/probes/
                       of each domain (searching all domains, like a real question).

Run: uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py <subcommand>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kb_domains  # noqa: E402

REPO_ROOT = kb_domains.REPO_ROOT
# The current domain's directories and types; set by use_domain().
DOMAIN = ""
RAW_DIR = KB_DIR = STAGING_DIR = EVALS_DIR = Path("/nonexistent")
OKF_VERSION = "0.3"
EXT_RAW = "x-pka-raw"  # extension key on Source concepts: {file, sha256}

# type -> directory. Changing this set requires an ADR (concept/adr/). A domain adds its
# own types in domain.md (ADR-0016).
CORE_TYPES: dict[str, str] = {
    "Source": "sources",
    "Person": "people",
    "Organization": "organizations",
    "Tool": "tools",
    "Topic": "topics",
    "Practice": "practices",
}
TYPES: dict[str, str] = dict(CORE_TYPES)
RESERVED = {"index.md", "log.md"}
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


# --------------------------------------------------------------------------- io helpers


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def split_frontmatter(text: str) -> tuple[dict | None, str, str | None]:
    """Return (frontmatter, body, error). frontmatter is None when absent/invalid."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None, text, None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") == "---":
            raw = "\n".join(lines[1:i])
            body = "\n".join(lines[i + 1:])
            try:
                data = yaml.safe_load(raw) if raw.strip() else {}
            except yaml.YAMLError as exc:
                return None, body, f"invalid YAML: {exc}"
            if not isinstance(data, dict):
                return None, body, "frontmatter is not a mapping"
            return data, body, None
    return None, text, "unterminated frontmatter"


def read_concept(path: Path) -> tuple[dict | None, str, str | None]:
    return split_frontmatter(path.read_text(encoding="utf-8"))


def raw_units(raw_dir: Path | None = None) -> list[Path]:
    """Ingestable inputs in raw/: every non-hidden file except metadata sidecars (<file>.json)."""
    raw_dir = raw_dir or RAW_DIR
    if not raw_dir.is_dir():
        return []
    files = [p for p in raw_dir.iterdir() if p.is_file() and not p.name.startswith(".")]
    names = {p.name for p in files}
    return sorted(
        p for p in files
        if not (p.suffix == ".json" and p.name[: -len(".json")] in names)
    )


def source_slug(raw_name: str) -> str:
    """Deterministic Source concept slug for a raw file name."""
    stem = Path(raw_name).stem if Path(raw_name).suffix == ".md" else raw_name
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")


def bundle_concepts(kb_dir: Path | None = None) -> list[Path]:
    kb_dir = kb_dir or KB_DIR
    out = []
    for p in sorted(kb_dir.rglob("*.md")):
        rel = p.relative_to(kb_dir)
        if any(part.startswith(".") for part in rel.parts):
            continue
        out.append(p)
    return out


# --------------------------------------------------------------------------- domains


def dir_title(directory: str) -> str:
    return directory.replace("-", " ").capitalize()


def domain_config(name: str) -> dict:
    """Frontmatter of domain.md: title, description, types {Type: {dir, description}}."""
    fm, _, e = split_frontmatter(kb_domains.path(name, "domain.md").read_text(encoding="utf-8"))
    if e or fm is None:
        raise kb_domains.DomainError(f"domains/{name}/domain.md: {e or 'no frontmatter'}")
    return fm


def domain_types(name: str) -> dict[str, str]:
    """Core types plus the domain's own ones, type -> directory."""
    types = dict(CORE_TYPES)
    extra = domain_config(name).get("types") or {}
    if not isinstance(extra, dict):
        raise kb_domains.DomainError(f"domains/{name}/domain.md: `types` must be a mapping")
    for t, spec in extra.items():
        d = spec.get("dir") if isinstance(spec, dict) else None
        if not re.match(r"^[A-Z][A-Za-z]*$", str(t)) or not d or not SLUG_RE.match(str(d)):
            raise kb_domains.DomainError(f"domains/{name}/domain.md: type {t!r} needs a "
                                         "CamelCase name and a kebab-case `dir`")
        if t in types or d in types.values():
            raise kb_domains.DomainError(f"domains/{name}/domain.md: type {t!r} or its dir "
                                         f"{d!r} is already taken")
        types[t] = d
    return types


def use_domain(name: str) -> None:
    """Point the directory and type globals at one domain."""
    global DOMAIN, RAW_DIR, KB_DIR, STAGING_DIR, EVALS_DIR, TYPES
    types = domain_types(kb_domains.check(name))
    DOMAIN, TYPES = name, types
    RAW_DIR = kb_domains.path(name, "raw")
    KB_DIR = kb_domains.path(name, "knowledge")
    STAGING_DIR = KB_DIR / ".staging"
    EVALS_DIR = kb_domains.path(name, "evals", "probes")


def list_domains() -> list[dict]:
    out = []
    for n in kb_domains.names():
        cfg = domain_config(n)
        out.append({"name": n, "title": str(cfg.get("title") or n),
                    "description": str(cfg.get("description") or ""),
                    "extra_types": sorted(set(domain_types(n)) - set(CORE_TYPES))})
    return out


def add_domain(name: str, title: str | None, description: str | None) -> dict:
    if not kb_domains.NAME_RE.match(name):
        raise kb_domains.DomainError(f"{name!r}: a domain name is a lowercase kebab-case slug")
    target = kb_domains.path(name, "domain.md")
    if target.exists():
        raise kb_domains.DomainError(f"domain {name!r} already exists")
    (target.parent / "raw").mkdir(parents=True, exist_ok=True)
    head = yaml.safe_dump({"title": title or name.replace("-", " ").capitalize(),
                           "description": description or "TODO: what belongs in this domain",
                           "types": {}}, sort_keys=False, allow_unicode=True, width=10_000)
    target.write_text(f"---\n{head}---\n\n# Extraction hints\n\n"
                      "None yet.\n", encoding="utf-8")
    return {"ok": True, "created": str(target.relative_to(REPO_ROOT))}


# --------------------------------------------------------------------------- status


def compute_status() -> dict:
    ingested: dict[str, dict] = {}
    for p in sorted((KB_DIR / "sources").glob("*.md")):
        fm, _, _ = read_concept(p)
        ext = (fm or {}).get(EXT_RAW) or {}
        if isinstance(ext, dict) and ext.get("file"):
            ingested[ext["file"]] = {"concept": str(p.relative_to(REPO_ROOT)),
                                     "sha256": ext.get("sha256")}
    result: dict[str, list] = {"new": [], "changed": [], "ingested": [], "missing_raw": []}
    seen = set()
    for unit in raw_units():
        seen.add(unit.name)
        entry = {"file": str(unit.relative_to(REPO_ROOT))}
        sidecar = unit.with_name(unit.name + ".json")
        if sidecar.exists():
            entry["metadata"] = str(sidecar.relative_to(REPO_ROOT))
        known = ingested.get(unit.name)
        entry["sha256"] = sha256(unit)
        entry["source_concept"] = (
            known["concept"] if known
            else str((KB_DIR / "sources" / f"{source_slug(unit.name)}.md").relative_to(REPO_ROOT))
        )
        if not known:
            result["new"].append(entry)
            continue
        if known["sha256"] != entry["sha256"]:
            result["changed"].append(entry)
        else:
            result["ingested"].append(entry)
    for name, known in ingested.items():
        if name not in seen:
            result["missing_raw"].append({"file": str((RAW_DIR / name).relative_to(REPO_ROOT)), "concept": known["concept"]})
    result["pending"] = result["new"] + result["changed"]
    return result


# --------------------------------------------------------------------------- staging


FOOTNOTE_DEF_RE = re.compile(r"^\[\^[^\]]+\]:")


PLAIN_RE = re.compile(r"^[A-Za-z0-9/][A-Za-z0-9/._-]*$")


def _yaml_str(value) -> str:
    """A YAML scalar that always round-trips: plain for simple slugs and paths,
    otherwise double-quoted (JSON strings are valid YAML)."""
    if isinstance(value, str):
        if PLAIN_RE.match(value) and yaml.safe_load(value) == value:
            return value
        return json.dumps(value, ensure_ascii=False)
    return yaml.safe_dump(value, default_flow_style=True,
                          width=10_000).strip().removesuffix("...").strip()


def _flow(value) -> str:
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k}: {_flow(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_flow(v) for v in value) + "]"
    return _yaml_str(value)


def _merge_frontmatter(raw: str, fm: dict, new_sources: list[dict], tags: list,
                       generated) -> str:
    """Edit the frontmatter text in place (keeps the existing style); fall back to a
    full safe_dump when the layout is unexpected. The result always re-parses to the
    intended mapping."""
    want = dict(fm)
    want["sources"] = list(fm.get("sources") or []) + new_sources
    if tags:
        want["tags"] = tags
    if generated is not None:
        want["generated"] = generated

    lines = raw.split("\n")
    try:
        def top(key: str) -> int | None:
            return next((i for i, l in enumerate(lines) if l.startswith(f"{key}:")), None)

        for key, val in (("generated", want.get("generated")), ("tags", want.get("tags"))):
            if val is None:
                continue
            i = top(key)
            if i is None:
                lines.insert(top("sources") or len(lines), f"{key}: {_flow(val)}")
            elif i + 1 < len(lines) and lines[i + 1].startswith((" ", "-")):
                raise ValueError(f"{key} is a block")
            else:
                lines[i] = f"{key}: {_flow(val)}"
        i = top("sources")
        if i is None:
            raise ValueError("no sources")
        end = i + 1
        while end < len(lines) and lines[end].startswith((" ", "-")):
            end += 1
        add = []
        for s in new_sources:
            items = list(s.items())
            add.append(f"  - {items[0][0]}: {_yaml_str(items[0][1])}")
            add += [f"    {k}: {_yaml_str(v)}" for k, v in items[1:]]
        lines[end:end] = add
        text = "\n".join(lines)
        if yaml.safe_load(text) != want:
            raise ValueError("round-trip mismatch")
        return text
    except (ValueError, yaml.YAMLError):
        return yaml.safe_dump(want, sort_keys=False, allow_unicode=True, width=10_000).rstrip("\n")


def merge_staged(staged: Path, target: Path) -> dict | None:
    """Merge a staged contribution (see extraction-guide.md step 4) into an existing
    concept. Returns None when it needs judgment (a re-ingested source already in the
    target, a type mismatch or invalid frontmatter); the file is then left alone."""
    s_text, t_text = staged.read_text(encoding="utf-8"), target.read_text(encoding="utf-8")
    sfm, sbody, se = split_frontmatter(s_text)
    tfm, tbody, te = split_frontmatter(t_text)
    if se or te or not sfm or not tfm or sfm.get("type") != tfm.get("type"):
        return None
    have = {s.get("id") for s in tfm.get("sources") or []}
    new_sources = [s for s in sfm.get("sources") or [] if s.get("id") not in have]
    if not new_sources or len(new_sources) != len(sfm.get("sources") or []):
        return None  # same source again: content may be replaced, not appended

    tags = list(tfm.get("tags") or [])
    tags += [t for t in sfm.get("tags") or [] if t not in tags]
    raw_fm = t_text.split("\n---", 1)[0].removeprefix("---\n")
    new_fm = _merge_frontmatter(raw_fm, tfm, new_sources, tags, sfm.get("generated"))

    s_lines = sbody.strip("\n").split("\n")
    s_defs = [l for l in s_lines if FOOTNOTE_DEF_RE.match(l)]
    s_content = "\n".join(l for l in s_lines if l not in s_defs).strip("\n")
    t_lines = tbody.rstrip("\n").split("\n")
    first_def = next((i for i, l in enumerate(t_lines) if FOOTNOTE_DEF_RE.match(l)),
                     len(t_lines))
    head = "\n".join(t_lines[:first_def]).rstrip("\n")
    defs = t_lines[first_def:] + [d for d in s_defs if d not in t_lines]
    body = head + "\n\n" + s_content + "\n" + ("\n" + "\n".join(defs) if defs else "")
    target.write_text(f"---\n{new_fm}\n---\n{body.rstrip(chr(10))}\n", encoding="utf-8")
    staged.unlink()
    out = {"target": str(target.relative_to(REPO_ROOT)),
           "sources_added": [s.get("id") for s in new_sources]}
    if sfm.get("description") and sfm.get("description") != tfm.get("description"):
        out["staged_description"] = sfm["description"]
    return out


def apply_staging() -> dict:
    """Staging layout (in the domain): knowledge/.staging/<raw-stem>/<type-dir>/<slug>.md.

    New targets are moved into the bundle. Contributions to existing targets from a
    source not yet cited there are merged automatically (sources and tags unioned,
    body appended before the footnote definitions, `description` kept). The rest stay
    in staging as conflicts for the orchestrator to merge by hand.
    """
    moved, merged, conflicts = [], [], []
    if STAGING_DIR.is_dir():
        for staged in sorted(STAGING_DIR.glob("*/*/*.md")):
            rel = Path(*staged.relative_to(STAGING_DIR).parts[1:])
            target = KB_DIR / rel
            if target.exists():
                result = merge_staged(staged, target)
                if result:
                    merged.append(result)
                    continue
                conflicts.append({"staged": str(staged.relative_to(REPO_ROOT)),
                                  "target": str(target.relative_to(REPO_ROOT))})
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(staged, target)
            moved.append(str(target.relative_to(REPO_ROOT)))
        for d in sorted(STAGING_DIR.rglob("*"), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        if STAGING_DIR.is_dir() and not any(STAGING_DIR.iterdir()):
            STAGING_DIR.rmdir()
    return {"moved": moved, "merged": merged, "conflicts": conflicts}


# --------------------------------------------------------------------------- index


def _entry_line(path: Path, base: Path) -> tuple[str, str]:
    fm, _, _ = read_concept(path)
    fm = fm or {}
    title = str(fm.get("title") or path.stem)
    desc = str(fm.get("description") or "").strip()
    rel = path.relative_to(base).as_posix()
    return title.lower(), f"* [{title}]({rel})" + (f" - {desc}" if desc else "")


def build_indexes() -> list[str]:
    written = []
    KB_DIR.mkdir(parents=True, exist_ok=True)  # fresh clone: knowledge/ is gitignored
    root_index = KB_DIR / "index.md"
    root_fm = {}
    if root_index.exists():
        root_fm, _, _ = read_concept(root_index)
        root_fm = root_fm or {}
    root_fm.setdefault("okf_version", OKF_VERSION)
    cfg = domain_config(DOMAIN)
    root_fm["title"] = f"Personal knowledge graph: {cfg.get('title') or DOMAIN}"
    root_fm["description"] = str(cfg.get("description") or "")
    sections = []
    for type_name, d in TYPES.items():
        dir_path = KB_DIR / d
        concepts = [p for p in sorted(dir_path.glob("*.md")) if p.name not in RESERVED] \
            if dir_path.is_dir() else []
        if not concepts:
            continue
        lines = [line for _, line in sorted(_entry_line(p, dir_path) for p in concepts)]
        (dir_path / "index.md").write_text(
            f"# {dir_title(d)}\n\n" + "\n".join(lines) + "\n", encoding="utf-8")
        written.append(str((dir_path / "index.md").relative_to(REPO_ROOT)))
        sections.append(f"* [{dir_title(d)}]({d}/) - {len(concepts)} `{type_name}` concept(s)")
    header = yaml.safe_dump(root_fm, sort_keys=False, allow_unicode=True, width=100)
    body = "# Knowledge graph\n\n" + ("\n".join(sections) if sections else "_Empty._") + "\n"
    if (KB_DIR / "log.md").exists():
        body += "\n# History\n\n* [Change log](log.md) - what was ingested when\n"
    root_index.write_text(f"---\n{header}---\n\n{body}", encoding="utf-8")
    written.append(str(root_index.relative_to(REPO_ROOT)))
    return written


# --------------------------------------------------------------------------- validate

LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FOOTREF_RE = re.compile(r"\[\^([^\]]+)\](?!:)")


def _resolve(target: str, file: Path) -> Path | None:
    target = target.split("#", 1)[0]
    if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):
        return None
    base = KB_DIR if target.startswith("/") else file.parent
    return (base / target.lstrip("/")).resolve()


def validate() -> dict:
    errors, warnings = [], []

    def err(p: Path, msg: str):
        errors.append(f"{p.relative_to(REPO_ROOT)}: {msg}")

    def warn(p: Path, msg: str):
        warnings.append(f"{p.relative_to(REPO_ROOT)}: {msg}")

    root_index = KB_DIR / "index.md"
    if root_index.exists():
        fm, _, e = read_concept(root_index)
        if e or not fm or str(fm.get("okf_version")) != OKF_VERSION:
            err(root_index, f"root index.md needs frontmatter with okf_version: \"{OKF_VERSION}\"")
    else:
        warn(KB_DIR, "no root index.md (run `kb.py index`)")

    for p in bundle_concepts():
        if p.name in RESERVED:
            continue
        fm, body, e = read_concept(p)
        if e:
            err(p, e)
            continue
        if not fm or not fm.get("type"):
            warn(p, "no `type` -> not a concept, OKF consumers will skip it")
            continue
        t = fm["type"]
        if t not in TYPES:
            err(p, f"type {t!r} not in allowed set {sorted(TYPES)} (add it to domain.md)")
        elif p.parent != KB_DIR / TYPES[t]:
            err(p, f"type {t!r} must live in {KB_DIR.relative_to(REPO_ROOT)}/{TYPES[t]}/")
        if not SLUG_RE.match(p.stem):
            err(p, "filename must be a lowercase kebab-case slug")
        for key in ("title", "description"):
            if not fm.get(key):
                warn(p, f"missing `{key}`")
        gen = fm.get("generated")
        if not (isinstance(gen, dict) and gen.get("by")):
            warn(p, "missing `generated.by` (provenance of the concept itself)")
        srcs = fm.get("sources") or []
        if not isinstance(srcs, list):
            err(p, "`sources` must be a list")
            srcs = []
        ids = set()
        for s in srcs:
            if not isinstance(s, dict) or not s.get("resource"):
                err(p, "every `sources` entry needs `resource`")
                continue
            if s.get("id"):
                ids.add(str(s["id"]))
        if t != "Source" and not srcs:
            err(p, "non-Source concepts must cite at least one source (provenance rule)")
        for label in set(FOOTREF_RE.findall(body)):
            if label not in ids:
                warn(p, f"footnote [^{label}] has no matching sources[].id")
        if "[[" in body:
            err(p, "[[wikilinks]] are not OKF links; use [text](path.md)")
        for target in LINK_RE.findall(body):
            resolved = _resolve(target, p)
            if resolved and resolved.suffix == ".md" and not resolved.exists():
                warn(p, f"broken link -> {target}")
        if t == "Source":
            ext = fm.get(EXT_RAW)
            if not (isinstance(ext, dict) and ext.get("file") and ext.get("sha256")):
                err(p, f"Source concept needs `{EXT_RAW}: {{file, sha256}}`")
            elif not (RAW_DIR / ext["file"]).exists():
                warn(p, f"raw file {ext['file']} not present locally")
            if not fm.get("resource"):
                warn(p, "Source concept should set `resource` (original URI)")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


# --------------------------------------------------------------------------- text

HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCKS = HEADINGS | {"p", "ul", "ol", "li", "figure", "figcaption", "table", "pre", "blockquote",
                     "div", "section", "header", "footer", "article", "main", "aside", "hr",
                     "dl", "dt", "dd", "details", "summary"}
SKIP = {"script", "style", "noscript", "template", "head"}


def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _inline(node) -> str:
    """Inline Markdown of a node: links, emphasis, code, images; SVG reduced to its label."""
    from bs4 import NavigableString, Tag  # noqa: PLC0415
    if isinstance(node, NavigableString):
        return "" if type(node).__name__ in ("Comment", "Doctype") else _ws(str(node))
    if not isinstance(node, Tag) or node.name in SKIP:
        return ""
    if node.name == "svg":
        label = node.get("aria-label")
        return f" [Figure: {_ws(label).strip()}] " if label else ""
    if node.name == "img":
        return f"![{_ws(node.get('alt', '')).strip()}]({node.get('src', '')})"
    if node.name == "br":
        return " "
    inner = "".join(_inline(c) for c in node.children)
    if node.get("role") == "img" and node.get("aria-label"):
        inner = f" [Figure: {_ws(node['aria-label']).strip()}] " + inner
    if node.name == "a" and node.get("href") and inner.strip():
        return f"[{inner.strip()}]({node['href']})"
    if node.name in ("strong", "b") and inner.strip():
        return f"**{inner.strip()}**"
    if node.name in ("em", "i") and inner.strip():
        return f"*{inner.strip()}*"
    if node.name == "code" and inner.strip():
        return f"`{inner.strip()}`"
    return inner


def _list(node, depth: int = 0) -> list[str]:
    lines = []
    for i, li in enumerate(node.find_all("li", recursive=False), 1):
        nested = [n.extract() for n in li.find_all(["ul", "ol"], recursive=False)]
        bullet = f"{i}." if node.name == "ol" else "-"
        lines.append("  " * depth + f"{bullet} " + _ws(_inline(li)).strip())
        for n in nested:
            lines.extend(_list(n, depth + 1))
    return lines


def _blocks(node, source_url: str | None, out: list[str]) -> None:
    from bs4 import NavigableString, Tag  # noqa: PLC0415
    run: list = []  # consecutive inline children -> one paragraph

    def flush():
        text = "".join(_inline(n) for n in run).strip()
        if text:
            out.append(re.sub(r" {2,}", " ", text))
        run.clear()

    for child in node.children:
        if isinstance(child, NavigableString) or (
                isinstance(child, Tag) and child.name not in BLOCKS):
            run.append(child)
            continue
        flush()
        name = child.name
        if name in HEADINGS:
            title = _inline(child).strip()
            line = "#" * int(name[1]) + " " + title
            if source_url and child.get("id"):
                line += f"\ncite: [§ {title}]({source_url}#{child['id']})"
            out.append(line)
        elif name in ("ul", "ol"):
            out.append("\n".join(_list(child)))
        elif name == "pre":
            out.append("```\n" + child.get_text().rstrip("\n") + "\n```")
        elif name == "blockquote":
            sub: list[str] = []
            _blocks(child, source_url, sub)
            out.extend("> " + b.replace("\n", "\n> ") for b in sub)
        elif name == "table":
            out.append("\n".join(
                "| " + " | ".join(_ws(_inline(c)).strip() for c in tr.find_all(["td", "th"])) + " |"
                for tr in child.find_all("tr")))
        elif name == "hr":
            out.append("---")
        else:
            _blocks(child, source_url, out)
    flush()


MAX_IMAGES = 8         # images an extractor views per source (largest first)
MIN_IMAGE_PX = 200     # smaller in both dimensions -> decorative (logo, icon), skipped


def _image_size(path: Path) -> tuple[int, int] | None:
    """Pixel size from the file header, None if unreadable (e.g. SVG)."""
    from PIL import Image  # noqa: PLC0415
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:  # noqa: BLE001
        return None


def _mark_images(root, page: Path, meta: dict) -> None:
    """Replace every <img> with a text marker (or drop it), deterministically:

    - the preview image (sidecar `image`, i.e. og:image) and images under
      MIN_IMAGE_PX in both dimensions are dropped;
    - of the rest, the MAX_IMAGES largest (by pixel area, then document order) become
      `[Image: <repo-relative path> | alt: "..."]` for the extractor to open;
    - the others become `[Image not viewed (limit N per source) ...]`.
    """
    preview = {a.get("file") for a in meta.get("assets", [])
               if meta.get("image") and a.get("url") == meta["image"]}
    candidates = []
    for img in root.find_all("img"):
        src, alt = img.get("src", ""), _ws(img.get("alt", "")).strip()
        alt_txt = f' | alt: "{alt}"' if alt else ""
        local = page.parent / src
        if src in preview:
            img.decompose()
        elif re.match(r"^[a-z][a-z0-9+.-]*:", src, re.I) or not local.is_file():
            img.replace_with(f" [Image not downloaded: {src}{alt_txt}] ")
        else:
            size = _image_size(local)
            if size and max(size) < MIN_IMAGE_PX:
                img.decompose()
            else:
                candidates.append((img, local, alt_txt, size[0] * size[1] if size else 0))
    by_size = sorted(range(len(candidates)), key=lambda i: (-candidates[i][3], i))
    keep = set(by_size[:MAX_IMAGES])
    for i, (img, local, alt_txt, _) in enumerate(candidates):
        if i in keep:
            try:
                shown = local.resolve().relative_to(REPO_ROOT.resolve())
            except ValueError:
                shown = local.resolve()
            img.replace_with(f" [Image: {shown}{alt_txt}] ")
        else:
            img.replace_with(f" [Image not viewed (limit {MAX_IMAGES} per source){alt_txt}] ")


def raw_text(path: Path) -> str:
    """Text view of a raw file for extraction. HTML -> Markdown; anything else as-is.

    For HTML, headings with an id get a `cite: [§ Heading](<source_url>#id)` line
    (source_url from the <file>.json sidecar) that concepts copy as a deep link, and
    images become markers (see _mark_images).
    """
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() not in (".html", ".htm"):
        return text
    from bs4 import BeautifulSoup  # noqa: PLC0415
    sidecar = path.with_name(path.name + ".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    soup = BeautifulSoup(text, "html.parser")
    root = soup.find("article") or soup.body or soup
    _mark_images(root, path, meta)
    out: list[str] = []
    _blocks(root, meta.get("source_url"), out)
    return "\n\n".join(out) + "\n"


# --------------------------------------------------------------------------- search

# Ranked keyword search (ADR-0010): an in-memory SQLite FTS5 index, rebuilt per call
# (no index file, never stale), Porter stemming, BM25 with title > description > body.
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".html", ".htm"}
BM25_WEIGHTS = (5.0, 3.0, 1.0)  # title, description, body
CHUNK_LINES = 40  # raw text is split at headings, long sections into windows this size
STOPWORDS = set("""
a about above after again all also am an and any are as at be because been before being
between both but by can could did do does doing down during each few for from further had
has have having he her here hers him his how i if in into is it its itself just me more
most my no nor not now of off on once only or other our out over own same she should so
some such than that the their them then there these they this those through to too under
until up very was we were what when where which while who whom why will with would you
your yours tell know explain describe give show find please say said says
der die das und oder ist sind ein eine einen was wie wer wo warum mit von zu im in den
dem des fur für auf es ich du wir sie nicht""".split())
TERM_RE = re.compile(r"\w+", re.UNICODE)


def query_terms(query: str) -> list[str]:
    """Distinct lowercase content words of a natural-language query."""
    seen: list[str] = []
    for t in TERM_RE.findall(query.lower()):
        t = t.strip("_")
        if (len(t) > 1 or t.isdigit()) and t not in STOPWORDS and t not in seen:
            seen.append(t)
    return seen


def _chunks(text: str, offset: int = 0) -> list[tuple[str, str, str]]:
    """Split text at Markdown headings, long sections into CHUNK_LINES windows.
    Returns (loc "L<a>-<b>" in 1-based lines of `text` + offset, heading, chunk text)."""
    lines = text.split("\n")
    starts = [i for i, l in enumerate(lines) if l.startswith("#")]
    bounds = sorted({0, *starts, len(lines)})
    out = []
    for a, b in zip(bounds, bounds[1:]):
        heading = lines[a].lstrip("#").strip() if lines[a].startswith("#") else ""
        for w in range(a, b, CHUNK_LINES):
            e = min(w + CHUNK_LINES, b)
            body = "\n".join(lines[w:e]).strip()
            if body:
                out.append((f"L{w + 1 + offset}-{e + offset}", heading, body))
    return out


def search_documents(include_raw: bool = True, domains: list[str] | None = None) -> list[dict]:
    """Searchable units of the given domains (default: all): every concept (whole) and
    every text raw file (in chunks)."""
    docs = []
    for name in kb_domains.names() if domains is None else domains:
        docs += [{**d, "domain": name} for d in _domain_documents(name, include_raw)]
    return docs


def _domain_documents(name: str, include_raw: bool) -> list[dict]:
    docs = []
    for p in bundle_concepts(kb_domains.path(name, "knowledge")):
        if p.name in RESERVED:
            continue
        fm, body, _ = read_concept(p)
        fm = fm or {}
        docs.append({"path": str(p.relative_to(REPO_ROOT)), "kind": "concept", "loc": "",
                     "title": str(fm.get("title") or p.stem),
                     "description": str(fm.get("description") or ""), "body": body})
    if not include_raw:
        return docs
    for unit in raw_units(kb_domains.path(name, "raw")):
        if unit.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = raw_text(unit)
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        sidecar = unit.with_name(unit.name + ".json")
        meta = {}
        if sidecar.exists():
            try:
                meta = json.loads(sidecar.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
        offset = 0
        if unit.suffix.lower() in (".md", ".markdown"):
            fm, body, _ = split_frontmatter(text)
            if fm is not None:
                meta = {**fm, **meta}
                offset = text.count("\n") - body.count("\n")
                text = body
        title = str(meta.get("title") or unit.name)
        for loc, heading, chunk in _chunks(text, offset):
            docs.append({"path": str(unit.relative_to(REPO_ROOT)), "kind": "raw", "loc": loc,
                         "title": title, "description": heading, "body": chunk})
    return docs


def search(query: str, limit: int = 8, include_raw: bool = True,
           raw_limit: int = 3, domains: list[str] | None = None) -> list[dict]:
    """BM25-ranked paths for a natural-language query over the given domains (default:
    all, in one index so their scores are comparable): the best `limit` concepts, then
    the best `raw_limit` raw files (one hit per path, its best chunk). Concepts and raw
    chunks are ranked separately because their scores are not comparable (whole short
    concepts vs. transcript windows), and concepts come first in the answer workflow.
    Every hit lists the query terms it matched."""
    import sqlite3  # noqa: PLC0415

    terms = query_terms(query)
    if not terms:
        return []
    con = sqlite3.connect(":memory:")
    con.execute("CREATE VIRTUAL TABLE d USING fts5(title, description, body, path UNINDEXED,"
                " kind UNINDEXED, loc UNINDEXED, domain UNINDEXED, tokenize='porter unicode61')")
    con.executemany("INSERT INTO d VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(x["title"], x["description"], x["body"], x["path"], x["kind"], x["loc"],
                      x["domain"]) for x in search_documents(include_raw, domains)])
    quoted = ['"' + t.replace('"', "") + '"' for t in terms]
    rows = con.execute(
        "SELECT rowid, domain, path, kind, loc, title, description, bm25(d, ?, ?, ?) AS s,"
        " snippet(d, 2, '**', '**', ' … ', 16) FROM d WHERE d MATCH ? ORDER BY s",
        (*BM25_WEIGHTS, " OR ".join(quoted))).fetchall()
    quota = {"concept": limit, "raw": raw_limit if include_raw else 0}
    hits, seen = [], set()
    for rowid, domain, path, kind, loc, title, desc, score, snip in rows:
        if path in seen or quota[kind] <= 0:
            continue
        seen.add(path)
        quota[kind] -= 1
        matched = [t for t, q in zip(terms, quoted) if con.execute(
            "SELECT 1 FROM d WHERE d MATCH ? AND rowid = ?", (q, rowid)).fetchone()]
        hits.append({"domain": domain, "path": path, "kind": kind, "loc": loc, "title": title,
                     "description": desc if kind == "concept" else "",
                     "section": desc if kind == "raw" else "",
                     "score": round(-score, 3), "matched": matched,
                     "snippet": _ws(snip).strip()})
        if not any(quota.values()):
            break
    con.close()
    return sorted(hits, key=lambda h: h["kind"] != "concept")  # stable: rank kept


def format_hits(query: str, hits: list[dict]) -> str:
    if not hits:
        return f"No knowledge-base hits for: {query}\n"
    out = [f'BM25 hits for "{query}" (terms: {", ".join(query_terms(query))})']
    for i, h in enumerate(hits, 1):
        where = f"{h['path']}:{h['loc']}" if h["loc"] else h["path"]
        out.append(f"{i}. {where}  [{h['kind']}] score {h['score']}"
                   f"  matched: {', '.join(h['matched'])}")
        label = h["title"] + (f" § {h['section']}" if h["section"] else "")
        out.append(f"   {label}" + (f" - {h['description']}" if h["description"] else ""))
        out.append(f"   … {h['snippet']}")
    return "\n".join(out) + "\n"


HOOK_LIMIT, HOOK_RAW_LIMIT = 5, 2
QUESTION_RE = re.compile(
    r"\?\s*$|^\s*(what|how|why|who|whom|whose|when|where|which|is|are|does|do|did|can|"
    r"could|should|would|was|were|has|have|explain|summari[sz]e|compare|list|tell|describe|"
    r"according|was|wie|warum|wer|wann|wo|welche[rsmn]?|gibt|kann|soll|erkl[äa]re?)\b",
    re.IGNORECASE)


def is_question(prompt: str) -> bool:
    return bool(QUESTION_RE.search(prompt.strip()))


def hook_context(payload: dict) -> dict | None:
    """Claude Code UserPromptSubmit hook: add the BM25 hits for the user's prompt to
    the context. None (no output) for slash commands, prompts that are not questions,
    and prompts without relevant hits. A hit counts when it matches at least half of
    the distinct query terms (and at least two when the query has two or more)."""
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt or prompt.startswith("/") or not is_question(prompt):
        return None
    terms = query_terms(prompt)
    need = max(min(2, len(terms)), -(-len(terms) // 2))
    hits = [h for h in search(prompt, limit=HOOK_LIMIT, raw_limit=HOOK_RAW_LIMIT)
            if len(h["matched"]) >= need]
    if not terms or not hits:
        return None
    context = (
        "Knowledge-base search ran automatically on this prompt (kb.py search, BM25). "
        "If the prompt is a question for the knowledge base, start from these hits and "
        "follow the answer workflow in AGENTS.md; otherwise ignore them.\n\n"
        + format_hits(prompt[:200], hits))
    top = ", ".join(h["path"].removeprefix("domains/").replace("/knowledge/", ": ", 1) for h in hits[:3])
    return {"systemMessage": f"kb search: {len(hits)} BM25 hit(s) - {top}",
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": context}}


# --------------------------------------------------------------------------- eval-search


def eval_search(k: int = 5) -> dict:
    """Retrieval check over the current domain's probe questions (ADR-0011). The search
    covers all domains, as for a real question; probe paths are relative to the domain.
    A probe is found when one of its expected `paths` (or else its Source concept) is
    among the top k concept hits. Reports recall@k, MRR and the misses."""
    probes = []
    base = kb_domains.path(DOMAIN).relative_to(REPO_ROOT).as_posix()
    for f in sorted(EVALS_DIR.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        source = data.get("source", "")
        fallback = [source]
        for p in data.get("probes", []):
            probes.append({"file": f.name, "q": p["q"],
                           "expect": [f"{base}/{e}" for e in p.get("paths") or fallback]})
    found, rr, misses = 0, 0.0, []
    for p in probes:
        ranked = [h["path"] for h in search(p["q"], limit=k, raw_limit=0)]
        rank = next((i for i, path in enumerate(ranked, 1) if path in p["expect"]), None)
        if rank:
            found += 1
            rr += 1 / rank
        else:
            misses.append({"probe": p["file"], "q": p["q"], "expect": p["expect"],
                           "top": ranked[:3]})
    n = len(probes)
    return {"probes": n, "k": k, "recall_at_k": round(found / n, 3) if n else None,
            "mrr": round(rr / n, 3) if n else None, "misses": misses}


# --------------------------------------------------------------------------- cli


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    dom = argparse.ArgumentParser(add_help=False)
    dom.add_argument("--domain", help="only this domain (default: all)")
    sub.add_parser("domains")
    ad = sub.add_parser("add-domain")
    ad.add_argument("name")
    ad.add_argument("--title")
    ad.add_argument("--description")
    for name in ("status", "apply-staging", "index", "validate"):
        sub.add_parser(name, parents=[dom])
    sp = sub.add_parser("sha256")
    sp.add_argument("file", type=Path)
    tp = sub.add_parser("text")
    tp.add_argument("file", type=Path)
    sq = sub.add_parser("search", parents=[dom])
    sq.add_argument("query", nargs="*")
    sq.add_argument("-n", type=int, default=8, help="concept hits (default 8)")
    sq.add_argument("-r", type=int, default=3, help="raw-file hits (default 3)")
    sq.add_argument("--no-raw", action="store_true", help="search concepts only")
    sq.add_argument("--json", action="store_true")
    sq.add_argument("--hook", action="store_true",
                    help="Claude Code UserPromptSubmit hook: hook JSON on stdin")
    ev = sub.add_parser("eval-search", parents=[dom])
    ev.add_argument("-k", type=int, default=5)
    args = ap.parse_args(argv)

    try:
        return run(args)
    except kb_domains.DomainError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


def run(args: argparse.Namespace) -> int:
    if args.cmd == "text":
        sys.stdout.write(raw_text(args.file))
        return 0
    if args.cmd == "sha256":
        print(sha256(args.file))
        return 0
    if args.cmd in ("domains", "add-domain"):
        out = ({"domains": list_domains()} if args.cmd == "domains"
               else add_domain(args.name, args.title, args.description))
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "search":
        if args.hook:  # never fail or block the user's prompt
            try:
                out = hook_context(json.load(sys.stdin))
            except Exception:  # noqa: BLE001
                return 0
            if out:
                print(json.dumps(out))
            return 0
        query = " ".join(args.query)
        hits = search(query, limit=args.n, include_raw=not args.no_raw, raw_limit=args.r,
                      domains=kb_domains.select(args.domain))
        sys.stdout.write(json.dumps(hits, indent=2) + "\n" if args.json
                         else format_hits(query, hits))
        return 0

    action = {"status": compute_status, "apply-staging": apply_staging,
              "index": lambda: {"written": build_indexes()}, "validate": validate,
              "eval-search": lambda: eval_search(args.k)}[args.cmd]
    results = {}
    for name in kb_domains.select(args.domain):
        use_domain(name)
        results[name] = action()
    ok = all(r.get("ok", True) for r in results.values())
    print(json.dumps({"ok": ok, "domains": results}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
