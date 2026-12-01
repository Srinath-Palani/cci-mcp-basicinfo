# Project Reference: cci-mcp-basicinfo

> Complete project documentation for future context — goal, architecture, schemas, rules, and change conventions. Written 2026-12-01.

**Repo:** `github.com/Srinath-Palani/cci-mcp-basicinfo` → local `/Users/srinathp/MCP/mcp-basic-info/`
**Plugin version:** 2.2.0 (two skills) · **Latest commits:** `30f67a2` (unified schema + frozen batch) and `dafea3f` (validator added) — both pushed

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
