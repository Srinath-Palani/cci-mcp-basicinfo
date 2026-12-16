# mcp-endpoint-identity-validator — per-attribute re-verification rules

> Scoped from mcp-basicinfo-validator `references/rules.md` to the four identity
> attributes. The BLOCKER (Name/Endpoint) guardrails, grounded-source rules,
> consistency checks, and the identity-relevant traps are carried over; the
> description/pricing/hosting/TLS/transport/deployment re-verification rows and
> their traps are OUT OF SCOPE (this report has no such columns).

## Phase 1 — Load & Parse

Confirm the report is the frozen 5-column batch CSV with a leading `S.No` serial
column numbered 1..N: `S.No,endpoint_status,endpoint_url,name,distribution,category`.
Legacy five-column input may be audited offline only with an explicit warning;
it is not canonical handoff output. Reject extra/renamed/reordered columns and
short/long rows — this schema has no per-server variant.

## Phase 2 — Schema & Rule Conformance (scripts/validate.py, deterministic)

Always run `scripts/validate.py` first. It checks, with no network:

- Header contract (exactly the 5 columns, order fixed); canonical handoff also
  requires leading `S.No` 1..N. Legacy five-column input is audit-only with an
  explicit warning and fails `--handoff`.
- Name suffix normalization (`" MCP"`, documented exceptions exempt)
- Non-ASCII Names (hard defect — Cyrillic/CJK must be translated/romanized)
- Distribution ∈ {Official, Community}
- Category ∈ the 4-value taxonomy, never blank on a live/gated row
- DEAD rows carry no name/distribution/category
- Endpoint URL has no unresolved `{token}` placeholder
- Duplicate (name, endpoint) pairs; same normalized name on distinct endpoints
  is a defect, not a review-only alert
- With `--name-verdicts reviewer.json`: every row has a structured
  `name_language` / `name_translation_verdict`, the language is English, the
  verdict is `Verified`, and `name_evidence_url` is present

## Phase 3 — BLOCKER re-verification (Name & Endpoint URL)

The endpoint guardrails and name guardrails from SKILL.md are executed here, in
full, for every server. Outputs per server:

- `endpoint_probe`: classification (OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED
  / TEMPORARILY DOWN / DEAD) + reachability observed
- `name_resolution`: waterfall result (docs → server-card → registry) +
  normalized name

**Verdict mapping:**
- probe classification == reported `endpoint_status` AND resolved name ==
  reported Name → `✓ Verified`
- either mismatches → `✗ Wrong` (BLOCKER) with the found value recorded
- endpoint dead after retry AND docs unreachable → `⚠ Unverifiable` +
  `🔍 Human Review`

**Brotli body-decoding fallback:** Cloudflare-fronted servers force
`Content-Encoding: br`; the macOS system curl (LibreSSL) cannot decode Brotli,
so a garbled body must NEVER be trusted as evidence. When a probe response
carries `Content-Encoding: br`, decode it (`brotli -d -c <file>`) before
reading. If Brotli is unavailable and the body is unreadable, treat the body as
NO evidence (rely on status line + headers, which are not encoded) — never
classify from a garbled body.

## Phase 4 — Grounded-source re-verification

For every row, re-fetch the URL cited in the research evidence and confirm (a)
the quoted text appears on the fetched content and (b) it supports the claim.

| Attribute | Re-verification rule |
|---|---|
| Name | Waterfall quote must appear on the cited vendor/registry page; the resolved name (before suffix normalization) must match. Also verify the CANONICAL candidate: H1 + JSON-LD outrank an SEO HTML title, and an input title must be confirmed on the page. A special character triggers an endpoint-mapped AgentAtlas/Glama/Docker recheck; a registry-confirmed concise name outranks a long feature descriptor. A Name justified by the wire `serverInfo.name` = `✗ Wrong`. |
| Distribution | Official ⇒ vendor domain match (endpoint host ∈ vendor domain) OR official registry listing OR vendor docs statement. Community ⇒ third-party. Re-check the per-pack decision against your own finding, not the CSV's. |
| Category | Taxonomy value must be justifiable from the cited description/homepage text; classify by primary function. An invented value (outside the 4) = `✗ Wrong`. |

**Evidence-quality rules (every row):**
- Dead cited link → `⚠ Unverifiable` (unless live probe independently confirms
  → `✓` with note)
- Quoted text not found on re-fetched page → `✗ Wrong`
- Quote found but does not support the claim → `✗ Wrong`
- Third-party blog/directory as SOLE source for an official fact → `🔍 Human
  Review`

## Phase 5 — Consistency & false-positive filtering

**Cross-attribute conflict checks:**
- Batch contains an endpoint_url with an unresolved `{token}` segment →
  `✗ Wrong` (placeholder must be dropped at Step 0)
- Duplicate (name, endpoint) pairs across batch rows → `✗ Wrong`
- Offline/review mode leaves unresolved candidates in the Human Review Queue with
  exit 0. `--handoff` requires structured name verdicts for every researched row
  and fails unresolved same-server candidates or legacy missing-S.No input.
- Exact duplicate `endpoint_url` (query kept) → `✗ Wrong` (`dup-endpoint-url`)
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
new MCP. An unresolved pair FAILS render and validation. The QA layer only
classifies (`dup-role-alias` MAJOR mergeable / `dup-name` BLOCKER) and never
merges itself.


- Sibling rows differing only by an access-role path segment (`/connect`,
  `/account`, `/public`, `/free`, `/lite`, `/app`) → `🔍 Human Review`
  (`role-path-alias`); same name ⇒ drop the alias, keep the direct row
- Official and community deployments of one product sharing the plain Name →
  `✗ Wrong`: the official endpoint keeps `<Product> MCP`; the community row
  needs `<Product> by <Creator> MCP` or `<Provider> <Product> MCP`. Identical
  `serverInfo` is not proof that a hosted copy is Official.
- Batch row order ≠ input order (after Step-0 drops and same-server
  consolidations) → `✗ Wrong`

**False-positive exclusions (never report these as defects):**
- Honest `Connection Failed, marked based on source` labeling on gated servers
- WAF-blocked rows recorded as blocked (not hammered, not failed)
- Same product on different hosts is ONE row: keep only the updated,
  vendor-documented, MCP-verified endpoint. Genuinely different products sharing
  a name go to the user for a naming/drop decision; never silently delete one.
- A documented name-suffix exception (MockMCP, Model Context Protocol)

## Validator traps (identity-relevant failure modes — always check)

> Numbering preserved from the parent validator (traps 20–43) so cross-reference
> stays stable; only the traps that apply to the four identity columns are kept.
> Description/pricing/TLS/transport traps are omitted by design.

1. **WAF 403-no-challenge misread as KEY-GATED** (and vice versa via SigV4 body)
   — read the `WWW-Authenticate` header and the 403 body before accepting the
   reported class.
2. **Single-timeout DEAD verdicts** — retry + GET/POST + platform-error-page
   rule before any DEAD.
3. **Uniform-gateway trap** — missing garbage-path control on a uniformly-403
   gateway.
4. **Wire identity (`serverInfo.name`) cited as Name evidence** → defect,
   EXCEPT trap 52: a per-utility declaration that differs per mount on a
   utility/catalog gateway is the vendor's own utility title and is valid
   evidence (harness clauses stripped).
5. **Marketing name vs wire name conflation** (Zoom pattern) — Name comes from
   the vendor-docs waterfall only.
6. **Corporate-proxy (Netskope) blocks recorded as server failures** → record as
   blocked, not a server defect.
7. **(trap 20) Placeholder/user-input URLs present as researched rows** →
   `✗ Wrong`. Any endpoint_url with an unresolved `{token}` segment should have
   been dropped at Step 0. A live host does NOT redeem a token-gated path;
   wildcard DNS resolving a template host is still a placeholder.
8. **(trap 21) Same-server duplicates shipped as parallel rows** → `✗ Wrong`.
   Fetch the vendor `/.well-known/mcp/server.json` remotes[] yourself: same-host
   transport pairs and same-product alternate hostnames = ONE row, keeping the
   updated vendor-documented MCP-verified endpoint. Genuinely distinct products
   sharing a name require a user decision. **Two detection layers:**
   - **Path-variant / mount-alias (deterministic, `same-server-candidate` check
     + intake `same_server_key`):** URLs sharing a normalized (host,
     meaningful-path) key after stripping transport/version/api scaffolding
     segments (`mcp`, `sse`, `api`, `v1`/`v2`/`v3`, `mcp-server`) — e.g.
     `4bots.net/api/mcp` vs `4bots.net/mcp`, `app.basicops.com/mcp` vs
     `…/mcp/mcp`, `agent.cryptopolitan.com/mcp` vs `…/mcp/sse`, bare root vs
     `/mcp`. A leftover DISTINCT segment (`/mcp-admin` → `admin`) still separates
     genuinely different products on one host, so those are NOT auto-flagged.
   - **Cross-host product alias (NOT URL-detectable):** same product on different
     registrable domains — `agentdocs.eu` vs `getagentdocs.com`,
     `arch-tools-mcp.onrender.com` vs `archtools.dev`, `mcp.usecomposer.com` vs
     `composer.agenticpaywall.com`, `courtlistener.caseyjhand.com` vs
     `courtlistener-mcp.vaquill.ai`. No URL rule can catch these without
     false-positiving distinct products — they are caught by the `dup-name` check
     (same normalized Name on distinct endpoints) + the research-time
     `server.json remotes[]` lookup. Some are legitimately-distinct community
     builds (two CourtListener hosts) — judgment, not auto-drop.
     `dup-name` is a DEFECT, not an alert (2026-12-08 user rule supersedes the
     2026-12-04 alert wording; amended 2026-12-13): same-name different-host
     rows are DUPLICATES — keep only the updated, vendor-documented endpoint
     (verify `api.*` hosts serve MCP, not REST). An unresolved pair FAILS.
9. **(trap 22) A 402 Payment Required on initialize read as DEAD** → `✗ Wrong`:
   402 proves the endpoint exists; correct class is KEY-GATED (payment-gated).
10. **(trap 26) Attributes present on a DEAD batch row** → `✗ Wrong`: when
    endpoint_status is DEAD, name/distribution/category must be EMPTY.
11. **(trap 28) Category blank / NA / "not determinable" on a live/gated row** →
    `✗ Wrong`: category is always classified into the 4-value taxonomy.
12. **(trap 38) Blank or free-prose endpoint_status** → automatic defect: the
    status cell must be exactly one of the frozen 8 classes (OPEN / OAUTH-GATED /
    KEY-GATED / WAF-BLOCKED / RATE-LIMITED / UNREACHABLE / TEMPORARILY DOWN /
    DEAD), optionally `CLASS (short reason)`. Blank, multi-sentence prose, or
    an invented class fails the row (validate.py `status-vocabulary` check).
13. **(trap 30) TEMPORARILY DOWN mislabeled DEAD** → `✗ Wrong`: a gateway-alive
    5xx (502/503/504/522/523/530/1042, cold start) is not provably dead — carry
    `TEMPORARILY DOWN (…)`, keep its attributes.
13. **(trap 31) Batch row order ≠ input order** → `✗ Wrong` (order contract):
    rows must follow the user's input sequence, never alphabetical.
14. **(trap 32) Special characters in name** → `✗ Wrong`: the batch CSV is
    ASCII-only. Accented letters fold to their base letter, typographic dashes
    to a plain hyphen; non-Latin scripts use the romanized brand name.
    (endpoint_url is exempt — byte-match the user's input.)
15. **(trap 37) "(Unofficial)" in the name** → `✗ Wrong`: it is a distribution
    signal, never a name token — drop it and mark distribution Community.
16. **(trap 38) Wrapper-gateway Name missing the gateway prefix** → `✗ Wrong`:
    a known wrapper-gateway host must have a Name starting with the gateway
    prefix (brand-joined prefixes pass). Exception hosts keep the tool's own
    name.
17. **(trap 39) Doubled vendor parenthetical in a Name** → `✗ Wrong`:
    `^<Prefix> … (<Prefix>) MCP$` — strip the parenthetical vendor marker.
18. **(trap 40) Same Name on distinct endpoints** → `✗ Wrong` (DEFECT; amended
    2026-12-08): one normalized Name on two or more distinct endpoint URLs is a
    duplicate-name collision. Names are unique per report. Disambiguate the
    names before shipping (gateway packs: distinguishing tool/content
    descriptor, never a tool count), or consolidate a proven alias (same-host
    access-role path + identical wire identity or tools/list fingerprint) into
    the canonical row. An unresolved same-name group is a validation defect and
    cannot be handed off. **For legacy reports, the review sheet must show BOTH
    endpoints of every duplicate pair** (same name OR same endpoint): the
    removed/alias row plus a `KEPT-CANONICAL` row for the endpoint that stayed.
    No input endpoint is ever lost — it is either in the final report or in the
    review sheet.
19. **(trap 41) Cross-gateway name mismatch** → `✗ Wrong`: a Name leading with
    gateway-vendor token A on a host of gateway-vendor family B is flagged.
20. **(trap 43) Invented category value** → `✗ Wrong`: category must be EXACTLY
    one of the 4-value taxonomy — any other value ("Business and Finance",
    "Finance and Payments", "Healthcare", "IoT Management") is INVENTED and
    forbidden; classify by tool function.
21. **(trap 32 amended 2026-12-10; clarified 2026-12-12) Disallowed special
    character in a name** → `✗ Wrong` (`name-chars` check): NOTHING is default
    in a Name — it is the vendor page title verbatim (registry only as
    fallback); the allowlist FILTERS the source's characters and contributes
    none. The Name allows ONLY these specials — `_` `#` `*` `@` `:` `!` `+` `/`
    `(` `)` `&` `-` — plus letters, digits, and space/period/comma ONLY when
    the source title carries them (St. Louis, Smith, Jones Analytics; never
    defaults), matched to the vendor page (E-Data Now!, EasyTrack: Oil & Gas,
    E*TRADE, C++, Yahoo!, focus@will, C#, TAS_MAP, N.GAGER*). Any other
    special character (`'` `;` `$` `%` `^` `~` `` ` `` `|` `<` `>` `[` `]` `{`
    `}` `\`) is a defect. Strip apostrophes from possessives: `Drivers' Hours
    Calculator` → `Drivers Hours Calculator`; `Martyn's Law Cost` → `Martyns Law
    Cost`. Accented letters still fold to their base letter and typographic
    dashes to a plain hyphen — folding does not strip the allowed specials.
22. **(trap 44) "No duplicates" claimed from the name check alone** → defect in the
    REPORT you write: state which layers ran (exact URL, name+URL, role-path,
    same-server, same-name). A file clean on names and URLs still held two
    role-path siblings with different names (`DFS Studio MCP` / `DFS Studio Free
    MCP`).
23. **(trap 45) Bulk-probe mismatch accepted without a retry** → a mismatch is a
    lead: 9 of 12 in a real 1,967-row run were transient. Re-probe by hand (longer
    timeout, headers, decoded body) before `✗ Wrong`; never copy a probe class
    into a fix list.
24. **(trap 46) Root-URL comparison that drops the query** → false duplicates:
    `mcp.apify.com?tools=…` is 80 distinct endpoints, not one. Compare full URLs.
25. **(trap 47) Non-English Name** → `✗ Wrong` (BLOCKER): an untranslated
    foreign-language descriptor (`Certidao Negativa de Feitos`,
    `Monitor de Precos`, `Mors dag present`, `Muziek maken met AI`) or a
    foreign-language expansion parenthetical (`MPT (Ministerio Publico do
    Trabalho)`). Translate generic descriptors to English; keep brands and
    acronyms (`MPT`, `INPI`, `ANAC`, `Mercado Livre`); drop the expansion
    parenthetical. Connectors translate (`e`/`y` → `and`).
    **Translation is WORD-FOR-WORD (user rule 2026-12-13):** one-to-one word
    mapping in the original word order — no reordering, no smoothing, no words
    added or dropped, no singular/plural edits. Institution names are
    translated in full, not replaced by their acronym. Confirmed case:
    `MCP.ai Conselho Federal de Contabilidade: Cadastro de Profissionais e
    Empresas MCP` → `MCP.ai Federal Council of Accounting: Registry of
    Professionals and Companies MCP` (NOT "Professional and Company Registry");
    `Processo` → `Process` (NOT "Process Lookup").
    **The validator agent must read EVERY Name and judge its language itself.**
    `validate.py`'s foreign-token list is a supplementary signal only — never
    pass a row because no known token matched. A non-ASCII Name is an automatic
    defect. Every row needs a structured `name_language` and
    `name_translation_verdict`; if the final Name equals a non-English source
    title, the verdict is `✗ Wrong`.
26. **(trap 48) Tool count / pack-size annotation in Name** → `✗ Wrong`:
    `2-Tool Pack`, `(7 Tools)`, `(12 Tools incl. HelloWork)`,
    `(part 2, 12 Tools incl. NoFluffJobs)`. The count describes the endpoint's
    tool selection, not the product. Strip it; if stripping creates a same-name
    collision, route to Human Review (trap 40) — never auto-drop.
27. **(trap 49) Missing / inconsistent registry prefix** (extends trap 38) →
    `✗ Wrong`: a known gateway/registry host whose Name does not start with its
    canonical prefix, or a different leading brand than the host family. Table:
    `gateway.pipeworx.io`→Pipeworx, `api.mcp.ai`→MCP.ai,
    `mcp.apify.com`/`*.apify.actor`→Apify, `cotlet.dev`→Cotlet,
    `*.usefulapi.io`→UsefulAPI, `api.universalmcp.app`→Universal MCP,
    `api.superglue.cloud`→superglue, `*.smithery.ai`→Smithery,
    `agent-observatory-sensor.nolimit-observatory.workers.dev`→Open Agent
    Utility Index (the host's own root title). A listing/directory title used on
    only some rows of a host is also a defect. Brand-joined prefixes pass with
    a real product descriptor (`PipeworxMCP Audit MCP`); bare `PipeworxMCP`
    fails because it identifies no product.
    (2026-12-08: this supersedes the earlier no-prefix wrapper rule for
    `usefulapi.io` / `cotlet.dev`.)
28. **(trap 50) Description/harness clause in Name** → `✗ Wrong`:
    `Nautical miles to kilometers, number discarded MCP`,
    `MSSQL IDENTITY integer band, value discarded MCP`,
    `NEL JSON key count, body discarded MCP`. Remove the clause; a comma is
    allowed only when the vendor name genuinely contains one.
29. **(trap 51) Community platform-host attribution missing** → `✗ Wrong`: a
    Community endpoint on a generic platform host (`vercel.app`, `netlify.app`,
    `workers.dev`, `railway.app`, `onrender.com`, `fly.dev`, `pages.dev`,
    `run.app`, `polsia.io`, `supabase.co`, …) whose creator is unknown must be
    named `<Hosting Provider> <Product> MCP` (e.g. `Vercel Jiggicons MCP`,
    `Polsia JestSprout MCP`). If the creator is known: `<Product> by <Creator>
    MCP`. **Never put the creator/host inside brackets.** An Official row keeps
    the plain vendor name. The validator agent judges this per row; a platform
    host alone is not a defect if the deployment is the vendor's own.
30. **(trap 52) Slug-derived utility name on a utility/catalog gateway** →
    `✗ Wrong` (2026-12-09, real incident: 67 of 79 Open Agent Utility Index
    rows). Re-probe initialize on every `/s/<slug>/mcp`-style row and diff the
    reported name against the mount's declared utility title (sole exception
    to the wire-identity ban — a DIFFERENT declaration per mount; strip
    harness clauses per trap 50). Defects: raw slug names (`mph-to-kmh MCP`),
    slug-guessed functions (`Mach Number Conversion` ≠ "Mach number to m/s at
    STP", `Mach-O Magic Bytes` ≠ "Mach-O magic band"), a mount declaring the
    gateway-wide identity but named by slug (`pom-ok` → name by tools/list
    capability, `General Tools`), and identical declared titles shipped
    without slug qualifiers (`MD2 Hex Length (md2-len)` vs `(md2-ok)`). Same
    declared title is NOT same-server evidence — never delete one as a
    duplicate without a fingerprint match.

## Report delivery

The FULL validation report — overall verdict, blocker results, per-attribute
verdict table, duplicate-layers table, Human Review Queue, notes — is rendered IN
THE CHAT. No separate .md file is written.

When the user asks for corrected output, the ONLY files written are
`<stem>_final_validated.csv` and `<stem>_review_needed.csv`, via
`scripts/build_deliverables.py` (contract in SKILL.md, "Output — the two-file
hand-off"). Pass ONE researcher `runN/` folder or its `runN_master.csv`: the
builder selects the master, never the derived batches, and writes to
`runN/validation/` by default. A multi-run report root is rejected as a handoff
input. Standalone non-run CSVs retain beside-input output. Probe/fix working CSVs
stay in an external temporary directory. No `*_corrected`, `*_removed`,
`*_human_review*`, `*_prioritized` or other intermediate file is created in the
report tree; the input CSV is never modified.

## Changelog

### 1.14.0 — 2026-12-13

- Canonical run-master-only handoff under `runN/validation/`; directory input to
  the deliverable builder selects one run master and cannot fan out to batches.

### 1.13.0 — 2026-12-13

- Canonical S.No handoff, strict hosted-HTTP(S) URLs and row widths, recursive
  run-master inventory, status-reason limits, exact name casing/whitespace,
  technical-term foreign-language exclusions, and explicit offline/`--handoff`
  semantics. Probe/deliverable safety and evidence rules synchronized with code.

### 1.11.0 — 2026-12-08

- Registry-only/generic names are hard defects; the gateway prefix must be
  followed by a specific publisher/product/capability.

### 1.10.0 — 2026-12-08

- Special-character names require endpoint-mapped registry evidence under
  `--name-verdicts`; concise registry-confirmed product names outrank long H1
  feature descriptors.

### 1.9.0 — 2026-12-08

- `dup-name` is now a defect in the final report; names are unique per report.
- Non-ASCII Names are hard defects; the validator no longer accepts Unicode
  letters via `isalnum()`.
- Cross-file Name collision check for non-master files.
- Structured per-row `name_language` / `name_translation_verdict` requirement;
  `validate.py --name-verdicts reviewer.json` enforces it.

### 1.8.0 — 2026-12-08

- New Name-quality traps 47–50: non-English Name (foreign descriptor or
  expansion parenthetical), tool-count/pack-size annotation, missing or
  inconsistent registry prefix (supersedes the 2026-12-05 no-prefix wrapper
  rule for `usefulapi.io` / `cotlet.dev`), and description/harness clause.
  `validate.py` implements all four as Name (BLOCKER) defects.

### 1.7.1 — 2026-12-07

- Directory mode skips `*_final_validated.csv` / `*_review_needed.csv` hand-off
  files. `build_deliverables.py` gains `--name-fixes`, `MOVED-INACTIVE`, and a
  small-host-only `MIXED-DISTRIBUTION` rule. Details in SKILL.md "1.7.1 additions".

### 1.7.0 — 2026-12-07

- New defect `dup-endpoint-url`: the same endpoint_url under different names (the
  `dup-name-endpoint` pair check needs matching names). Query kept in the key.
- New Human Review alert `role-path-alias` (`/connect` `/account` `/public` `/free`
  `/lite` `/app` sibling on the same host).
- New `scripts/build_deliverables.py`: the two-file hand-off. Evidence-only
  duplicate removal; `--collapse-by-name` is an explicit operator override;
  transient probe classes never remove a row; statuses change only via a
  re-verified `--status-fixes` list.
- Rules reconciled: same-name-different-endpoint was Human Review in 1.7.0 (it
  was `✗ Wrong` in Phase 5 / trap 40 but an alert in `validate.py` and trap 8).
  **Superseded by 1.9.0: it is now a defect.**
- Traps 44–46 added (duplicate-claim scope, probe-mismatch-is-a-lead, query-dropping
  false duplicates). SKILL.md gains "Duplicate validation policy" and "Probe hygiene".

### 1.3.0 — 2026-12-04

- Fixed `name-suffix` exception hole (mirrors the parent validator): the
  exception regex now matches ONLY "MCP embedded in a word" (a letter
  immediately before MCP — `MockMCP`) or "Model Context Protocol". A name like
  `Pro MCP Documentation` (MCP mid-name, no `" MCP"` ending) is now a
  `name-suffix` defect — previously it passed via the loose exception.
  The researcher's `render_batch.py` now enforces the same rule at render time.
- Directory input: `validate.py <report_dir>` now validates every 5-column
  batch CSV found in the directory (masters + run-numbered pairs alike); any
  FAIL makes the exit code 1. Previously a directory errored out (`not a
  file`) despite the SKILL.md advertising it.

### 1.2.0 — 2026-12-04

- New deterministic check `name-chars`: flags any Name character outside the
  allowed special set (`_ # * @ : ! + / ( ) & -`). Accented letters still fold
  to base letters; the allowed specials are kept verbatim (trap 32 amended).

### 1.1.0 — 2026-12-04

- New deterministic check `same-server-candidate` (+ `same_server_key`): flags
  path-variant / mount-alias duplicate endpoints sharing a normalized (host,
  meaningful-path) key (transport/version/api scaffolding stripped). Backed by a
  matching `DUPLICATE-CANDIDATE` flag in the researcher's `intake.py`. Cross-host
  product aliases stay with `dup-name` + the research-time server.json lookup.

### 1.0.0 — 2026-12-04 (initial release)

- Scoped from mcp-basicinfo-validator to the four identity attributes.
- Deterministic checks: header contract, name-suffix, distribution/category
  vocabulary, status vocabulary, dead-rows-blank, endpoint placeholder,
  duplicate (name,endpoint) pairs, duplicate names (dup-name → Human Review
  Queue alert, never auto-removed, never fails the report).
- Traps carried over: 1–6 (status/name guardrails), 20, 21, 22, 26, 28, 30, 31,
  32, 37, 38, 39, 40, 41, 43. Description/pricing/TLS/transport traps omitted as
  out of scope.

### 1.5.0 — 2026-12-06

- `status-file-placement` check: active files carry only OPEN / OAUTH-GATED /
  KEY-GATED; WAF-BLOCKED / RATE-LIMITED / UNREACHABLE (unconfirmed) go to the inactive
  file with the researcher's `render_batch.py` (user rule 2026-12-06).
- Human Review alerts: `non-prod-host`, `name-case` (lowercase-first WITH
  title-surface proof), `name-case-initial-only` (capital supported only by
  initial position), `host-uniform-distribution`.
- Casing authority (2026-12-15): a Name's letter case may be read ONLY from a
  title surface (H1, JSON-LD `name`, breadcrumb, HTML `<title>`, `og:title`,
  nav/product-card label). Running prose is wording evidence, never casing
  evidence, and sentence-initial / title-initial position proves nothing in
  EITHER direction. Lowercase-first without proof (non-initial title-surface
  observation, or 2+ independent title surfaces) is the DEFECT
  `name-case-unsourced` — Name is a BLOCKER attribute. Evidence travels in the
  `--name-verdicts` sidecar as `name_casing_source` + `name_casing_noninitial`.
- Directory-mode cross-file defects: `duplicate-file`, `cross-file-duplicate-url`.
- Embedded-MCP exception broadened to `[A-Za-z0-9]MCP` (user decision 2026-12-07): a
  DIGIT before MCP in the same token now counts (Action2MCP, vendor spelling kept).
  Names where MCP is the first token or follows a hyphen/space still need the " MCP"
  suffix (MCPaaS -> `MCPaaS MCP`; 80call VOS-MCP -> vendor name `80call Voice Agent MCP`).
  Mirrored in the researcher's render_batch.py.

### 1.6.0 — 2026-12-07

- New `scripts/live_probe.py` — bulk opt-in live re-probe (version retry, GET-vs-POST,
  30 s retry, garbage-path control, optional tools/list fingerprint). `validate.py`
  stays network-free.
- `--resolutions <resolutions.json>`: the researcher's resolve_duplicates.py verdicts
  are accepted. `distinct` (different tools/list fingerprints) keeps both rows and is a
  Human Review note, not a defect; `alias` (a canonical was chosen) makes the alias row a
  `same-server-candidate` defect.
- Bearer challenge read from ANY header ending in `www-authenticate` — AWS API Gateway
  forwards it as `x-amzn-remapped-www-authenticate` (a 401 there was misread KEY-GATED).
- Mirrored in the researcher: probe_sweep.py now retries with the server-named protocol
  version, treats a 200 JSON-RPC auth error as KEY-GATED, records `serverinfo_confirmed`,
  and reads the remapped challenge header.
