# ADR-0012: Knowledge base data stays out of git

Status: accepted · 2026-12-11 · Amends [ADR-0001](0001-raw-and-derived-knowledge.md)

## Context

The repository is published as a reusable solution stack (skills, scripts, design).
The knowledge graph and the probe questions are derived from one person's inputs and
are personal data, so they must not reach a public remote.

## Decision

- `raw/`, `knowledge/` and `evals/` are all gitignored. Git holds only the code,
  skills, `concept/`, agent instructions and `.env.sample`.
- A fresh clone starts with an empty knowledge base. The first ingest creates
  `knowledge/` and `evals/probes/`.

## Consequences

- No git history or diffs for the graph. Back up `raw/`, `knowledge/` and `evals/`
  outside git (a separate private repo, a synced folder or a tarball).
- `knowledge/` can always be rebuilt from `raw/` (ADR-0001), but that costs a full
  re-ingest; `evals/probes/` is regenerated with it.
