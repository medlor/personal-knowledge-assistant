# ADR-0004: Fixed starter set of concept types, one directory per type, English

Status: accepted · 2026-12-09 · domains can add types since [ADR-0016](0016-knowledge-domains.md)

## Context

OKF doesn't prescribe types. If agents choose types freely, the taxonomy drifts
(Tool vs Software vs Product).

## Decision

- Allowed `type` values: `Source`, `Person`, `Organization`, `Tool`, `Topic`, `Practice`.
- Each type lives in its own directory: `sources/`, `people/`, `organizations/`,
  `tools/`, `topics/`, `practices/`.
- File names are English lowercase kebab-case slugs. The concept ID is `<dir>/<slug>`.
- A Source concept per raw file, plus atomic concepts that are merged across sources.
- All content is written in English. Quotes may stay in the original language.
- Raw YouTube transcripts keep timestamps, so claims cite `…&t=<s>s` deep links.

## Consequences

- `kb.py validate` enforces the type set, the directory and the slug.
- A new type needs a new ADR plus an update to `TYPES` in `kb.py` and to the
  extraction guide.
