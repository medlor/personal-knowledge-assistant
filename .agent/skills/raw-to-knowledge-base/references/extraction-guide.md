# Extraction guide (for one subagent, one raw file)

You turn ONE raw file into OKF v0.3 concepts. You are one of several agents working
in parallel, so the write rules below are strict.

All `knowledge/`, `raw/` and `evals/` paths in this guide are inside your domain,
`domains/<domain>/`. Ignore the other domains.

## Write rules

- You MAY write: the Source concept path you were given, files under your staging
  dir `knowledge/.staging/<slug>/`, and the probe file `evals/probes/<source slug>.json`.
- You MUST NOT write or edit anything else. You MAY read anything under `knowledge/`.
- Never modify `raw/`.

## Steps

1. Read `domain.md`: the domain's scope, its extra types and its extraction hints. The hints
   add to this guide. Then read the raw file completely, and its `.json` sidecar if one is given (that holds the
   metadata for binary and HTML files). **HTML pages** (from web-transcribe): don't read
   the HTML. Read the text view instead:
   `uv run .agent/skills/raw-to-knowledge-base/scripts/kb.py text <raw file>`.
   `[Figure: …]` lines are the chart descriptions; treat them as content.
   **Images:** open every `[Image: <path>]` file with your Read tool (at most 8 per source
   are listed; `kb.py text` already dropped the preview image and decorative ones). Treat
   what an image shows as content of the section it sits in and cite that section's `§`
   link. Mark such facts as coming from a figure, e.g. "a diagram in the post shows …".
   Copy numbers or text only when clearly legible, never guess. Images that only repeat
   the surrounding text, or show nothing informative (photos, decoration), add nothing.
   Ignore `[Image not viewed …]` and `[Image not downloaded …]` markers, except that if
   either one appears, you add one line to the Source concept's Summary saying how many
   images were not analyzed.
2. Read `knowledge/index.md` and the `index.md` of each type directory to learn the
   existing slugs. **Reuse an existing slug** when your concept is the same thing,
   e.g. `people/jane-doe`. Don't create `people/jane-doe-acme`.
3. Write the Source concept.
4. Write atomic concepts into staging: `knowledge/.staging/<slug>/<type-dir>/<concept-slug>.md`.
   - If the concept **doesn't exist yet**, stage a complete concept.
   - If it **exists**, stage only your contribution: the frontmatter (`type`, `title`,
     `description`, `sources` with your entry, `generated`) plus a body containing only
     the new facts from your source, as one `## <aspect> (<author>, <site or channel>)`
     section plus your footnote definition. `kb.py apply-staging` appends it to the
     concept as is, so it must read on its own. Your `description` is only a
     suggestion for the orchestrator.
5. Write the probe file (see "Probe questions" below).
6. Reply with the files written and a 3-line summary.

## Probe questions

`evals/probes/<source slug>.json` (overwrite it for a changed source) holds 5–8
questions that a reader of the raw source could answer and that the knowledge base must
answer too. They detect facts that extraction dropped (ADR-0011), so pick the facts
most likely to get lost: specific numbers, names, who said what, definitions,
conditions and exceptions, plus one question that combines two sections. Ask them the
way a user would, in your own words rather than the source's phrasing. Answer each from
the raw source only.

```json
{
  "source": "knowledge/sources/<source slug>.md",
  "raw_sha256": "<sha256>",
  "generated": {"by": "<generator id>", "at": "<now>"},
  "probes": [
    {"q": "<question>", "a": "<short answer, as the source says it>",
     "cite": "<timestamp or § deep link>",
     "paths": ["knowledge/<type-dir>/<slug>.md"]}
  ]
}
```

`source` and `paths` are relative to `domains/<domain>/`. `paths` lists the final bundle paths (not staging paths) of the concepts that state
the answer, the Source concept included if it does. Leave it empty when no concept
states it, which is a dropped fact; prefer adding the fact to a concept instead.

## Types (core set, see concept/adr/0004, plus the `types` of domain.md)

| type | dir | what |
|---|---|---|
| `Source` | `sources/` | One per raw file: what the source is and what it says. |
| `Person` | `people/` | A named human. |
| `Organization` | `organizations/` | A company, team, community or YouTube channel as a brand. |
| `Tool` | `tools/` | A software product, model, library or service. |
| `Topic` | `topics/` | A subject or idea (e.g. "AI verification"). |
| `Practice` | `practices/` | An actionable rule, guideline, method or how-to. |

A type from `domain.md` goes into its `dir`. Prefer it over a core type when both fit.
Use no other types.

Only create concepts that carry real information. Skip passing mentions, sponsors and
self-promotion. 3–12 atomic concepts per source is typical.

Slugs are English lowercase kebab-case, e.g. `claude-code`, `jane-doe`, `verify-before-you-build`.

## Content rules (the important part)

- **Only what the source says.** No outside knowledge, no embellishment. If the source is
  vague, stay vague.
- **Attribute precisely.** Record *who* said or did something in the source. A YouTuber
  summarizing someone else's talk is not the originator of the ideas. Write: "According
  to Jane Doe (as presented by channel X) …". Never attribute something to an
  organization or person that the source doesn't name.
- **Numbers and quotes belong to the exact speaker** named next to them in the source. Read
  the surrounding sentences: "The 70% there is another engineer named X" means the figure is X's.
  If the source contradicts itself (e.g. its description vs. the transcript), record both versions
  and say which one comes from where.
- **No background knowledge anywhere**, including in `description`, `tags` and link text. For
  example, don't write "Anthropic's coding agent" unless the source says so.
- **Cite every claim**: a footnote `[^<source-id>]` plus a deep link when the source has
  them. For time-based sources, use an inline timestamp link copied from the raw transcript,
  e.g. `([02:57](https://www.youtube.com/watch?v=ID&t=177s))`. For web pages, use the
  `cite:` link of the section the claim is in, copied exactly from the `kb.py text`
  output, e.g. `([§ Making PR approval tunable](https://site/post#making-pr-approval-tunable))`.
  The link text must start with `§`.
- Short verbatim quotes are welcome; mark them with quotes. Auto-transcripts contain
  speech-recognition errors. Fix obvious ones (e.g. product names) only when you're
  confident, otherwise keep the wording.
- Write in **English**, whatever the source language.
- Link related concepts with plain Markdown links. Use bundle-root paths such as
  `[Jane Doe](/people/jane-doe.md)`. Never use `[[wikilinks]]`.

## Source concept template

```markdown
---
type: Source
title: "<original title>"
description: <one sentence: who, what, main point>
resource: <original URI, e.g. https://www.youtube.com/watch?v=ID>
tags: [<3-6 tags>]
generated: { by: <generator id>, at: "<now>" }
sources:
  - id: <short-source-id>          # e.g. x-ai-rules; reuse it in every concept citing this source
    resource: <original URI>
    title: "<original title>"
    author: "<channel/author as given in raw metadata>"
    last_modified: "<publication date, YYYY-MM-DD>"
x-pka-raw: { file: <raw file name, no dir>, sha256: <sha256> }
x-pka-source:                      # source-kind specific facts copied from raw metadata
  kind: youtube-transcript
  channel: "<channel>"
  channel_url: <url>
  published: "<YYYY-MM-DD>"
  duration_seconds: <n>
# for a web page (sidecar source_kind: web-page) use instead:
# x-pka-source: { kind: web-page, site: "<site_name>", author: "<author>", published: "<YYYY-MM-DD>" }
# and in sources[0]: author = <author>, last_modified = <published>
---

# Summary

<5-10 sentences>[^<short-source-id>]

# Key points

1. <point> ([mm:ss](deep link) or [§ Section](deep link))[^<short-source-id>]

# People and concepts mentioned

* [<Name>](/people/<slug>.md) - <role in this source>

[^<short-source-id>]: <channel>, "<title>", <date>
```

## Atomic concept template

```markdown
---
type: Practice
title: <Name>
description: <one sentence>
tags: [...]
generated: { by: <generator id>, at: "<now>" }
sources:
  - id: <short-source-id>
    resource: /sources/<source slug>.md
    title: "<original title>"
---

<Facts with footnotes and timestamp links. Link related concepts.>

[^<short-source-id>]: <channel>, "<title>", <date>
```
