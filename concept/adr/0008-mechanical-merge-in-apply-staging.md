# ADR-0008: `apply-staging` merges contributions from new sources

Status: accepted · 2026-12-10

## Context

ADR-0003 left every staged change to an existing concept for the orchestrator to merge
by hand. In practice almost all of them are the same case: a source that is new to the
concept stages a section of new facts (extraction guide, step 4). Merging those by hand
cost orchestrator context and broke the frontmatter once (an unquoted `description`
with `: ` was invalid YAML).

## Decision

- `kb.py apply-staging` merges a staged file into its existing target when **every**
  source in the staged file is new to the target: the `sources` entries are appended,
  `tags` unioned, `generated` taken from the staged file, all other keys kept, the
  staged body inserted before the target's footnote definitions and its footnote
  definitions appended. Strings are written as quoted YAML, and the result must
  re-parse to the intended mapping (otherwise the frontmatter is re-dumped).
- It never changes `description`. When the staged one differs it is returned as
  `staged_description`, and the orchestrator decides whether to rewrite the target's.
- Everything else (a re-ingested source already cited by the target, a type mismatch,
  invalid frontmatter) stays a `conflict` for the orchestrator, as before.

## Consequences

- The orchestrator only reviews merged concepts (description, contradictions between
  sources) instead of rewriting them. New facts land as an attributed section per
  source rather than woven into the existing text.
- The serial-merge contract of ADR-0003 is unchanged.
