# QA judgment checks (Phase 4) — agent-run, evidence-cited

Mechanical checks live in `scripts/qa_check.py`. Everything here requires the
agent's judgment or the network, and every finding produced from this page is
labeled `kind=judgment` with the fetched source or probe output in
`evidence`.

Mechanical findings come only from deterministic `qa_check.py`. Sampled judgment
is evidence-cited and structured; invalid structured output is rejected.

For a researcher run, audit the run master pair, never each derived batch. Prefer
`runN/validation/runN_master_final_validated.csv` over the raw active master and
keep `runN/runN_master_inactive.csv` as its drift companion. Write the annotated
CSV, findings CSV, and report-specific summary JSON under `runN/qa/`. Sample plans,
live-probe CSVs, vendor evidence, and merged-judgment working files belong in an
external temporary directory, not in the report tree.

## 1. Valid active endpoint (BLOCKER)

Re-probe per the validator's guardrails — the QA layer inherits them all:

- initialize POST (version retry, negotiate-latest-first), `GET /sse`,
  `POST /mcp`.
- A single timeout is never DEAD — retry once with a longer timeout and
  GET-vs-POST before any verdict. 404 + platform error page
  (Vercel `DEPLOYMENT_NOT_FOUND`) IS dead-endpoint evidence.
- **402 proves the endpoint exists** — a DEAD classification on a 402-everywhere
  endpoint is a BLOCKER finding; correct class is KEY-GATED (payment-gated).
- KEY-vs-OAUTH is decided by the `WWW-Authenticate` header (any spelling —
  watch `x-amzn-remoted-remapped` variants), never a bare status code.
- A 200 with a challenge/error body (`{"error":{"code":"challenge"}}`) is
  RATE-LIMITED/WAF, not OPEN.
- Decode gzip/br/zstd before trusting a body; a garbled body is no evidence.
- An endpoint in the ACTIVE file whose live probe returns an inactive class
  (DEAD / UNREACHABLE / TEMPORARILY DOWN / WAF-BLOCKED / RATE-LIMITED) is a
  critical finding — but a transient class never removes a row by itself;
  it is a LEAD, re-probed by hand before the finding becomes BLOCKER.
- Feed the probe results back via `qa_check.py --probe live.csv` so they land
  in the annotated CSV mechanically.

Coverage modes: run `qa_check.py REPORT --sample-plan PLAN.csv`, then run the
validator's `live_probe.py PLAN.csv --csv LIVE.csv`, then rerun QA with
`--probe LIVE.csv`. Selection is a deterministic row hash: 25% of TOTAL rows
plus every probe-eligible BLOCKER by default; `--sample N` overrides and
`--full` selects all eligible rows. Only absolute HTTP(S) hosted URLs are
eligible; N/A/stdio/malformed/non-HTTP values are mechanical BLOCKERs and are
never probed.

Every selected row must have a recognized live class. Missing, blank or
unrecognized evidence is a BLOCKER and never says `live probe OK`. The summary
records selected and actual probed ROW counts plus selected/report coverage
percentages. Transient and inactive-to-active mismatches are MAJOR leads;
retried DEAD and other confirmed conflicts are BLOCKERs. REMOVED is a policy
state, so a live response is not a mismatch. `live_probe.py` file/line fields
map redirect results back to the original row even though it emits the final URL.

## 2. Correct name of the endpoint (BLOCKER)

Re-run the vendor-docs waterfall independently:
vendor docs → `/.well-known/mcp/server-card.json` title → registry
server.yaml `about.title`. Wire `serverInfo.name` is NEVER the name.
Special-character names require an endpoint-mapped registry recheck
(AgentAtlas/Glama/Docker). For Apify actors and utility-gateway mounts, follow
the researcher's `references/source-title-resolution.md` rules (packs,
functional qualifiers, slug qualifiers, per-mount declared titles).

A wrong name is a BLOCKER that fails the whole row even when every other
attribute passes.

## 3. Official vs public endpoint on duplicate products (MAJOR — flag, never auto-resolve)

When two rows are candidates for the SAME product (evidence: identical non-empty
tools/list fingerprint, vendor `server.json` `remotes[]` listing both, or a
role-path sibling; URL shape and same name ALONE are not proof), QA surfaces both
rows and returns the evidence to researcher/validator. QA never merges, renames,
normalizes, deletes or repairs rows. Genuinely distinct same-name products go to
the user for a naming/drop decision.

The resolution steps below are downstream researcher/validator context, not
permission for QA to alter a report.

## Endpoint duplicate & mount resolution (consolidated user rule 2026-12-13 —
## supersedes ALL earlier duplicate/disambiguation instructions)

**One server = one row = one unique name.** Resolve every same-name or
same-server pair by EVIDENCE, never by URL shape alone.

### Step 0 — intake grouping
Group input URLs by (host, meaningful path, query) with transport/role/version
scaffolding stripped (`mcp`, `sse`, `api`, `v1`–`v3`, `mcp-server`, `messages`,
`connect`, `account`, `public`, `oauth`, `mcp-auth`, `auth`, `login`). Same key
= candidate aliases of ONE server. Query strings are kept: different `?tools=`
packs on one gateway are different packs, never aliases.

### Step 1 — vendor evidence first
Fetch the vendor's docs and `/.well-known/mcp/server.json` (server-card
`remotes[]`) — the authoritative same-server map and official endpoint format.
For gateway-hosted connectors, check what the GATEWAY's own pages document as
the endpoint to use (Cotlet documents only the single `/mcp/v1` gateway; its
per-connector `/connect` path is the sign-in alias). **No silent format-based
drops** — a role-alias row is dropped only on this evidence.

### Step 2 — live verification of EVERY candidate
Probe each candidate with an MCP initialize handshake; for mounts that may be
distinct products, also `tools/list`:
- an `api.*` host must answer MCP initialize — a REST-only host is NEVER kept
- record each probe result (HTTP class + tool evidence) in the review sheet

### Step 3 — classify and resolve
1. **Same server, alias spellings** (transport pair `/mcp`+`/sse`; role aliases
   `/connect` `/public` `/account` `/oauth` `/open` `/member` `/compte`;
   bare-root↔`/mcp`; doubled mount; version path; legacy hash path vs readable
   slug): keep the canonical row — vendor-documented, MCP-verified, direct
   `/mcp` spelling (StreamableHttp over legacy `/sse`; production over `/demo`;
   readable slug over hash). Drop the alias to the review sheet with
   `kept_endpoint_url`.
2. **Same product on DIFFERENT hosts = duplicates:** keep ONLY the updated,
   vendor-documented endpoint (docs/server.json decide — BulkEmailValidation
   docs primary = `mcp.*/v1/mcp`; B2BProfile docs prose = `api.*/mcp`). Drop
   the other to review. No disambiguation, no two rows, no renaming.
3. **REGION-specific endpoints are NOT duplicates:** retain every ACTIVE
   region, named per region AS THE VENDOR MENTIONS IT (`CheckFlow United
   States MCP` / `CheckFlow Europe MCP` per the vendor's Server Addresses
   table; `Celigo Australia MCP` / `Celigo Canada MCP`; `Cenaly Russia MCP`).
   Never drop a live regional endpoint as a duplicate.
4. **CAPABILITY mounts of one vendor are NOT duplicates** when each exposes
   its own tools (`api.ccapi.ai/mcp/image|music|text|video`): retain each as
   `<Vendor> <Capability> MCP` (CCAPI Image/Music/Text/Video MCP).
5. **UTILITY-gateway mounts:** a mount declaring its OWN per-utility title
   WITH its own tool is a distinct product — retain each as `<Registry>
   <declared utility> MCP` (harness clause ", value discarded" stripped,
   gateway prefix applied; cobol-ok / colon-n / braille-ok / ca-postcode).
   A mount declaring only the SHARED gateway identity whose tools/list is the
   shared catalog WITHOUT any per-utility tool (postcode-ca-ok) is the
   gateway-ROOT mount = duplicate of the catalog — drop it.
6. **DOCS mounts:** a distinct product only when the vendor publishes BOTH the
   standard and docs endpoints AND the docs mount client-connects AND (if
   read-only) exposes an ACTION-performing tool. Read-only with no action tool
   (Checko `/mcp/docs`: list_guides/get_guide only) is NOT considered — drop
   it; the standard endpoint stays.
7. **Genuinely distinct products sharing one name** (Brief: getbrief.cards =
   credit-card rewards vs trybrief.ai = executive tracking) are NOT duplicates
   — surface to the user for a naming/drop decision; never silently delete a
   live product.

### Step 4 — record everything
The review sheet records BOTH endpoints of every pair, the probe evidence, the
kept URL, and the reason — so a later run cannot re-add a dropped alias as a
new MCP. An unresolved pair FAILS render and validation. QA only emits candidate
findings (`dup-role-alias` MAJOR / `dup-name` BLOCKER) and sends resolution back
through researcher/validator or to the user for genuinely distinct products.



## 4. English-only name quality (BLOCKER)

Read every name. Translate foreign descriptors; keep brands and acronyms
(`MPT`, `INPI`, `Mercado Livre`). A final name equal to a non-English source
title is a defect even when the vendor page uses it.

## 5. Active/inactive drift (MAJOR)

- Same endpoint_url present in both the active and inactive files is
  `cross-file-drift` MAJOR. Exact/name collisions across non-master files are
  cross-file duplicate findings; batch rows repeated in a run master are
  legitimate and excluded.
- Inactive rows whose live probe now returns an active class (OPEN /
  OAUTH-GATED / KEY-GATED) are MAJOR re-promotion leads, never automatic moves.
- Every inactive class (WAF-BLOCKED / RATE-LIMITED / UNREACHABLE /
  TEMPORARILY DOWN / DEAD / REMOVED) must carry a readable plain-English
  parenthetical reason.

## Out-of-date trap detection

`qa_check.py` prints `enforced_traps` in `qa_summary.json`. Before finishing,
diff that set against the trap numbers in the researcher's
`skills/mcp-endpoint-identity/references/rules.md` and the validator's
`references/rules.md`. A trap enforced downstream but missing from the QA
layer must be reported in the chat: "QA layer does not enforce trap NN" —
an out-of-date auditor flags itself instead of quietly not checking.
