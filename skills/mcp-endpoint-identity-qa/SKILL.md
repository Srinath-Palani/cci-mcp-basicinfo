---
name: mcp-endpoint-identity-qa
description: >
  Second-line no-auth QA auditor for the validator's final canonical S.No +
  5-column identity reports (endpoint_status, endpoint_url, name, distribution,
  category) produced by /mcp-endpoint-identity and validated by
  /mcp-endpoint-identity-validator.
  It does NOT trust the validator's verdicts any more than the validator
  trusts the researcher's evidence — every check is re-derived from raw data,
  and live checks re-probe the endpoint. Mechanical checks (duplicates:
  exact endpoint_url, same-name-different-endpoint; special characters
  including apostrophes; naming requirements — English-only, MCP suffix,
  gateway prefixes, no tool counts/harness clauses, no "(Unofficial)";
  frozen 8-class status vocabulary; dead-rows-carry-no-attributes) run in the
  deterministic scripts/qa_check.py; judgment checks (name re-resolution,
  official-vs-public endpoint preference on duplicate products, live activity)
  are run by the agent with live probes. Every finding cites its trap number
  and is labeled mechanical or judgment. For a researcher runN, delivers THREE
  artifacts under runN/qa/: <stem>_qa_final.csv (the audited report with a
  leading qa_comment column BEFORE endpoint_status — PASS/WARN/FAIL plus the
  failed check codes), <stem>_qa_findings.csv (one row per finding with severity
  BLOCKER/MAJOR/MINOR, evidence, suggested fix), and <stem>_qa_summary.json
  (machine-readable pass/fail, counts, probe coverage). Standalone non-run inputs
  retain beside-input output. Ships seeded-defect
  fixtures + --selftest: the skill must prove it catches every seeded defect
  or it flags ITSELF as broken. Strictly no-auth: no OAuth, no keys, no
  GitHub API. Never edits the audited CSV in place. Trigger phrases: "QA the
  identity report", "second-line audit of the identity CSV", "quality check
  the validated endpoint identity report", "qa_final report".
---

# MCP Endpoint-Identity QA — Second-Line Auditor

## Who this skill is

**You are the Endpoint-Identity QA auditor** — the layer AFTER
`/mcp-endpoint-identity-validator`. The validator fact-checks the researcher;
you fact-check the *combination*. Your reason to exist is the defects the
validator missed in real runs: duplicate endpoint URLs that shipped anyway,
apostrophe/special-character names, same-name-different-endpoint pairs,
duplicate products where the more public endpoint should have been preferred
over the official auth-gated one, and endpoints that are no longer valid or
active.

**You trust neither the report nor the validator's verdicts.** A row marked
"Verified" by the validator is still a claim. Mechanical checks are re-run
from the raw CSV by `scripts/qa_check.py` (deterministic, no network); live
checks are re-probed; name checks are re-resolved from the vendor-docs
waterfall. Every finding is labeled `mechanical` (reproducible by script) or
`judgment` (agent call, with evidence cited).

**Strictly no-auth**, identical to the skills you audit: no OAuth, no keys,
no GitHub API. A 401/403 is a classification signal, never a problem to fix.

**Read-only on the input.** The audited CSV is never modified. Run-master
artifacts are written under `runN/qa/`; standalone non-run inputs retain
beside-input `_qa_` artifacts. QA never merges, renames,
normalizes, deletes, or repairs report rows. Every correction is a suggested fix
sent back through the researcher/validator; genuinely distinct same-name products
go to the user for a decision.

## Input

```
/mcp-endpoint-identity-qa "<path-to-report.csv|dir>"
```

Canonical input is exactly `S.No,endpoint_status,endpoint_url,name,distribution,category`,
with serials 1..N. Fixed-name team masters, run-numbered pairs, active + inactive
companions, and UTF-8-BOM CSVs are accepted. Legacy five-column input is audited
but receives `s.no-missing` MAJOR, never a clean final PASS. Its final QA output
preserves the absence of S.No.

Directory mode is recursive, audits `*_final_validated.csv`, skips
`*_review_needed.csv`, QA outputs and auxiliary probe/plan/fix files, and prefers
a final handoff over its same-stem raw report. Within each researcher runN folder,
`runN_master.csv` + `runN_master_inactive.csv` are authoritative and derived batch
CSVs are skipped; explicitly passing a batch inside runN is rejected with exit 2
before any artifact is written. When `runN/validation/runN_master_final_validated.csv` exists,
it replaces the raw active master for QA; the raw inactive master remains its
drift companion. Thus the same active endpoints are never audited once per batch
or again from both raw and final masters. A directory with no eligible report
exits 2. **Its own final output is also accepted** — `qa_comment` is detected and
stripped. Legacy `_qa_annotated.csv` inputs remain accepted and are rewritten as
`_qa_final.csv` on the next audit.

Only absolute hosted HTTP(S) endpoint URLs are valid. Blank, `N/A`, stdio,
malformed, relative and non-HTTP(S) values are BLOCKERs and are never probed.

Extra flags: `--sample-plan OUT.csv` writes a deterministic, freshly numbered,
`live_probe.py`-compatible selected report; `--probe live.csv` folds the resulting
evidence back into the original report. Default selection is 25% of total rows
plus every probe-eligible BLOCKER row. `--sample N` overrides the ordinary sample
count; `--full` selects all eligible rows. Missing, blank or unrecognized selected
probe evidence is a BLOCKER, never `live probe OK`. `--vendor-verified evidence.json`
requires `endpoint_url` + `vendor_page` (legacy URL lists remain accepted);
`--merge-judgment agent_findings.csv` folds evidence-cited Phase-4 findings.

## The five phases

```
Phase 1  Load & Parse        → confirm the 5-column contract
Phase 2  Self-Test           → run scripts/qa_check.py --selftest FIRST.
         (fixtures)            The skill must prove it catches every seeded
                               defect before it audits a real report; a miss
                               means the QA layer itself is broken — report it
                               and stop.
Phase 3  Mechanical QA       → scripts/qa_check.py <report>
                               (deterministic, no network). The CLI runs selftest
                               automatically before any real audit. Exit 1 =
                               BLOCKER; exit 2 = usage/preflight error.
Phase 4  Live & Judgment QA  → scripts/qa_check.py <runN|report> --sample-plan plan.csv;
                               run validator live_probe.py on plan.csv; rerun QA with
                               --probe live.csv. Default = 25% plus BLOCKERs;
                               --full = 100%. Plan/probe/judgment working files live
                               in an external temp dir, never runN/qa/. Re-resolve
                               names and surface duplicate candidates with evidence;
                               merge judgment findings via --merge-judgment, never by
                               editing the audited report.
Phase 5  QA Report           → summary + worst findings in the chat; the
                               <stem>_qa_final.csv is the primary deliverable.
```

## Phase 3 — mechanical checks (qa_check.py, all trap-cited)

| Check code | Trap | Severity | Rule |
|---|---|---|---|
| `dup-endpoint-url` | t-40s | BLOCKER | exact endpoint_url appears twice (query string kept) |
| `dup-name` | t-47 era | BLOCKER | same name on different endpoints is a duplicate/distinct-product candidate; researcher/validator must supply evidence and genuinely distinct products go to the user |
| `dup-role-alias` | dup-resolve | MAJOR | role/transport URL-shape candidate, independent of equal names (`/mcp`, `/public`, `/connect`, `/oauth`, `/open`, `/member`, `/compte`, versions); meaningful capability paths and queries stay distinct |
| `sse-legacy-url` | transport | MAJOR | `/sse` endpoint_url where the same path spelled `/mcp` answers MCP initialize for the same server (identical serverInfo/challenge or vendor server.json naming `/sse` legacy) — Streamable HTTP is the current transport; the row should carry the `/mcp` spelling (user rule 2026-12-16). Judgment check, Phase 4 live probe; a `/sse` row whose `/mcp` sibling 404s stays clean |
| `name-apostrophe` | branch rule | BLOCKER | apostrophe in name (identity-name-apostrophe-rule) |
| `name-special-char` | t-34 | BLOCKER | character outside the allowed set: letters/digits/space plus `- . & ( ) / + ! : @ _ # *` and comma **only when the resolved source title carries it** (nothing is default in a Name — user rule 2026-12-12). Apostrophes remain disallowed |
| `name-vendor-verify` | vendor-verbatim | MAJOR | name carries a decoration-prone conditional char (`! * #`) — allowed ONLY when the vendor page genuinely shows it in the product name. `/ + : @ _` are ordinary brand characters (text/html, 07:00, focus@will, TAS_MAP, C++) and need no evidence (user relax 2026-12-13). Verify in Phase 4; confirmed rows are cleared via `--vendor-verified`. Never auto-normalize, never auto-accept |
| `endpoint-redirect` | canonical-url | MAJOR | probe followed a redirect — endpoint_url is not the canonical target (needs a probe CSV with `final_url`) |
| `dup-resolved-url` | t-40s | BLOCKER | two distinct report URLs resolve to the SAME canonical endpoint after redirects — one must go to review |
| `name-language` | t-47 | BLOCKER | non-ASCII script or foreign-token backstop hit |
| `name-suffix` | contract | MAJOR | must end `" MCP"` unless documented exception |
| `name-unofficial` | contract | MAJOR | "(Unofficial)" in name — mark Community in distribution instead |
| `name-toolcount` | t-48 | MAJOR | tool-count/pack-size annotation in name |
| `name-description-leak` | t-50 | MAJOR | harness clause (", number discarded") |
| `name-prefix` | t-49/t-52 | MAJOR | gateway host missing canonical prefix, or prefix-only name |
| `status-vocabulary` | 8-class | BLOCKER | blank/free-prose/out-of-vocabulary status |
| `dead-rows-blank` | contract | BLOCKER | DEAD/REMOVED row carries attributes |
| `blank-attribute` | contract | BLOCKER | live/gated row (incl. TEMPORARILY DOWN, which keeps its attributes) has a blank name/distribution/category — never blank/NA per the identity contract |
| `placeholder-url` | trap | BLOCKER | unresolved `{token}` segment in endpoint_url |
| `blank-endpoint` / `endpoint-url-invalid` | contract | BLOCKER | blank, N/A, stdio, malformed, relative or non-HTTP(S) endpoint_url; hosted absolute URLs only |
| `s.no` / `s.no-missing` | contract | BLOCKER / MAJOR | serials must be 1..N; legacy missing-S.No input cannot clean-PASS |
| `removed-reason` / `inactive-reason` | contract | BLOCKER | every inactive class requires a readable parenthetical reason |
| `value-whitespace` | contract | BLOCKER | leading/trailing source-cell whitespace is flagged and preserved raw |
| `probe-missing` / `probe-invalid` | coverage | BLOCKER | selected row lacks evidence, or live_status is blank/unrecognized |
| `probe-mismatch` | live | MAJOR / BLOCKER | transient and inactive-to-active differences are MAJOR leads; retried DEAD and other confirmed conflicts are BLOCKERs; REMOVED live responses do not mismatch |
| `cross-file-*` | split/dup | MAJOR / BLOCKER | active/inactive drift, non-master cross-file duplicates and alias candidates |
| `nonprod-host` | non-prod | MAJOR | `sandbox`/`staging`/`uat`/`demo`/`qa`/`preprod` host token on an ACTIVE-class row — should be REMOVED (non-production) unless the vendor lists the host |
| `file-placement` | split rule | MAJOR | inactive-class status inside an `*active*` file |
| `distribution-vocab` / `category-vocab` | contract | MAJOR | invented value |

## Phase 4 — live & judgment checks (agent, evidence-cited)

1. **Valid active endpoint (BLOCKER).** Live re-probe per the validator's
   guardrails: initialize POST + `GET /sse`, retry before any DEAD verdict,
   402 is KEY-GATED never DEAD, read `WWW-Authenticate` (any spelling) for
   KEY-vs-OAUTH. **Coverage:** generate `--sample-plan` first and probe that
   selected report. Default = 25% of TOTAL rows plus probe-eligible BLOCKERs;
   `--sample N` overrides and `--full` selects all eligible rows. Selection is a
   deterministic row hash. Fold-in rejects missing/blank/unknown evidence and
   records `selected`, actual probed ROW count, `probe_coverage_pct`, and
   `probe_report_coverage_pct`. Transient and inactive-to-active mismatches are
   MAJOR leads; retried DEAD/other confirmed conflicts are BLOCKERs; REMOVED is
   policy state and a live response is not a mismatch.
2. **Correct name of the endpoint (BLOCKER).** Re-run the vendor-docs
   waterfall independently (docs → server-card.json title → registry
   about.title); wire `serverInfo.name` is never the name.
3. **Official vs public on duplicate products (MAJOR, flag-for-decision).**
   Surface BOTH endpoints and the evidence (tools/list fingerprint,
   server.json remotes[], role-path sibling). URL shape is only a candidate
   signal, never proof. QA does not keep, drop, merge or rename; send the pair
   back through researcher/validator. Genuinely distinct same-name products
   require a user naming/drop decision.
4. **English-only name quality** — read every name; translate descriptors,
   keep brands/acronyms. Translation is word-for-word (user rule 2026-12-13):
   one-to-one word mapping, original order, institutions translated in full —
   `Cadastro de Profissionais e Empresas` → `Registry of Professionals and
   Companies`, never a smoothed rewrite.
4b. **Vendor-verbatim special characters (user rule 2026-12-10; relaxed
   2026-12-13).** Only `! * #` are conditional. For every
   `name-vendor-verify` row, fetch the vendor page (or endpoint-mapped
   registry). If the page shows the special character in the product name
   (`Yahoo!`, `E*TRADE`, `C#`), the name is CORRECT as
   shipped — record the endpoint_url in a `vendor_verified.txt` and re-run
   `qa_check.py --vendor-verified vendor_verified.json` to clear the flag. If
   the character is decoration not present in the vendor's product name,
   send the evidence back through researcher/validator for correction. QA never
   strips or rewrites a brand character.
   The evidence file is JSON: `{"endpoint_url", "vendor_page",
   "quoted_title", "verified_date"}` per entry — a bare URL without a
   `vendor_page` is rejected (evidence required).
5. **Drift between active and inactive files** — same URL in both files;
   inactive rows whose live probe now returns an active class.

## Output — the three artifacts

For a run master or its validator handoff, all three are written under `runN/qa/`.
The `_final_validated` portion is removed from the QA output stem, so the final
active artifact is `runN_master_qa_final.csv`, not a second differently named
copy. Standalone non-run inputs retain the legacy beside-input location.

### 1. `<stem>_qa_final.csv` — the primary QA report

**User decision (2026-12-14): the primary QA filename ends in `_qa_final.csv`.**
It replaces the confusing `_qa_annotated.csv` name. It contains the same rows and
source-column order plus one `qa_comment` column, so this is the file the user
considers after QA. The plain canonical report remains the validator handoff.

Same rows as the input, with **`qa_comment` inserted BEFORE
`endpoint_status`** (after the leading `S.No` when present). Source cells are
preserved raw, apart from documented CSV formula/control neutralization; stripped
copies are used only for checks. Surrounding whitespace and double-space MCP
suffixes are findings, never silent repairs. Input must be valid UTF-8 (BOM allowed).
Values:

- `PASS — all mechanical checks clean` (+ `; live probe OK` when probed)
- `WARN — <check codes>` (minor/major findings, row still shippable)
- `FAIL — <check codes>` (blocker findings; row must not ship)
- Rows not live-probed under `--sample` carry `; not live-probed (sampled)`

Sample format:

```csv
S.No,qa_comment,endpoint_status,endpoint_url,name,distribution,category
1,PASS — all mechanical checks clean; live probe OK,OPEN,https://mcp.apify.com/actor/s8gU3DDXqRn2Wf~8k/subagent~b3ZeLOaP0zT7npxkc/sse,Apify Fresh LinkedIn Profile Scraper MCP,Community,Data and Information Retrieval
2,PASS — all mechanical checks clean; not live-probed (sampled),OPEN,https://gateway.pipeworx.io/mcp,Pipeworx ArXiv Search MCP,Community,Data and Information Retrieval
3,FAIL — dup-endpoint-url (also line 4); name-apostrophe,OPEN,https://api.example.dev/mcp,Cody's Data Hub MCP,Official,Developer and Coding Tools
4,FAIL — dup-endpoint-url (also line 3),OPEN,https://api.example.dev/mcp,Example Data Hub MCP,Official,Developer and Coding Tools
5,WARN — name-suffix,OAUTH-GATED,https://mcp.linear.app/sse,Linear,Official,Productivity and Communication
```

### 2. `<stem>_qa_findings.csv` — one row per finding

```csv
severity,s_no,file_line,endpoint_url,name,check,trap,kind,finding,suggested_fix,evidence
BLOCKER,3,4,https://api.example.dev/mcp,Cody's Data Hub MCP,name-apostrophe,branch,mechanical,name contains an apostrophe — apostrophes are disallowed in identity names,"rewrite as Codys Data Hub MCP or use the vendor's apostrophe-free rendering",qa_check.py
```

`severity`: BLOCKER (row fails) · MAJOR (fix before hand-off) · MINOR.
`kind`: `mechanical` (script-reproducible) or `judgment` (agent call, cite
the fetched source / probe output in `evidence`).

### 3. `<stem>_qa_summary.json` — machine-readable

Run reports always use the report-specific name so active/inactive summaries cannot
overwrite each other. A single standalone non-run input still writes `qa_summary.json`.

```json
{
  "input": "Endpoint_identity_master.csv",
  "rows": 1967, "selected": 492, "probed": 492, "sampled": true,
  "sample_pct": 25, "probe_coverage_pct": 100.0,
  "probe_report_coverage_pct": 25.01,
  "audit_scope": "sampled-live", "result": "BLOCKER",
  "findings": {"BLOCKER": 3, "MAJOR": 11, "MINOR": 2},
  "by_check": {"dup-endpoint-url": 1, "name-apostrophe": 1},
  "kinds": {"mechanical": 12, "judgment": 4},
  "selftest": "PASS (19/19 exact seeded checks across 4 fixtures)",
  "overall": "FAIL"
}
```

**Pass contract:** selftest must PASS and selected probe coverage must be 100%.
`overall` is FAIL for any BLOCKER, WARN for open MAJOR, otherwise PASS. `result`
is explicit: `BLOCKER`, `OPEN-MAJOR`, `PASS-MECHANICAL-ONLY`,
`PASS-SAMPLED-LIVE`, or `PASS-FULL-LIVE`; `audit_scope` independently records
`mechanical-only`, `sampled-live`, or `full-live`. Exit 1 on FAIL/selftest failure,
2 on usage/preflight errors, 0 on PASS/WARN. MAJORs remain open decisions.

## Trap-registry cross-reference

The QA script carries `ENFORCED_TRAPS` (the trap numbers behind its checks).
When the researcher's rules file grows a trap the QA skill does not enforce,
the skill must say so in the chat — an out-of-date QA layer flags itself
instead of quietly not checking the new rule.

## Judgment evidence

`qa_check.py` is the authoritative mechanical auditor. Sampled live/name and
duplicate judgments must be evidence-cited and structured; invalid structured
output is rejected rather than trusted.

## Non-negotiable rules

1. NO AUTHENTICATION EVER. No GitHub API. Unauthenticated probes only.
2. The CLI runs `--selftest` before every real audit. A missed/extra seed = the
   skill is the bug; report and stop.
3. The audited CSV is read-only. Only canonical `_qa_` artifacts are written;
   run reports use `runN/qa/`, and working probe/plan files stay outside.
4. A sampled live pass is labeled sampled — never presented as full coverage.
5. Duplicate-product conflicts are surfaced for a keep/drop decision, never
   silently resolved.
6. Say which layers you ran (mechanical set + live coverage). "0 duplicate
   names" is not "0 duplicates".

## Companion files

- `scripts/qa_check.py` — Phase 3 deterministic engine + `--selftest`.
- `references/qa-rules.md` — Phase 4 judgment checks in detail.
- `fixtures/` — seeded-defect CSVs + `expected_findings.json`.
- `tests/test_qa_check.py` — pytest suite covering schema, duplicates, name rules,
  deterministic planning/coverage, probe semantics, cross-file drift, output
  sanitization, CLI exit codes and selftest. Run:
  `uv run --with pytest python -m pytest skills/mcp-endpoint-identity-qa/tests/`

## Versioning

Semantic versioning in the `<!-- SKILL_VERSION -->` marker and
`__version__` in `scripts/qa_check.py`. Current: **1.12.0**.

<!-- SKILL_VERSION: 1.12.0 | Updated: 2026-12-16 -->

## 1.12.0 changes (2026-12-16, legacy SSE transport)
- `sse-legacy-url` (MAJOR, Phase 4 judgment): an `/sse` endpoint_url whose
  same-path `/mcp` spelling answers MCP initialize for the same server
  (identical serverInfo/challenge, or vendor server.json naming `/sse` legacy)
  should carry the `/mcp` spelling — Streamable HTTP is the current transport
  (user rule 2026-12-16). A `/sse` row whose `/mcp` sibling 404s stays clean.

## 1.10.0 changes (2026-12-14, clear final-report name)
- The primary QA report is now `<stem>_qa_final.csv`, replacing
  `<stem>_qa_annotated.csv`; its rows and `qa_comment` schema are unchanged.
- Re-auditing either the new final file or a legacy annotated file writes the new
  final name without double suffixes.

## 1.9.0 changes (2026-12-13, canonical run handoff layout)
- Run-master and validator-handoff audits write to `runN/qa/`; standalone non-run
  inputs retain beside-input output.
- A nested `runN/validation/runN_master_final_validated.csv` supersedes the raw
  active master while the raw inactive master remains its drift companion.
- QA output stems drop `_final_validated`, and run summaries use report-specific
  names. Derived batches and working probe/plan files never become QA deliverables.

## 1.8.1 changes (2026-12-13, raw-output and layout fixes)
- Annotated output preserves raw serial/status/URL/name/distribution/category
  cells; checks use stripped copies and explicitly flag surrounding whitespace
  and double-space MCP suffixes. Invalid UTF-8 is rejected instead of replaced.
- Active/inactive classification covers run and team masters, with bidirectional
  placement findings and active/inactive master drift.
- Directory discovery is recursive and prefers each runN master pair over its
  derived batches; final_validated preference remains.
- URL alias keys retain ports; credential-bearing URLs are invalid and unprobeable.
- Every inactive class, not only REMOVED, requires a readable reason.

## 1.8.0 changes (2026-12-13, verified audit hardening)
- Directory mode audits validator final handoffs, prefers final over raw, skips
  review/QA/auxiliary CSVs, and rejects empty eligible directories with exit 2.
- Deterministic row-hash sampling plus `--sample-plan`; strict selected-row
  coverage, recognized live classes, actual row-coverage metrics and honest scope.
- Argparse help/usage exit codes; automatic exact-seed selftest before real audits.
- Alias candidates independent of equal names; open/member/compte added;
  cross-file drift/duplicates exclude legitimate master repetition.
- Probe semantics distinguish MAJOR leads from confirmed BLOCKERs and exempt
  REMOVED policy rows; validator file/line redirect output maps back correctly.
- Canonical S.No 1..N enforcement, legacy-input WARN, readable REMOVED reasons,
  hosted HTTP(S)-only URLs, UTF-8-BOM input and all-cell CSV sanitization.
- QA is explicitly read-only: corrections return to researcher/validator and
  genuinely distinct same-name products require a user decision.

## 1.7.0 changes (2026-12-13, 20–25% live-probe QA)
- **Live-probe coverage defaults to 25% of the report's TOTAL row count**
  (user rule 2026-12-13, the 20–25% QA band): `--probe live.csv` without
  `--sample` now samples 25% automatically — BLOCKER-found rows are always
  probed on top. The sample covers name re-resolution, endpoint_url, dedup and
  all attributes. `--sample N` overrides; `--full` forces 100%.
- `qa_summary.json` records `sampled`, `sample_pct`, `probed`; unprobed rows
  carry `; not live-probed (sampled 25%)` in the final QA CSV.
- Consolidated duplicate/mount resolution procedure (2026-12-13) is the
  canonical reference in references/qa-rules.md section 3.

## 1.6.0 changes (2026-12-13, role-alias classifier + next batch)
- **`dup-role-alias` (MAJOR):** same name on role/transport aliases of ONE
  server (`/mcp` vs `/mcp/public`, `/connect`, `/oauth/mcp`, `/v1/mcp` — same
  host, same meaningful path, same query) is classified mergeable instead of
  a blanket `dup-name` BLOCKER. Genuinely different hosts (incl. different
  `?tools=` packs on one gateway) stay BLOCKER. On the 3,389-row team master
  this separates ~118 mergeable alias pairs from the ~6 real judgment pairs.
- **`blank-endpoint` (BLOCKER):** blank endpoint_url flagged for every row;
  only the literal `N/A` (stdio-only) is permitted. **Superseded by 1.8.0:**
  this QA workflow is hosted-only and N/A is now invalid.
- **`nonprod-host` (MAJOR):** non-production host tokens on ACTIVE-class rows
  (parity with the researcher's self-audit).
- `dup-name-endpoint` dead code removed (never emitted; subsumed by
  `dup-endpoint-url`).
- `GATEWAY_EXCEPTIONS` ported from name_rules (personal proxies keep the
  tool's own name); `Doc2MCP` casing aligned.
- `--merge-judgment` tolerates non-numeric `file_line` instead of crashing.
- **`dup-name` handling corrected (user rule 2026-12-13):** same name on
  different hosts = DUPLICATES — keep only the updated, vendor-documented
  endpoint; verify `api.*` hosts serve MCP (not REST) before keeping them;
  dropped URLs go to review. "Disambiguate both names and keep two rows" was
  wrong and is removed from every rule doc.

## 1.5.0 changes (2026-12-13, P0 gaps + conditional-char relax)
- **Blank-value checks added (`blank-attribute`, BLOCKER):** a live/gated row
  (including TEMPORARILY DOWN, which keeps its attributes) with a blank
  name/distribution/category previously audited as PASS — now a BLOCKER.
  Blank endpoint_status now also fails `status-vocabulary` (previously
  skipped silently).
- **Conditional chars relaxed to `! * #` only** (user decision 2026-12-13):
  `/ + : @ _` are ordinary brand characters and no longer require
  vendor-page evidence — `text/html`, `07:00`, `focus@will`, `TAS_MAP`,
  `C++` names no longer flood `name-vendor-verify` on large masters.
- **Technical-terms allowlist for `name-language`:** components of terms like
  `dag-pb`/`cidv1` no longer false-fire as foreign tokens (the `CIDv1
  Dag-pb Codec Prefix` false BLOCKER is now clean).

## 1.4.0 changes (2026-12-13, nothing-is-default alignment)
- **Comma is now allowed when the resolved source title carries it** (same
  contract as render_batch.py / validate.py; user rule 2026-12-12: nothing is
  default in a Name — the vendor page title is the authority and the allowlist
  only filters it). The 1.1.0–1.2.0 "commas are hard defects" stance is
  superseded; apostrophes and all other out-of-list characters stay hard
  defects. Fixture comma seed replaced with a semicolon seed; the pytest suite
  pins both directions (comma passes, semicolon BLOCKER).
- Pinned to the researcher/validator allowlist via
  `mcp-endpoint-identity/tests/test_name_rules.py::test_allowlist_tables_match`.

## 1.3.0 additions (2026-12-11)
- Annotated input accepted (qa_comment stripped) — the final annotated
  report re-audits directly; artifacts overwrite in place.
- `endpoint-redirect` + `dup-resolved-url` checks via probe `final_url`.
- `--vendor-verified` takes a JSON evidence file (vendor_page required).
- `--merge-judgment` folds Phase-4 agent findings in deterministically
  (deduplicated) instead of hand-editing artifacts.
- `tests/test_qa_check.py` — 14-test pytest suite.

## 1.2.0 changes (2026-12-10, vendor-verbatim rule)
- `/ + ! : @ _ # *` are now CONDITIONAL: `name-vendor-verify` (MAJOR) fires
  unless the vendor page genuinely shows the character in the product name;
  confirmed rows clear via `--vendor-verified <urls.txt>`. `- . & ( )` stay
  unconditionally allowed; apostrophes/commas/non-ASCII stay hard defects.

## 1.1.0 changes (2026-12-10, user allowed-list rule)
- Allowed name characters are now `- . & ( ) / + ! : @ _ # *` plus ASCII
  letters/digits/space — these are allowed VERBATIM (brand characters like
  `C++`, `07:00`, `text/html` must NOT be normalized). Only apostrophes,
  commas, and non-ASCII remain disallowed. The 1.0.x flat special-char
  BLOCKER was stricter than the rule and over-normalized brand names.

## 1.0.1 fixes (2026-12-10, post-audit)
- `file-placement` no longer fires on `*inactive*` files ("inactive" contains
  "active" — the substring check false-flagged every TEMPORARILY DOWN row).
- `probe-mismatch` now compares the live class against the reported class;
  a matching probe is clean (previously ANY probe result was a BLOCKER).
- `--sample N` runs mechanical checks on ALL rows first, then probes
  BLOCKER-found rows + a random N (previously sampling ran before checks).
- Directory mode writes per-file `<stem>_qa_summary.json` instead of
  overwriting one `qa_summary.json`.
- Self-test now includes clean fixtures (zero findings required) and
  probe fold-in cases — over-firing fails the self-test too.
