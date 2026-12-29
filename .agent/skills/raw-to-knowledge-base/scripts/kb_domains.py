"""Knowledge domains (ADR-0016): one stack, one independent knowledge base per domain.

    domains/<name>/domain.md   scope, extra concept types, extraction hints (marks a domain)
    domains/<name>/raw|knowledge|evals|site

Shared by the scripts of all skills (they put this directory on sys.path). Standard
library only, so every script can import it without extra dependencies.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DOMAINS_DIR = REPO_ROOT / "domains"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class DomainError(ValueError):
    """Unknown, missing or ambiguous domain."""


def names() -> list[str]:
    """All domains: the directories in domains/ that have a domain.md."""
    return sorted(p.parent.name for p in DOMAINS_DIR.glob("*/domain.md"))


def path(name: str, *parts: str) -> Path:
    return DOMAINS_DIR.joinpath(name, *parts)


def check(name: str) -> str:
    known = names()
    if name not in known:
        raise DomainError(f"unknown domain {name!r}; known: {', '.join(known) or 'none'} "
                          "(create one with `kb.py add-domain <name>`)")
    return name


def pick(name: str | None) -> str:
    """The one domain to write to. Without a name only a sole domain is unambiguous."""
    if name:
        return check(name)
    known = names()
    if len(known) == 1:
        return known[0]
    raise DomainError(f"--domain is required; known: {', '.join(known) or 'none'}")


def select(name: str | None) -> list[str]:
    """The domains to process: the named one, or all."""
    return [check(name)] if name else names()
