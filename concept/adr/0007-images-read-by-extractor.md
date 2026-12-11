# ADR-0007: Images in web pages are read by the extraction subagent

Status: accepted · 2026-12-10

## Context

Web pages saved by `web-transcribe` (ADR-0006) keep their images in
`raw/<name>.assets/`. Figures, diagrams and screenshots can carry information that is
not in the text. SVG charts are already covered by their `aria-label`; raster images
were not.

## Decision

- **The extraction subagent views the images itself** (multimodal Read). No OCR and no
  extra service. Image descriptions are never written into `raw/`, which stays the
  untouched input.
- **The selection is deterministic in `kb.py text`** (Pillow reads only the image
  headers). The preview image (sidecar `image`, i.e. `og:image`) and images smaller
  than 200 px in both dimensions are dropped. Of the rest, the **8 largest per source**
  (one raw file = one web page) become `[Image: raw/<name>.assets/<file>]` markers in
  place; the others become `[Image not viewed …]`.
- **Citation:** facts from an image cite the `§` link of the section the image is in,
  and are marked as coming from a figure.

## Consequences

- Extraction costs more tokens, at most 8 images per source.
- Vision can misread small chart labels, so the guide only allows clearly legible
  numbers. These facts are as unverified as every other concept.
- `kb.py` gains a Pillow dependency.
- `web-transcribe` now also protects `<img>` from readability, which dropped diagram
  wrappers with classes like `media-column`. Pages saved before this fix may lack
  images. Re-fetch them with `--force` (a one-time *changed* re-ingest).
