# Name translation contract — deterministic gates + LLM judgment

The Name rule has two different jobs. Do not confuse them:

1. **Deterministic gates** check what code can check: ASCII/script, allowed
   characters, suffix, tool-count/harness stripping, gateway prefix, evidence
   completeness, and duplicate names.
2. **LLM judgment** decides what the English name should be. A word list cannot
   translate a name, and a language detector cannot prove that a translation is
   correct. The researcher and the independent reviewer must do this explicitly.

## Required evidence on every live/gated row

`rows.json` carries these fields in addition to the five contract columns. They
are internal evidence; they are NOT written into the final CSV.

```json
{
  "name": "Vehicle Lookup MCP",
  "name_source_title": "Consulta de Veículos",
  "name_source_language": "Portuguese",
  "name_english_rendering": "Vehicle Lookup MCP",
  "name_brand_tokens": []
}
```

Field meanings:

- `name_source_title` — the title exactly as found on the vendor page/registry.
  This is evidence, never automatically the output.
- `name_source_language` — the language of that title (`English`, `Portuguese`,
  `Spanish`, `German`, …). Do not write `English` just because the final name is
  English; describe the source.
- `name_english_rendering` — the English name AFTER suffix/tool-count/ASCII
  normalization. The final `name` must match this value.
- `name_brand_tokens` — the brand/acronym tokens kept verbatim, as a list. Use
  `[]` when none. This is the evidence that separates a brand from an
  untranslated descriptor.
- `name_creator` — required for a Community generic-platform deployment when
  the creator/maintainer is known. The final name must carry `by <Creator>` or
  the documented creator parenthetical.
- `name_deployment_prefix` — required when such a Community deployment has no
  identifiable creator. Use the hosting provider/registry prefix, for example
  `Vercel` → `Vercel Jiggicons MCP`.

`render_batch.py` and `self_audit.py` fail when:

- any of these fields is missing on a live/gated row;
- `name` or `name_english_rendering` contains non-ASCII characters;
- the source language is non-English and the final name equals the source title
  UNLESS the whole title is a recorded brand token (e.g. `Mercado Livre`);
- the final name does not match the recorded English rendering;
- `name_brand_tokens` is missing for a non-English source.

These checks do not prove the translation is good. They prove that a translation
was actually produced and recorded.

## Researcher translation pass

Run this as a separate, small pass (10–15 names), not as an afterthought at the
end of a 35-row research context:

1. Read the source title and identify its language.
2. Split the title into **brand/acronym tokens** and **descriptors**.
3. Keep only the brand/acronym tokens verbatim. Translate every descriptor,
   including connectors (`e`/`y` → `and`).
4. Drop foreign-language expansion parentheticals. If the expansion is needed,
   translate it into an English qualifier.
5. Apply the normal Name normalization: drop `Server`, strip tool counts and
   harness clauses, apply the gateway prefix, append ` MCP`.
6. Record all four evidence fields above.

**Precedence rule:** the English rendering outranks vendor-verbatim spelling.
The vendor page is the authority for the product identity and brand tokens; it
is not permission to ship a non-English descriptor.

## Independent reviewer pass

The reviewer must not inherit the researcher's conclusion. For every row, return
a structured verdict:

```json
{
  "endpoint_url": "...",
  "name_language": "English|Portuguese|Spanish|...",
  "name_translation_verdict": "Verified|Wrong|Human Review",
  "name_english_rendering": "...",
  "name_brand_tokens": ["..."],
  "name_evidence_url": "...",
  "name_registry_sources": ["https://agentatlas.dev/...", "https://glama.ai/..."],
  "name_registry_verdict": "Confirmed"
}
```

Rules:

- `name_language` describes the FINAL name. Any non-English descriptor is
  `Wrong`, even if the vendor page uses it.
- A brand/acronym exception is valid only when the token is listed in
  `name_brand_tokens` and is actually a brand/acronym on the cited page.
- If the final name equals a non-English source title, the verdict is `Wrong`.
- If the source cannot be re-fetched, the verdict is `Human Review`, never
  `Verified`.
- The reviewer must state the source URL it actually fetched. The five-column
  CSV does not carry evidence; do not invent a citation.
- Save the verdicts as JSON and pass them to
  `validate.py --name-verdicts reviewer.json`. The validator then fails any row
  with no verdict, a non-English language, a verdict other than `Verified`, or
  no evidence URL. A special-character name also fails without endpoint-mapped
  `name_registry_sources` and `name_registry_verdict: Confirmed`.

## Duplicate rule

Names are unique per report. Two endpoints resolving to the same normalized name
are resolved per the consolidated duplicate procedure (2026-12-13):

- same product -> keep ONLY the updated, vendor-documented endpoint as one row
  (alias recorded in review); no disambiguation, no two rows;
- region/capability/utility mounts -> retained with qualified names;
- genuinely distinct products sharing one name -> user decision.

An unresolved same-name pair is a render/validation defect. It is not a warning
that can be shipped in the final report.

## Model roles

Use different model families for research and review so the reviewer does not
inherit the researcher's blind spots. From the open-weight models configured in
this environment:

- Research: `fireworks/kimi-k3p1-pro` (preferred) or `fireworks/glm-5p3`.
- Independent review: `netskope/serverless/deepseek-v4p1-flash-1017`, or
  `fireworks/glm-5p3` when research used Kimi.
- Cheap triage only: `netskope/serverless/qwen3-6-35b-a3b`. Do not use a small
  model as the sole BLOCKER reviewer for names.

Model choice does not replace the gates above. The gates are what stop a bad
name from being written; the reviewer is what judges whether the English
rendering is correct.
