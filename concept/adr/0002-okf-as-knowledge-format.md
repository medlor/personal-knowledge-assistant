# ADR-0002: Google Open Knowledge Format (OKF v0.3) as the knowledge graph format

Status: accepted · 2026-12-09

## Context

We want a lean, tool-free, agent-readable and git-diffable format that we can extend
later. Spec: https://github.com/open-knowledge-format/open-knowledge-format (SPEC.md v0.3).

## Decision

- `knowledge/` is one OKF v0.3 bundle (bundle root = `knowledge/`; root `index.md`
  declares `okf_version: "0.3"`).
- We use only core OKF: `type`, `title`, `description`, `resource`, `tags`, `sources`
  (with footnote attribution), `generated`, Markdown links, `index.md` and `log.md`.
- Project-specific metadata goes in `x-pka-*` extension keys, never in new
  unprefixed keys.
- Links are `[text](path.md)` only. `[[wikilinks]]` are not OKF links and are rejected
  by `kb.py validate`.

## Consequences

- Any OKF consumer (for example the `okf-consume` skill) can read the graph.
- No query engine. Navigation is by progressive disclosure through the `index.md`
  files. A search or indexing service is deferred until it is needed.
