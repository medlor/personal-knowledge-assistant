# ADR-0001: raw/ is the source of truth, knowledge/ is derived

Status: accepted · 2026-12-09 · `knowledge/` amended by [ADR-0012](0012-knowledge-data-outside-git.md)

## Context

Knowledge comes from many sources, and the way we extract it will improve over time.
Every extracted fact must be traceable to its input.

## Decision

- All inputs are stored unmodified in a flat `raw/` folder, together with their
  metadata: YAML frontmatter for text files, a `<file>.json` sidecar for binaries.
  The metadata always includes the origin URI.
- `knowledge/` is fully derived from `raw/` and can be deleted and rebuilt at any time.
- `raw/` is **gitignored** and stays local. `knowledge/` and `concept/` are in git.

## Consequences

- We can re-extract with better prompts or models at any time without losing anything.
- Risk accepted for now: on another clone, `x-pka-raw` references dangle and a rebuild
  is impossible. Mitigations: every Source concept also records the original URI
  (`resource`), so inputs can be re-fetched. Back up or sync `raw/` outside git if it
  matters. Revisit (Git LFS, a separate store, committing text inputs) once raw/ holds
  irreplaceable material.
