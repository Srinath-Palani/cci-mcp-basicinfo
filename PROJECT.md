# Project Reference: cci-mcp-basicinfo

> Complete project documentation for future context — goal, architecture, schemas, rules, and change conventions. Updated 2026-12-01 (post-split-audit: active/dead split at render, TEMPORARILY DOWN class, input-order preservation).

**Repo:** `github.com/Srinath-Palani/cci-mcp-basicinfo` → local `/Users/srinathp/MCP/mcp-basic-info/`
**Plugin version:** 2.4.0 (two skills) · **Latest commits:** `f8ef433` (report-packaging process), `bc5571c` (catalogue-style + quality rules, plugin 2.3.0), `dafea3f` (validator added) — all pushed
**Current rule versions:** researcher rules.md 2.5.0 · validator 1.10.0 (traps 1–31) · render_batch frozen 13-col BATCH_HEADER + active/dead split
**Deliverables folder (supersedes server_name_&_title for basicinfo):** `~/Documents/mcp-basicinfo-reports`

---

## Goal

Research **basic attributes of MCP (Model Context Protocol) servers without any authentication and without any GitHub API data** — everything provable from the live endpoint probe + official vendor pages + public registries. One command in, one standardized batch CSV out, same format every run.

## The Two Skills

```
cci-mcp-basicinfo/
├── skills/mcp-basic-info/          ← researcher (24-row schema, 13-col batch)
│   ├── SKILL.md                    ← the workflow (single source of truth)
│   ├── references/rules.md         ← RULES_VERSION 2.3.0 (fill rules, traps)
│   └── scripts/
│       ├── intake.py               ← STEP 0: placeholder drop, dedup, /sse↔/mcp consolidation
│       ├── probe_sweep.py          ← STEP 1: parallel unauth probes (init, TLS, transport)
│       └── render_batch.py         ← STEP 3: frozen-header render + run-dir hygiene sweep
├── skills/mcp-basicinfo-validator/ ← independent no-auth fact-checker
│   ├── SKILL.md                    ← v1.6.0
│   ├── references/rules.md         ← traps 1–24, Phase 5 conflict checks, changelog
│   └── scripts/validate.py         ← v1.6.0
├── .claude/skills/mcp-basic-info   ← SYMLINK → ../../skills/mcp-basic-info (never a copy)
└── .claude-plugin/                 ← plugin.json + marketplace.json (bump together)
```

### 1. `mcp-basic-info/` — the researcher

**Input:** list of MCP endpoint URLs (waves of ≤50 per run)
**Output:** a merged batch CSV with **exactly 13 frozen columns**:

```
endpoint_status, input_name, endpoint_url, name, distribution, pricing_free,
pricing_paid, hosting, category, tls, transport, deployment, description
```

- `endpoint_status` is always **FIRST** (explicit user rule)
- `capabilities`, `tools_operations`, `authentication_detail` are **forbidden columns** — they need authenticated ground truth and belong to `/mcp-researcher-skill` in the *other* repo
- A run directory ends with exactly **2 files**: `basicinfo_<date>.csv` + `combined_all_attributes_<date>.csv` (the renderer sweeps every other working file; no per-run clutter). Per-server CSVs only when explicitly enabled (`--keep-per-server`)

**The 24-row / 7-category attribute schema** each batch row condenses from:

| Category | Rows |
|---|---|
| Server Info (4) | Name, Description, Category, Endpoint URL |
| Distribution Type (2) | Official, Community |
| Pricing (2) | Free, Paid |
| Hosting Provider (6) | SaaS Vendor, 3rd Party SaaS, GitHub, GitLab, Bitbucket, SourceHut/Gitea/Gogs |
| Data Protection (3) | TLS 1.3, TLS 1.2, Lower versions or no encryption |
| Transport Protocol (4) | STDIO, HTTP/SSE, StreamableHttp, FastAPI |
| Deployment Approach (3) | Local, Container, Remote |

**Core rules baked in:**

- **No auth ever** — no OAuth, no keys, no consents. A 401/403 is a classification signal (OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / RATE-LIMITED / DEAD), never a failure to fix. Gated servers get source-derived values labeled `Connection Failed, marked based on source: Yes`
- **No GitHub ever** — GitHub Repository attribute excluded by design (added to the attribute list by mistake once; ignored). Repo evidence only if it arrives incidentally from registry/vendor docs, and only as Evidence, never as its own attribute
- **Placeholder URLs** (`{region}`, `{project_id}`, `{token}`) are dropped, never researched — logged `USER-INPUT-REQUIRED` in discovered_sets.csv with a comment on exactly what input the endpoint needs
- **Same-server consolidation** — `/sse` + `/mcp` pairs merge into one row (transport_base strips `/sse` at any depth, incl. nested `/mcp/sse`; proven via vendor `.well-known/mcp/server.json` remotes[]). Related-but-unprovable endpoints stay separate rows with relationship evidence (e.g. dead alias host kept as its own row)
- **Name format** = `<Vendor/Descriptor> MCP` — drop "Server", ensure uppercase " MCP" suffix, from the waterfall: vendor docs → server-card title → registry listing
- **Deployment** — remote HTTP endpoint input ⇒ `Remote=Yes` always; Local/Container only from vendor-documented workflows (bare Dockerfile is never sufficient)
- **Description** — mandatory 3-sentence template opening "{Base} MCP Server enables AI assistants to…", written per-server from actual evidence (generic placeholder = defect), copied VERBATIM (all 3 sentences) into the batch column
- **Status conventions** — `Connection Pass – Yes` (en dash) = live-probed only; `Connection Failed, marked based on source: Yes` = source-derived; every `NA` carries its reason in Evidence
- **Output order = input order**, never re-sorted (renderer uses spelling-tolerant endpoint matching to stay in sync)

**Key failure modes encoded (22 total in SKILL.md):** WAF 403 ≠ key-gated (read the body); single timeout ≠ dead (retry once); `--tlsv1.3` probe banned (curl client code-4 trap — Probe A uncapped, Probe B `--tlsv1.2`, always curl never Python ssl); Content-Type never a transport discriminator; garbage-path control on uniform-gateway 403s; 403 with auth-error body = KEY-GATED; pricing absence is an honest finding; registry transport_type can be stale.

### 2. `mcp-basicinfo-validator/` — the independent fact-checker

Re-probes every endpoint **live** and re-fetches every cited source — it never trusts the report's own evidence text.

- Per-attribute verdicts: **Verified / Wrong / Unverifiable / Human Review**
- **Name and Endpoint URL are BLOCKER attributes** — a wrong one fails the whole server row
- Enforces the **frozen batch contract**: endpoint_status first, forbidden columns rejected by name — checked *before* generic header rejection
- Auto-detects old 20-row/6-cat v1 vs current 24-row/7-cat v2 per-server schemas
- Pairs batch rows to per-server files by actual Endpoint URL row content (spelling-tolerant), not filename
- Flags placeholder rows + status-convention violations (plain `Yes` alongside live-probe markers)
- Strictly no-auth and read-only — outputs a validation report + Human Review Queue to `$MCP_SERVERINFO_OUTPUT_DIR`
- Current version 1.6.0 (traps 20–24, Phase 5 conflict checks)

---

## Scope boundary (the rule to never confuse)

```
cci-mcp-basicinfo  (this repo)            cci-research-skills  (NEVER touch)
├── mcp-basic-info        ← researcher     ├── mcp-researcher-skill (v3.9.0)
└── mcp-basicinfo-validator               └── mcp-attribute-validator
```

- **This repo** = no-auth tier: basic attributes from endpoint + vendor pages, **no GitHub**
- **Other repo** (`/Users/srinathp/my-work-dir/cci-research-skills/`) = authenticated tier: capabilities, tools_operations, authentication detail via GitHub + authenticated live handshakes. Its working-tree changes are pre-existing and not ours to commit.

## Conventions for future changes

1. Edit skill content only in `skills/mcp-basic-info/` — the `.claude/skills/` entry is a **symlink**, never copy files there (copies drift)
2. Any schema/batch change must update in lockstep: `SKILL.md` → `references/rules.md` → `render_batch.py` (BATCH_HEADER is frozen in code) → validator's `SCHEMA_V1`/`BATCH_HEADER_V1` — then re-run a full test batch through both skills before pushing
3. Bump `plugin.json` + `marketplace.json` versions together; installed plugin snapshots go stale until reinstalled
4. Deliverables → `~/Documents/server_name_&_title` (env `MCP_SERVERINFO_OUTPUT_DIR`); never save vendor HTML/scratch to disk — only the 2 batch CSVs
5. Commit and push only when asked; commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`

## Post-run report packaging (final deliverables process, 2026-12-01)

After a research run's batch is rendered and validated, the final report set is
produced in the output dir (`~/Documents/mcp-basicinfo-reports`):

0. **Active/dead split happens AT RENDER** (render_batch.py, 2026-12-01 user
   rule): the main `basicinfo_<date>.csv` carries ONLY active rows; DEAD +
   TEMPORARILY DOWN rows go to `basicinfo_dead_<date>.csv` (same frozen 13-col
   contract). DEAD rows blank (dead⇒blank); TEMPORARILY DOWN rows keep any
   attributes they had and are identified separately via their
   `TEMPORARILY DOWN (…)` status. BOTH files preserve exact input order.
   TEMPORARILY DOWN ≠ DEAD: gateway-alive 5xx (502/503/504/522/523/530/1042,
   Render cold start, Railway "Application failed to respond") is not provably
   permanent — probe_sweep.py classifies it TRANSIENT-DOWN and later runs
   re-probe those endpoints once (a revived endpoint returns to the active
   report; live case: A2A Artifact Handoff on Render answered a full initialize
   after a DEAD (suspended) cold-start misread).
1. **Merge waves in run order** (`basicinfo_merged_<date>.csv`): concatenate batch
   1..N in order; on duplicate (input_name, endpoint) pairs keep the NEWEST run's
   values, row stays at first-appearance position. Key on BOTH input_name AND
   normalized endpoint (host+path, trailing-slash tolerant) — name-only keys
   silently duplicate rows when earlier runs used numeric/shortened names.
2. **Correct input_name against the master input list** (user-supplied name+URL
   pairs): every row's input_name must byte-match the master list; endpoints are
   verified to belong to their MCP (host+path match). Never trust numeric-index
   names from bare-URL runs.
3. **Split**: active (non-DEAD/non-TEMPORARY) → `basicinfo_active_<date>.csv`;
   not-active → `basicinfo_dead_<date>.csv` (frozen 13-col header both).
4. **Clean active report** (`basicinfo_active_clean_<date>.csv`): drop
   `endpoint_status` + `input_name` columns — the shareable 11-column final
   report (endpoint_url, name, distribution, pricing, hosting, category, tls,
   transport, deployment, description).
5. **Clean dead report** (`basicinfo_dead_clean_<date>.csv`): a cited register —
   columns `input_name, endpoint_url, dead_status (DEAD / TEMPORARILY DOWN
   (retry in later run) / RECOVERED), dead_category, dead_reason, evidence,
   hosting_platform`. dead_category = one of 8 classes (Placeholder/Template,
   Hosting removed (suspended/deleted), DNS gone (NXDOMAIN), Domain repurposed
   (serves unrelated product), App gone (404 all paths, host alive), Origin down
   (gateway alive, 502/522/1042 — TEMPORARILY DOWN, not DEAD), Endpoint removed
   (410 Gone), Unreachable (no TLS/HTTP)); evidence = how it was verified (retry
   behavior, platform error page, DNS check — always with the recheck date);
   hosting_platform = Vercel/Render/Workers/Heroku/Railway/Firebase/etc from the
   hostname. ONE merged register — no per-batch split, no source_batch column
   (user rule 2026-12-01). Every dead endpoint is RE-PROBED once before the
   register is finalized; statuses align with the frozen dead CSV verbatim.
6. Validate every report with the validator (`--batch`); all must PASS 0 defects.
7. Every CSV rewrite MUST re-write the header row (a DictWriter rewrite without
   writeheader() silently drops it — caught twice in live runs).

## Provenance of key fixes (why the rules exist)

| Defect seen in live runs | Fix that froze |
|---|---|
| 4 past runs shipped 4 different batch headers (10/13/16/12 cols) | BATCH_HEADER frozen in code + validator enforcement |
| `capabilities`/`tools_operations`/`authentication_detail` appeared unrequested (wave-A 16-col drift) | Forbidden-columns list in renderer + validator |
| Placeholder URLs (`{studio}-{game}`, `{connector_token}`) shipped as researched rows | PLACEHOLDER_RE drop + USER-INPUT-REQUIRED logging in intake.py |
| ObligationSign 4-row duplicate (nested `/mcp/sse` not consolidated) | transport_base strips `/sse` at any depth |
| Consolidated rows double-kept (report + cleaned_endpoints) | handled-set exclusion |
| Batch rows appended out of input order (trailing-slash mismatch) | spelling-tolerant resolve_order() |
| Validator paired batch rows by filename guess → 0/43 validated | index per-server CSVs by actual Endpoint URL content |
| Frozen-contract checks unreachable behind generic header reject | checks moved before the early return |
| Description leaked probe facts (402/404/502/suspended) and research meta ("no documentation found", "as described by the vendor") in 23/121 descriptions | Hard bans in rules + validator trap 25; catalogue CSV = style authority |
| Dead endpoints shipped with source-derived attributes | dead⇒blank rule + validator trap 26 |
| Pricing left NA on gated rows (9 active + 16 merged) | unfound = Free default + validator trap 27 |
| Categories left "not determinable"/NA | always classify into 4-taxonomy (vendor-homepage fetch) + validator trap 28 |
| Transport "NA — no live transport provable" on unprobeable endpoints | endpoint-path inference (/sse, /mcp) labeled + validator trap 29 (cross-checked vs mcp-researcher-skill L15) |
| Validator never scanned per_server/ subdir → real validations silently ran 0 paired rows | subdir scan added; round-trip now 0 standalone |
| Merge keyed on input_name only → 20 duplicate rows when names were normalized | key on (input_name, normalized endpoint), newest wins |
| DictWriter rewrites dropped the header row (caught twice) | always writeheader(); documented in packaging process |
| 1325.AI row: unresolvable name (opaque Supabase project, no vendor identity anywhere) | removed entirely from final reports |
| Batch row ORDER drifted between runs — user could not track active vs dead in Excel | input order is absolute; cleaned_endpoints.csv (order + input_name source) is never deleted by the hygiene sweep; render splits active/dead at render time, both in input order |
| Gateway-alive 5xx (502/522/530/1042, Render cold start) mislabeled DEAD — A2A Artifact Handoff answered a full initialize on recheck after a "DEAD (suspended)" cold-start misread | TEMPORARILY DOWN class: probe_sweep returns TRANSIENT-DOWN for 5xx gateway states; dead report labels them `TEMPORARILY DOWN (…)`, keeps attributes, later runs re-probe once |
| Gated rows' transport rendered "No confirmed remote transport" (derive counted only live-probe labels) | source-labeled transport ("Connection Failed, marked based on source: Yes") counts in derive() — a 401/402/403 on /mcp proves the transport (trap 29 alignment) |
| On re-render after the split, dead rows lost input_name (batch file no longer contained them, so it became the input_name source) | cleaned_endpoints.csv takes PRIORITY over an existing batch CSV for input_name resolution |
| Dead register flagged 16 trap-28 category-blank defects on deliberately-unresearched TEMPORARILY DOWN rows | validator is split-report aware: in `basicinfo_dead_*` files, transient/recovered rows are exempt from traps 27/28/29; misplacement in either direction = trap 30 split-misplaced defect |
| Dead register carried a source_batch column and per-batch dead files | ONE merged register (user rule): no source_batch, no per-batch split |

## Final report set (2026-12-01, in `~/Documents/mcp-basicinfo-reports`)

| File | Rows | Purpose |
|---|---|---|
| `basicinfo_merged_2026-12-01.csv` | 97 | master — all waves merged, deduped, corrected |
| `basicinfo_active_2026-12-01.csv` | 75 | live/gated servers, full 13-col attributes |
| `basicinfo_active_clean_2026-12-01.csv` | 75 | **shareable final** — 11 cols (no endpoint_status/input_name) |
| `basicinfo_dead_2026-12-01.csv` | 43 | frozen 13-col split — 27 DEAD (blank attrs) + 15 TEMPORARILY DOWN + 1 RECOVERED, statuses verified row-by-row against the user-confirmed list |
| `basicinfo_dead_clean_2026-12-01.csv` | 43 | **cited merged dead register** — 7 cols: input_name, endpoint_url, dead_status (DEAD / TEMPORARILY DOWN (retry in later run) / RECOVERED), dead_category (8 classes), dead_reason, evidence (with recheck date), hosting_platform |
| `basicinfo_active_4_2026-12-01.csv` | 39 | batch 4 with its 6 not-active rows removed — active only |

All PASS the validator with 0 defects (the dead register validates under the split-aware rules: DEAD rows blank, transient rows exempt from research traps, misplacement = defect). Every dead endpoint was re-probed live on 2026-12-01 before the register was finalized: 15 proved temporarily down (gateway-alive 5xx / proxy-blocked), 1 revived (A2A Artifact Handoff — Render cold-start misread), 27 confirmed dead.
