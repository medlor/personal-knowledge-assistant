---
name: raw-to-knowledge-base
description: >
  Ingest everything in the raw/ folder of each knowledge domain that is not yet (or no longer correctly) represented in
  the OKF knowledge graph in knowledge/. It finds pending raw files, starts one
  extraction subagent per file in parallel, merges shared concepts, then regenerates
  the indexes and validates the graph. Use it when the user asks to ingest, update,
  sync or rebuild the knowledge base / knowledge graph / wiki, or after new files
  have landed in raw/ (for example from yt-transcribe or web-transcribe).
---

# raw-to-knowledge-base

Orchestrates `raw/` → `knowledge/`. The design and its rationale are in `concept/`
(read `concept/design.md` if anything here is unclear). The deterministic steps use
`scripts/kb.py`, and the extraction steps use subagents.

Each domain in `domains/` is an independent knowledge base (ADR-0016). Paths below such as
`knowledge/` are inside `domains/<domain>/`. The `kb.py` commands cover all domains and
report under `domains.<name>`; add `--domain <name>` to limit them. Files of several domains
can be extracted in parallel, but a concept never mixes or links domains.

## 1. Find pending inputs

```bash
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py status
```

`pending` = `new` (no Source concept points at the file) + `changed` (the sha256
differs from the one stored in the Source concept). Ingest state is **derived from
the graph**. There is no manifest. If `pending` is empty, report that and stop.
Mention any `missing_raw` entries: they are concepts whose raw file is not present
on this machine. `raw/<name>.assets/` folders (web-page images) are not inputs and never
show up here.

**First ingest of a domain:** read the first sources before extracting, and derive the extra
types and hints in `domain.md` from what they contain (agree on scope with the user if it
still says TODO). With an empty graph, parallel extractors can't see each other's slugs: give
all of them one list of shared slugs, and have them write those concepts as self-contained
`## <aspect> (<speaker>, <channel>)` sections so that `apply-staging` can merge them.

**Full rebuild:** only when the user asks explicitly. Delete everything in
`knowledge/` except `log.md`. Every raw file then becomes `new`.

## 2. Extract, one subagent per pending file, in parallel

Launch all subagents in a single message (Agent tool, `general-purpose`, `model: opus`).
Always run subagents on Opus, never on Fable, whatever model the session uses.
Give each one this prompt, with the placeholders filled from the status entry:

> Follow `.agent/skills/raw-to-knowledge-base/references/extraction-guide.md` exactly.
> domain: `<domain>` · domain definition: `domains/<domain>/domain.md`
> raw file: `<file>` · metadata sidecar: `<metadata or "none">` · sha256: `<sha256>`
> Source concept to write: `<source_concept>` · staging dir: `domains/<domain>/knowledge/.staging/<slug>/`
> generator id: `raw-to-knowledge-base/<your model id>` · now: `<UTC timestamp>`
> Reply with the list of files you wrote and a 3-line summary.

Subagents only *write* their own Source concept and their own staging dir. This
is the concurrency contract (see ADR-0003).

For a **changed** file, add to the prompt: "This source was ingested before. Rewrite
the Source concept, and stage only concepts whose content from this source changed."

## 3. Merge (orchestrator only, sequentially)

```bash
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py apply-staging
```

It reports three lists:

- `moved`: concepts staged under a new slug, moved into the bundle.
- `merged`: contributions to existing concepts from sources new to them, merged
  mechanically (see ADR-0008): `sources` appended, `tags` unioned, `generated` updated,
  the staged section inserted before the footnote definitions. **Review each one:**
  if it has a `staged_description`, update the target's `description` when the new
  source changes what the concept is about (one sentence covering all sources,
  wrapped in double quotes if it contains `: `). If the new section contradicts
  existing text, say so in the new section and attribute both claims.
- `conflicts`: everything else (mainly a changed source re-ingested into a concept
  that already cites it). Merge the staged file into the target **yourself** and then
  delete the staged file:

- Keep every existing frontmatter key, including unknown `x-` keys. Add the new
  `sources` entries, deduplicated by `id`. Union the `tags`.
- Integrate new facts into the body with their footnotes and timestamp/section links.
  Don't delete facts from other sources. If sources contradict each other, state
  both and attribute each one.
- Set `generated` to `{by: <generator id>, at: <now>}`.
- For a changed source, replace its old facts rather than appending duplicates.

Run `uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py apply-staging` again until it reports no conflicts. `knowledge/.staging/` is
then gone.

## 4. Index, log, validate

```bash
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py index
uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py validate
```

Add an entry to the top of the domain's `knowledge/log.md` (OKF §9 format: date headings, newest
first, e.g. `* **Ingest**: [Title](sources/<slug>.md) - N concepts created, M updated`).
Fix every `errors` item from `validate` and re-run it. Fix warnings when it's cheap.

## 5. Check for dropped facts

Run this for every source ingested in this run ([ADR-0011](../../../concept/adr/0011-probe-questions-for-dropped-facts.md)).
The extractors wrote 5–8 probe questions with answers to `evals/probes/<slug>.json`.

1. Start one grader subagent per source, all in parallel (Agent tool, `general-purpose`, `model: opus`),
   with **only the questions**, never the answers:

   > Answer these questions using only `domains/<domain>/knowledge/`. Start each one with
   > `uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py search --domain <domain> --no-raw "<question>"`,
   > then read the concepts and follow their links. Do not read `raw/` or `evals/`.
   > For each question reply with a one- or two-sentence answer and the concept paths
   > it came from, or `NOT FOUND`. Reply as a JSON list `[{"q", "answer", "paths"}]`.
   > Questions: <the `q` values>

2. Compare each answer with the probe's `a`: *covered*, *partial*, *missing* or
   *wrong*. For every partial, missing or wrong one, open the raw section in its
   `cite`, add the fact with footnote and deep link to the concept that should hold it
   (or the Source concept's Key points), and fix the probe's `paths`. Do one round
   only; record anything you could not fix in the log entry.
3. Re-run `kb.py index` and `kb.py validate` if you edited concepts, then
   `kb.py eval-search` and note `recall_at_k` in the log entry
   (e.g. `probes 7/8 covered, search recall@5 0.94`).

## 6. Render the HTML site

```bash
uv run .agent/skills/knowledge-to-html/scripts/build_site.py
```

It rebuilds the `site/` of every domain from the final concepts (knowledge-to-html skill,
[ADR-0013](../../../concept/adr/0013-static-html-site-with-browser-bm25.md)). If it
fails, report it; the ingest is still done.

## 7. Notify

Once `validate` has no errors, run the `summary-to-telegram` skill:

```bash
uv run .agent/skills/summary-to-telegram/scripts/send_summaries.py
```

It sends every Source not sent before. If it fails (for example no `.env`), report
the failure. The ingest is still done, and the Sources are sent on the next run.

## 8. Report

Per domain, report the sources ingested, the concepts created and updated, the validation result,
the probe result (covered/fixed per source, search recall), whether the site was rebuilt, the Telegram result, and
anything skipped or failed.

**Backfill probes** for sources ingested before probes existed: give one subagent per
Source (`model: opus`) the extraction prompt plus "Write only the probe file (extraction guide,
"Probe questions"); fill `paths` from the existing concepts", then run step 5.
