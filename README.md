# mcp-basic-info

**No-authentication MCP basic-info researcher.** Input = list of MCP server endpoint URLs
(waves of ≤50). Output = one 5-column CSV per server (24 rows, 7 categories) plus a merged
batch CSV (13 columns, endpoint_status first) — sourced from vendor docs, vendor server cards, and public registries.
**No OAuth, no keys, no consents, no GitHub API data.** Only attributes provable without
authentication are researched: name, description, category, endpoint, distribution,
pricing, hosting, TLS, transport (incl. FastAPI), deployment, endpoint status.
Capabilities, tools operations and authentication detail are /mcp-researcher-skill's
tier (GitHub + authenticated handshake) — never fetched here.

## Install (as a plugin from this repo)

```bash
claude plugin marketplace add Srinath-Palani/cci-mcp-basicinfo
claude plugin install mcp-basic-info@mcp-basic-info
```

This registers BOTH skills at user scope — invokable from any directory, in any
project, on any teammate's machine:

- `/mcp-basic-info` — the researcher
- `/mcp-basicinfo-validator` — the fact-checker

Note: installed plugins are snapshots. After edits to `skills/`, teammates refresh
with `claude plugin update mcp-basic-info@mcp-basic-info` (or uninstall +
reinstall).

## Use in this repo (project scope)

`.claude/skills/mcp-basic-info` and `.claude/skills/mcp-basicinfo-validator` are
symlinks to `skills/`, so both `/mcp-basic-info` and `/mcp-basicinfo-validator`
are invokable while working in this repo — no install needed.

## Use as a plain project skill (other repos)

Copy `skills/mcp-basic-info/` and `skills/mcp-basicinfo-validator/` into your
repo at `.claude/skills/` (or symlink them) — same effect, any project.

## Files

- `skills/mcp-basic-info/SKILL.md` — the skill
- `skills/mcp-basic-info/scripts/intake.py` — deterministic Phase-0 input hygiene (dedupe, transport consolidation at any path depth, placeholder/{token} URL drop with USER-INPUT-REQUIRED logging, regional/product tagging, head-count warning)
- `skills/mcp-basic-info/scripts/probe_sweep.py` — single initialize/TLS/transport probe
- `skills/mcp-basic-info/scripts/render_batch.py` — deterministic batch renderer (12-col merged batch + wide/long reports; validates per-server CSVs, tucks them into per_server/)
- `skills/mcp-basic-info/config.json` — user-maintained ceilings (run head-count, wave size)
- `skills/mcp-basic-info/references/` — rules.md
# cci-mcp-basicinfo

## Validator skill (bundled)

`skills/mcp-basicinfo-validator/` is the independent no-auth fact-checker for this
researcher's output: it re-probes every endpoint live and re-fetches every cited
source (never trusts the report's own evidence text), gives per-attribute verdicts
(Verified / Wrong / Unverifiable / Human Review), and enforces the frozen formats —
24-row per-server schema, 13-column batch with endpoint_status first, no auth-gated
columns (capabilities / tools_operations / authentication_detail are rejected).
Name and Endpoint URL are blocker attributes. Read-only — never edits researched CSVs.

- `skills/mcp-basicinfo-validator/SKILL.md` — the validator skill
- `skills/mcp-basicinfo-validator/scripts/validate.py` — deterministic schema/batch checker (run `validate.py --version`)
- `skills/mcp-basicinfo-validator/references/rules.md` — validation phases, traps, changelog

## Endpoint-identity pair (identity-only)

`skills/mcp-endpoint-identity/` is the **identity-only sibling** of the full
researcher. It researches ONLY four attributes — `endpoint_url`, `name`,
`distribution`, `category` — and emits a frozen **5-column** batch CSV
(`endpoint_status, endpoint_url, name, distribution, category`) with a leading `S.No`
serial column. Each input set renders into ONE flat run folder `runN/`
(`batchK_active.csv` / `batchK_inactive.csv` per chunk of <=70, plus the combined
`runN_master.csv` / `runN_master_inactive.csv` covering all its batches — no batch
subfolders, no per-run master copies). Cross-run team masters
(`Endpoint_identity_master.csv` / `_master_inactive.csv`, dedupe by endpoint_url,
newest wins) are built only on request. The combined master is the coverage
guarantee — every batch's rows land in it. Run folders are numbered continuously: the renderer reads the report root first and uses the highest existing `runN` + 1 (empty root starts at `run1`). `endpoint_status` is a frozen 8-class vocabulary
(OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / UNREACHABLE /
TEMPORARILY DOWN / DEAD, optionally `CLASS (short reason)`) — the renderer
hard-fails on blank or out-of-vocabulary statuses. The inactive master and the
run inactive file also carry `REMOVED (<plain-English reason>)` rows (blank
attributes) for every URL taken out of research — placeholder URLs, legacy
`/sse` siblings, deprecated/alias endpoints — so no endpoint is ever dropped
silently. Reasons are written in plain English (no bare HTTP/Cloudflare codes),
and the render reconciles input rows = researched + removed (`--input-count`),
failing rather than losing an endpoint. No Description,
no Pricing/Hosting/TLS/Transport/Deployment, no per-server 24-row CSVs. Name and
Endpoint URL are the BLOCKER, highest-priority attributes: Name resolves from the
vendor-docs waterfall, is **English-only** (brands and acronyms excepted), carries
no tool-count/pack-size annotation or harness clause, and always ends in
`" MCP"`; known gateway/registry hosts carry a canonical
`<Registry> <Product> MCP` prefix (e.g. `Pipeworx Cloudflare Observability MCP`).
Distribution is exactly `Official`/`Community`; category is exactly one of the
4-value taxonomy.

The active file holds only OPEN / OAUTH-GATED / KEY-GATED. WAF-BLOCKED /
RATE-LIMITED / UNREACHABLE are inactive (unconfirmed) until a later re-probe
confirms them; non-production hosts (sandbox/preprod/staging/uat/demo/qa) are
`REMOVED (non-production)` unless the vendor lists them as production.

Because the validator re-probes only the ACTIVE report, the researcher audits
**all** its own rows — active and inactive — with
`scripts/self_audit.py --live` before rendering (Step 3.5). MAJOR errors
(invented/blank values, placeholder text like `NA`, DEAD rows with attributes,
non-production hosts in the active set, status ≠ live probe, OPEN without
`serverInfo`) block the render and are reported in the chat. The researcher is
the first source of truth for the inactive rows.

`skills/mcp-endpoint-identity-validator/` is its scoped fact-checker — re-probes
live (bulk via `scripts/live_probe.py`), re-fetches sources, enforces the
5-column contract via `scripts/validate.py` (run `validate.py --schema`), and
accepts the resolver's verdicts with `--resolutions`. Duplicates are checked in
five layers (exact URL, name+URL, access-role path, same-server key, same name);
a row is dropped as a duplicate only with evidence (role-path sibling, identical
`tools/list` fingerprint, or all endpoints dead) — never on a shared name alone.
When corrected output is requested, `scripts/build_deliverables.py` accepts one
`runN/` folder or its master and writes exactly two files under
`runN/validation/`: `runN_master_final_validated.csv` and
`runN_master_review_needed.csv` (open decisions + every removed row). It never
creates separate batch handoffs. Standalone non-run CSVs retain beside-input output.

- `skills/mcp-endpoint-identity/SKILL.md` + `agent-rules.md` + `references/rules.md`
  + `scripts/{intake,probe_sweep,resolve_duplicates,self_audit,render_batch}.py`
- `skills/mcp-endpoint-identity-validator/SKILL.md` + `scripts/{validate,live_probe,build_deliverables}.py`
  + `references/rules.md`

## Identity workflow and role boundaries

The three identity skills are sequential, independent layers around one frozen
written contract: `S.No,endpoint_status,endpoint_url,name,distribution,category`.

1. **Researcher — `mcp-endpoint-identity`:** researches vendor/registry sources,
   runs unauthenticated probes, resolves duplicates with evidence, and renders
   active/inactive run files. Its self-audit covers every row. It never silently
   rewrites an out-of-contract Name, deletes a live product, or labels its own
   output as validated.
2. **Validator — `mcp-endpoint-identity-validator`:** independently re-checks the
   researched claims, re-probes endpoints, re-fetches sources, and records open
   decisions. The researched CSV stays byte-identical. On request it writes only
   `runN/validation/runN_master_final_validated.csv` and
   `runN/validation/runN_master_review_needed.csv`; unresolved same-name products
   remain explicit user decisions.
3. **QA — `mcp-endpoint-identity-qa`:** audits the validator's final handoff,
   re-running mechanical checks on every row and live/judgment checks on a
   deterministic 20–25% sample by default (BLOCKER candidates are included).
   QA never repairs, merges, renames, or deletes report rows. It writes the
   annotated report, findings CSV, and report-specific coverage/verdict summary
   under `runN/qa/`.

### Canonical endpoint-identity report layout

```text
<report-root>/runN/
  batch1_active.csv
  batch1_inactive.csv
  ... batchK_active.csv / batchK_inactive.csv
  runN_master.csv
  runN_master_inactive.csv
  validation/
    runN_master_final_validated.csv
    runN_master_review_needed.csv
  qa/
    runN_master_qa_annotated.csv
    runN_master_qa_findings.csv
    runN_master_qa_summary.json
    runN_master_inactive_qa_annotated.csv   # when the inactive companion is audited
    runN_master_inactive_qa_findings.csv
    runN_master_inactive_qa_summary.json
```

The run master is the **only downstream handoff**. Batches remain researcher
source files; validator and QA never emit one deliverable set per batch. When the
final validated active master exists, QA uses it instead of the raw active master
and still checks it against the raw inactive companion. Probe, sample-plan, fix,
and judgment working files stay in an external temporary directory. The
researcher's `check_layout.py` accepts this layout and rejects other files or
folders; the renderer returns failure if its automatic layout audit fails.

All three layers are strictly no-auth and never use the GitHub API. Vendor or
registry sources determine the product Name; live MCP evidence determines
endpoint status and mount/duplicate claims. Every removal or unresolved decision
must remain visible in the review trail.

### Model policy (capability-based)

- **Research:** Fireworks **Kimi K3** for tool-heavy source resolution; GLM-5.3 is
  the alternate. Keep research chunks small and use deterministic render gates.
- **Independent validation:** Fireworks **GLM-5.3 at medium effort** when the
  researcher used Kimi; reverse the families when the researcher used GLM.
- **QA:** no model for mechanical checks. Use GLM-5.3 medium for sampled judgment
  and Kimi for escalation. Flash/Qwen-class models are triage-only, never the
  sole authority for BLOCKER names or duplicate removal.

Model output is always a claim, never the enforcement mechanism. Schema, Name
characters/suffix, status vocabulary, duplicate keys, and probe coverage are
checked in code. Low-effort model-only generation is not a supported final-report
path; malformed or non-JSON structured verdicts must be rejected.

- `skills/mcp-endpoint-identity-qa/SKILL.md` + `scripts/qa_check.py`
  + `references/qa-rules.md` + seeded fixtures/tests
