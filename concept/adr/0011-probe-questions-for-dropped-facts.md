# ADR-0011: Probe questions check each ingest for dropped facts

Status: accepted · 2026-12-10

## Context

Extraction summarizes, and a compiled wiki loses details (WiCER, 2026: checking the
compiled knowledge with diagnostic probes and fixing what they find recovers most of the
quality that one-shot compilation loses). Nothing measured whether the graph still
answers what its sources say, or whether search finds it.

## Decision

- Each extraction subagent also writes `evals/probes/<source slug>.json`: 5–8 questions
  a reader of the raw source could answer, with the answer, its deep link, and the
  concept `paths` that state it (format in the extraction guide).
- After index and validate, one grader subagent per new source answers the questions
  (without the answers) from `knowledge/` only, using `kb.py search --no-raw`. The
  orchestrator compares, adds missed facts from the cited raw section to the right
  concept, and fixes `paths`. One round.
- `kb.py eval-search [-k 5]` is a deterministic retrieval check: recall@k and MRR of
  `kb.py search` over all probes (hit = an expected path in the top k). The result
  goes into the log entry.
- `evals/` is versioned. Probes are derived from `raw/` like `knowledge/` is and are
  regenerated when a source changes.

## Consequences

- Each ingest costs one more small subagent per source and leaves a regression set
  that grows with the graph, for both content and search quality.
- Probes come from the extractor, so they can share its blind spots; the grader is
  independent of it, and the probes target fact types that tend to get lost.
