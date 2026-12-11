# ADR-0003: Ingest state derived from the graph; parallel extraction, serial merge

Status: accepted · 2026-12-09

## Context

`raw-to-knowledge-base` must know which raw files still need ingesting, and it runs
one subagent per file. Several sources can touch the same concept (e.g. `tools/claude-code`).

## Decision

- **No manifest.** A raw file is *ingested* when a Source concept has
  `x-pka-raw.file == <name>` and `x-pka-raw.sha256` matches the file. If the hash
  differs, the file is *changed* and gets re-ingested. This keeps a single source of
  truth that can't drift.
- **Source concepts map 1:1 to raw files**, with a deterministic slug (the lowercased
  raw filename stem).
- **Concurrency contract:** extraction subagents run in parallel, but each one writes
  only its own Source concept and its own staging dir
  `knowledge/.staging/<slug>/` (a dot dir, so it is outside the OKF bundle). The
  orchestrator applies staging one item at a time: new targets are moved, and existing
  targets are merged by the orchestrator (contributions from new sources are merged
  by `kb.py apply-staging` itself since [ADR-0008](0008-mechanical-merge-in-apply-staging.md)).

## Consequences

- Parallel extraction can never cause lost updates.
- Merging conflicts costs orchestrator context. If that becomes a bottleneck, add a
  dedicated merge subagent per conflicting concept.
