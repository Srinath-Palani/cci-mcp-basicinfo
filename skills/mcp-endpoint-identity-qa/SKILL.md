---
name: mcp-endpoint-identity-qa
description: >
  Second-line no-auth QA auditor for the final 5-column identity reports
  (endpoint_status, endpoint_url, name, distribution, category) produced by
  /mcp-endpoint-identity and validated by /mcp-endpoint-identity-validator.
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
  and is labeled mechanical or judgment. Delivers THREE artifacts beside the
  input: <stem>_qa_annotated.csv (the audited report with a leading
  qa_comment column BEFORE endpoint_status — PASS/WARN/FAIL plus the failed
  check codes), <stem>_qa_findings.csv (one row per finding with severity
  BLOCKER/MAJOR/MINOR, evidence, suggested fix), and qa_summary.json
  (machine-readable pass/fail, counts, probe coverage). Ships seeded-defect
  fixtures + --selftest: the skill must prove it catches every seeded defect
  or it flags ITSELF as broken. Strictly no-auth: no OAuth, no keys, no
  GitHub API. Never edits the audited CSV in place. Trigger phrases: "QA the
  identity report", "second-line audit of the identity CSV", "quality check
  the validated endpoint identity report", "qa_annotated report".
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

**Read-only on the input.** The audited CSV is never modified; your three
artifacts are written beside it with `_qa_` prefixes.

## Input

```
/mcp-endpoint-identity-qa "<path-to-report.csv|dir>"
```

Accepts the same inputs as the validator: 5-column batch CSVs (leading
`S.No` optional), fixed-name team masters, run-numbered pairs, active +
inactive companions, or a directory (skips `*_final_validated.csv`,
`*_review_needed.csv`, and `*_qa_*` outputs). **Its own annotated output is
also accepted** — the `qa_comment` column is detected and stripped, so the
final annotated report can be re-audited directly and artifacts overwrite
in place (no double suffixes).

Extra flags: `--probe live.csv` (live evidence; a `final_url` column enables
redirect + resolved-duplicate checks; **defaults to a 25% sample of total
rows**, BLOCKER rows always probed) · `--sample N` (override) · `--full`
(100% probe) · `--vendor-verified
evidence.json` (JSON with `endpoint_url`, `vendor_page`, `quoted_title`,
`verified_date` — evidence required, legacy URL lists accepted) ·
`--merge-judgment agent_findings.csv` (deterministic, deduplicated fold-in
of Phase-4 agent findings).

## The five phases

```
Phase 1  Load & Parse        → confirm the 5-column contract
Phase 2  Self-Test           → run scripts/qa_check.py --selftest FIRST.
         (fixtures)            The skill must prove it catches every seeded
                               defect before it audits a real report; a miss
                               means the QA layer itself is broken — report it
                               and stop.
Phase 3  Mechanical QA       → scripts/qa_check.py <report> [--probe live.csv]
                               (deterministic, no network). Writes the three
                               artifacts. Exit 1 = BLOCKER present.
Phase 4  Live & Judgment QA  → agent-run: live re-probe of 20–25% of the
                               report's total rows by default (--full for 100%),
                               name re-resolution, official-vs-public
                               duplicate-product calls. Append judgment
                               findings to <stem>_qa_findings.csv and update
                               qa_summary.json.
Phase 5  QA Report           → summary + worst findings in the chat; the
                               annotated CSV is the deliverable.
```

## Phase 3 — mechanical checks (qa_check.py, all trap-cited)

| Check code | Trap | Severity | Rule |
|---|---|---|---|
| `dup-endpoint-url` | t-40s | BLOCKER | exact endpoint_url appears twice (query string kept) |
| `dup-name` | t-47 era | BLOCKER | same name on DIFFERENT hosts = duplicates (user rule 2026-12-13) — keep ONLY the updated, vendor-documented endpoint; probe each candidate (`api.*` hosts must actually serve MCP, not REST); dropped URL goes to review |
| `dup-role-alias` | dup-resolve | MAJOR | same name on role/transport aliases of ONE server (`/mcp` + `/mcp/public`, `/connect`, `/oauth/mcp`, `/v1/mcp`) — merge to the canonical row, alias to review; NOT a distinct product |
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
| `blank-endpoint` | contract | BLOCKER | blank endpoint_url (only the literal `N/A` is permitted, for stdio-only servers) |
| `nonprod-host` | non-prod | MAJOR | `sandbox`/`staging`/`uat`/`demo`/`qa`/`preprod` host token on an ACTIVE-class row — should be REMOVED (non-production) unless the vendor lists the host |
| `file-placement` | split rule | MAJOR | inactive-class status inside an `*active*` file |
| `distribution-vocab` / `category-vocab` | contract | MAJOR | invented value |

## Phase 4 — live & judgment checks (agent, evidence-cited)

1. **Valid active endpoint (BLOCKER).** Live re-probe per the validator's
   guardrails: initialize POST + `GET /sse`, retry before any DEAD verdict,
   402 is KEY-GATED never DEAD, read `WWW-Authenticate` (any spelling) for
   KEY-vs-OAUTH. **Live-probe coverage (user rule 2026-12-13): 20–25% of the
   report's TOTAL row count by default** — `qa_check.py --probe live.csv`
   samples 25% automatically (BLOCKER-found rows always probed on top), so the
   live QA covers name re-resolution, endpoint_url, dedup and every attribute
   across a representative sample instead of an unbounded full re-probe.
   `--sample N` overrides the count; `--full` forces 100%. The sample rate is
   recorded in `qa_summary.json` (`sampled`, `sample_pct`, `probed`) so a
   sampled pass is never mistaken for full coverage.
2. **Correct name of the endpoint (BLOCKER).** Re-run the vendor-docs
   waterfall independently (docs → server-card.json title → registry
   about.title); wire `serverInfo.name` is never the name.
3. **Official vs public on duplicate products (MAJOR, flag-for-decision).**
   When two rows resolve to the same product, do NOT silently keep one:
   surface the pair. Prefer the more public endpoint (OPEN) over the
   official auth-gated one ONLY when the official endpoint is not clearly
   the canonical published one; if the vendor's own docs publish the
   auth-gated endpoint as canonical, keep it and drop the third-party copy
   to review. The finding must name BOTH endpoints and the evidence that
   makes them one product (tools/list fingerprint, server.json remotes[],
   role-path sibling).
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
   normalize it. Never strip a brand character without fetching the page.
   The evidence file is JSON: `{"endpoint_url", "vendor_page",
   "quoted_title", "verified_date"}` per entry — a bare URL without a
   `vendor_page` is rejected (evidence required).
5. **Drift between active and inactive files** — same URL in both files;
   inactive rows whose live probe now returns an active class.

## Output — the three artifacts (written beside the input)

### 1. `<stem>_qa_annotated.csv` — the audited report with a QA comment column

**User decision (2026-12-10): the annotated CSV IS the final report.** It
changes no existing format — same rows, same column order, one extra
`qa_comment` column — so it is the primary deliverable, not just a review
view. The plain 5-column copy is optional.

Same rows as the input, with **`qa_comment` inserted BEFORE
`endpoint_status`** (after the leading `S.No` when present). Values:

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

### 3. `qa_summary.json` — machine-readable

```json
{
  "input": "Endpoint_identity_master.csv",
  "rows": 1967, "probed": 1967, "sampled": false,
  "findings": {"BLOCKER": 3, "MAJOR": 11, "MINOR": 2},
  "by_check": {"dup-endpoint-url": 1, "name-apostrophe": 1, "...": 0},
  "kinds": {"mechanical": 12, "judgment": 4},
  "selftest": "PASS (9/9 seeded defects caught)",
  "overall": "FAIL"
}
```

**Pass contract:** overall = PASS only when zero BLOCKERs and selftest PASS.
Exit code 1 on FAIL. MAJOR threshold is a user decision — surface the count,
never silently pass it.

## Trap-registry cross-reference

The QA script carries `ENFORCED_TRAPS` (the trap numbers behind its checks).
When the researcher's rules file grows a trap the QA skill does not enforce,
the skill must say so in the chat — an out-of-date QA layer flags itself
instead of quietly not checking the new rule.

## Non-negotiable rules

1. NO AUTHENTICATION EVER. No GitHub API. Unauthenticated probes only.
2. `--selftest` before auditing any real report. A missed seed = the skill
   is the bug; report and stop.
3. The audited CSV is read-only. Only `_qa_`-prefixed artifacts are written.
4. A sampled live pass is labeled sampled — never presented as full coverage.
5. Duplicate-product conflicts are surfaced for a keep/drop decision, never
   silently resolved.
6. Say which layers you ran (mechanical set + live coverage). "0 duplicate
   names" is not "0 duplicates".

## Companion files

- `scripts/qa_check.py` — Phase 3 deterministic engine + `--selftest`.
- `references/qa-rules.md` — Phase 4 judgment checks in detail.
- `fixtures/` — seeded-defect CSVs + `expected_findings.json`.
- `tests/test_qa_check.py` — pytest suite (14 tests: schema, duplicates,
  name rules, vendor evidence, probe fold-in, redirect/resolved duplicates,
  annotated-input idempotency, judgment merging). Run:
  `uv run --with pytest python -m pytest skills/mcp-endpoint-identity-qa/tests/`

## Versioning

Semantic versioning in the `<!-- SKILL_VERSION -->` marker and
`__version__` in `scripts/qa_check.py`. Current: **1.7.0**.

<!-- SKILL_VERSION: 1.7.0 | Updated: 2026-12-13 -->

## 1.7.0 changes (2026-12-13, 20–25% live-probe QA)
- **Live-probe coverage defaults to 25% of the report's TOTAL row count**
  (user rule 2026-12-13, the 20–25% QA band): `--probe live.csv` without
  `--sample` now samples 25% automatically — BLOCKER-found rows are always
  probed on top. The sample covers name re-resolution, endpoint_url, dedup and
  all attributes. `--sample N` overrides; `--full` forces 100%.
- `qa_summary.json` records `sampled`, `sample_pct`, `probed`; unprobed rows
  carry `; not live-probed (sampled 25%)` in the annotated CSV.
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
  only the literal `N/A` (stdio-only) is permitted.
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
