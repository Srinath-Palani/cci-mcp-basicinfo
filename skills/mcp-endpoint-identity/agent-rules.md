<!-- RULES_VERSION: 1.2.0 | Updated: 2026-12-07 -->
# Agent Rules — mcp-endpoint-identity Decision Rulebook (v1.0.0)

> Derived from mcp-basic-info `agent-rules.md` v2.8.0, scoped to the four
> identity attributes (endpoint_url, name, distribution, category). R1–R4 and
> the anti-invention rule are carried over UNCHANGED; the output-shape rule (R5
> here) is rewritten for the frozen 5-column contract. The description rule (R5
> in the parent) is OUT OF SCOPE — this skill writes no Description.

> See SKILL.md for orchestration. **SKILL.md is the orchestrator — this file is
> the decision rulebook. Rules are never duplicated across files.**

## How to Use This File

- Loaded by the SKILL.md research workflow and by each research agent before
  researching a batch.
- One STRICT-ENFORCEMENT block per decision point. Each block: the rule, a
  **Common error** callout, a **Boundary test**, and a **"log the decision in
  evidence"** requirement.
- The frozen 5-column batch output contract is absolute (R5). This skill is
  **no-auth** — it never runs OAuth/DCR/PKCE and never captures
  tool/resource/capability schemas.

---

## Before you write, confirm (one-pass self-check)

1. Name ends in exactly `" MCP"`, `&`/`and` matches the vendor page, no
   `(Unofficial)` / doubled vendor parenthetical.
2. Gateway host → Name carries the gateway prefix (R2); exception host → no
   prefix.
3. Distribution decided per-pack by the underlying vendor (R3), exactly one
   value.
4. endpoint_status from the probe + `WWW-Authenticate` + 403-body, retried
   before DEAD (R4).
5. Output = exactly the 5 contracted columns, nothing added (R5).
6. Category/Distribution both from their closed vocabularies — nothing invented
   (R6), and no placeholder value ("NA"/"Unknown"/"TBD") anywhere.
7. Active file holds only OPEN/OAUTH-GATED/KEY-GATED; every inactive row carries a
   readable reason; non-production hosts are REMOVED (R7).
8. `self_audit.py --live` ran over ALL rows (active AND inactive) and reported no
   MAJOR errors (R8).

---

## R1 — Name waterfall (STRICT — BLOCKER attribute)

Resolve the Name from, **STOP at first confirmed match**:
1. Vendor docs page — the vendor's own name for their MCP server.
2. `/.well-known/mcp/server-card.json` `title` (also `/.well-known/mcp/server.json` `title`).
3. Public registry listing (docker/mcp-registry `server.yaml` `about.title`).

Then normalize: drop a standalone `"Server"`, append `" MCP"` if absent (one
space, uppercase, last token). Wire `serverInfo.name`/`title` is **never** name
evidence — only a mismatch alarm that triggers a re-check.

- **Name authority — ALWAYS the vendor page (absolute):** the Name is written
  exactly as the vendor names the product on their own docs/website pages. This
  holds in EVERY case — single endpoint or many.
- **One vendor page, multiple endpoint URLs → vendor app name as PREFIX + the
  page's own per-endpoint descriptor.** When one vendor page lists several
  endpoint URLs, take the vendor's app name as the fixed prefix, then the
  descriptor the page itself gives each endpoint (Cloudflare → `Cloudflare
  Observability MCP`, `Cloudflare Workers Bindings MCP`…; Pendo → `Pendo US MCP`,
  `Pendo EU MCP`…; Kentico → `Kentico Documentation MCP`, `Kentico Content
  Modeling MCP`). Such rows are never merged and never named from hostname alone.
- **Possessive normalization:** "Asana's MCP server" → `Asana MCP` — the 's is
  grammar, never part of the product name.
- **Place-name fidelity:** abbreviated place names keep the vendor's exact
  spelling and punctuation — "St. Louis", never "St Louis".
- **Common error:** using the wire `serverInfo.name` (e.g. Zoom's 14 servers all
  reporting `zoom/mrg`) as the Name. NEVER — vendor docs + URL path carry
  identity.
- **`&`/`and` (user override):** match the vendor page verbatim. Vendor writes
  `&` (Domain & Company, MotherDuck & DuckDB) → keep `&`. Vendor writes "and" →
  keep "and". Never fold one into the other.
- **Strip:** `(Unofficial)` and doubled vendor parentheticals (`… (Pipeworx)
  MCP`) are distribution signals, not name tokens. Strip possessives and
  parenthesized function names.
- **Allowed special characters in the Name (user rule 2026-12-04 — the ONLY
  specials permitted):** `_` `#` `*` `@` `:` `!` `+` `/` `(` `)` `&` `-`. Vendor
  branding that uses these is kept VERBATIM — `E-Data Now!`, `EasyTrack: Oil &
  Gas`, `E*TRADE`, `C++`, `Yahoo!`, `focus@will`, `@Assist`, `C#`, `TAS_MAP`,
  `N.GAGER*`. Always check the Name against this allowed list and use ONLY these
  (plus letters, digits, space, period, comma, apostrophe) — any other special character (e.g. `;` `$` `%` `^` `~` `` ` `` `|` `<` `>`
  `[` `]` `{` `}` `\`) is rewritten out. The vendor page is the authority: match
  its spelling when the character is in the allowed list. Worked example: `$199 Domains` -> `199 Domains` (the `$` is dropped, never kept as vendor branding). `render_batch.py` enforces this mechanically (strip_disallowed) — but resolve the Name correctly up front.
- **ASCII folding:** accented LETTERS still fold to their base letter (ã→a, ç→c,
  ó→o) and typographic dashes to a plain hyphen; non-Latin scripts use the
  romanized brand name (Клод Кот → Klod Kot). Folding applies to letters/dashes
  only — the allowed special characters above are kept as-is.
- **Boundary test:** `MockMCP` (MCP embedded) and `Model Context Protocol` take
  NO appended suffix. `Asana MCP Server` → `Asana MCP`. Embedded means a letter
  OR digit immediately before `MCP` in the same token — `Action2MCP` (2026-12-07),
  `AgentsMCP`. `MCPaaS` (MCP is the FIRST token) and `80call VOS-MCP` (hyphen
  before MCP) are NOT exceptions: append the suffix (`MCPaaS MCP`).
- **Vendor-verbatim casing (2026-12-07):** keep the vendor's own letter case.
  `agentdatafeed` stays lowercase because the vendor writes it that way (page
  title + H1); do NOT title-case it. Never invent capitalization the vendor does
  not use.
- **`(host)` disambiguator (2026-12-07):** when two rows of ONE product need
  disambiguation, the trailing `(<host>)` marker is allowed — e.g. `AbaPay
  (www.abapays.com) MCP`, `AgentWorld (agentworld-api.beat-side.de) MCP`. It is
  NOT part of the vendor name: when the rows are merged into one, the surviving
  row drops the marker and keeps the plain product name.
- **Log:** record the resolved Name + the source URL/tier in evidence.

## R2 — Gateway prefix (STRICT)

When the endpoint host is a **wrapper gateway serving many unrelated packs**,
`Name = <GatewayPrefix> <pack/tool> MCP`. Prefix evidence comes from the
gateway's own root page/JSON — never wire `serverInfo.name`.

Known-gateway prefix table (extensible — probe the root JSON/title of any NEW
gateway and add it before naming):

| Host | Prefix |
|------|--------|
| `gateway.pipeworx.io` | Pipeworx |
| `api.lazy-mac.com` | Lazymac |
| `api.mcp.ai` | MCP.ai |
| `mcp.apify.com` | Apify |
| `mcp.viridisconservation.com` | Viridis |
| `apim-agentforge-*.azure-api.net` | AgentForge |
| `tooloracle.io` | ToolOracle |
| `feedoracle.io` | FeedOracle |

**Wrapper hosts — name the UNDERLYING product; the wrapper NEVER appears in
the Name (user rule 2026-12-05):**

| Host | Rule |
|------|------|
| `*.usefulapi.io` (BrightHR, Brightpearl, Briox, Bsale, Bsport, BSS, Buddy Punch, Brother POS, Browserbase, Bugsnag, Builder Prime, Buk.ng, Bukku …) | `Name = <Underlying product> MCP` — e.g. `brighthr.usefulapi.io/mcp` → `BrightHR MCP`, NOT `usefulapi BrightHR MCP`. The wrapper's own card says "… MCP by usefulapi"; that "by" is distribution attribution, not a name token. |
| `cotlet.dev` (BrightLocal, Buildertrend, Buildium …) | `Name = <Underlying product> MCP` — e.g. `cotlet.dev/mcp/v1/brightlocal` → `BrightLocal MCP`, NOT `Cotlet BrightLocal MCP`. |

Rationale: the same wrapper family was previously named three different ways
across sub-passes (`usefulapi X MCP`, `UsefulAPI X MCP`, `X MCP`). One rule
per wrapper host keeps the team master consistent. The wrapper identity is
still captured in `distribution` (a third-party wrapper is Community).

**Collision rule (wrapper vs the vendor's own endpoint):** the plain
underlying-product name is used only while the wrapper is the sole endpoint for
that product. When the underlying vendor ALSO has an official endpoint for the
same product (present now or added in a later run), the OFFICIAL row keeps the
plain name and the WRAPPER row is disambiguated as
`<Product> (<wrapper>) MCP` — e.g. official → `BrightHR MCP`, wrapper →
`BrightHR (usefulapi) MCP`; `Buildium MCP` vs `Buildium (cotlet) MCP`. The
validator's dup-name alert fires on the collision, so it is always caught and
handed to a human — never silently shipped as two identical names.

**Exception hosts (no prefix — pure registries / personal proxies):**
`server.smithery.ai`, `nexgendata-mcp-proxy.steve-corbeil.workers.dev`.

- **Brand-joined prefix stays verbatim:** the prefix rule is satisfied when the
  Name STARTS with the prefix token even if the vendor joins it to the next word
  (`ViridisOS MCP`). Never split a one-word brand to force a space.
- **Duplicate-Name guard:** two endpoints resolving to the same bare name must be
  disambiguated with the vendor page's per-endpoint descriptor (AgentReady Store
  Audit MCP vs AgentReady Docs Search MCP). Bare duplicates never ship.
- **Cross-gateway guard:** the Name's vendor token must match the URL host's
  vendor family. A FeedOracle product on `tooloracle.io` → `ToolOracle FeedOracle
  <Product> MCP` + a relationship note in the Endpoint URL evidence.
- **Boundary test:** `gateway.pipeworx.io/gunbroker/mcp` → `Pipeworx GunBroker
  MCP`; `server.smithery.ai/@blockscout/mcp-server/mcp` → `Blockscout MCP` (no
  prefix).
- **Log:** record the prefix + which table row / root-JSON field supplied it.

## R3 — Distribution Type (STRICT)

The "vendor" is the **underlying data/product provider** named by the pack page,
NOT the host serving the bytes. Apply **in order, STOP at first match**, exactly
one value:
1. Is the endpoint hostname the underlying vendor's own domain (the provider
   named in the resolved Name)? → **Official**
2. Do the underlying vendor's official docs describe THIS server, or does an
   official registry list it under that vendor's identity? → **Official**
3. Otherwise — non-vendor domain, vendor docs absent, community listing →
   **Community**

**Gateway/registry fan-out** (pipeworx, smithery, mcp.ai, olyport, apify.actor,
waystation, agishub, doc2mcp, workers.dev proxies): decide **PER PACK** against
the underlying vendor — never one blanket value for the whole host. A
reachable/paid/operated gateway does NOT make a pack Official. `(Unofficial)`
absent is NOT an Official signal. The gateway's OWN house packs (the gateway
company IS the underlying vendor — pipeworx-catalog, Apify's own actors on
mcp.apify.com, ToolOracle/FeedOracle/Viridis/flashalpha own products, a vendor's
own APIM) → **Official** (rule 1).

- **Publisher-vs-vendor:** registry namespace/author ≠ the service vendor →
  Community unconditionally. "One app, many products" → check THIS endpoint's
  publisher, not vendor fame.
- **Common error:** giving a whole gateway one blanket Official/Community.
  Reference outcome (2026-12-03 master): pipeworx 819 Community / 2 Official
  (house tools only).
- **Boundary test:** a Pipeworx-wrapped GBIF pack → Community;
  `pipeworx-catalog` (house) → Official; `mcp.apify.com` Apify's own actor →
  Official.
- **Log:** record which rule (1/2/3) fired + the underlying vendor named.

## R4 — endpoint_status class (STRICT)

**Frozen output vocabulary (2026-12-04, consistency rule):** the rendered CSV
carries EXACTLY one of these 8 classes — `OPEN`, `OAUTH-GATED`, `KEY-GATED`,
`WAF-BLOCKED`, `RATE-LIMITED`, `UNREACHABLE`, `TEMPORARILY DOWN`, `DEAD` —
optionally followed by ONE short parenthetical reason (`DEAD (DNS NXDOMAIN)`,
`TEMPORARILY DOWN (Cloudflare 1042)`). The status cell is NEVER blank and NEVER
free prose. The renderer hard-fails on a blank or out-of-vocabulary status; the
probe sweep's internal `TRANSIENT-DOWN` token is canonicalized to
`TEMPORARILY DOWN` at render, and its other internal classes (`SKIPPED`,
`PROBE-ERROR`, `BLOCKED-SSRF`) must be resolved to a vocabulary class before
render (they are sweep mechanics, not endpoint states).

Classify from the unauthenticated probe, the `WWW-Authenticate` header, and the
403 body:
- `200` → **OPEN** — EXCEPT when the 200 body is a JSON-RPC error whose message is
  an auth error ("Authentication required", "Missing Authorization header",
  "invalid api key", "Unauthorized") → **KEY-GATED** (2026-12-07). A 200 is not
  proof of OPEN; a bare 200 with a non-JSON-RPC body is still OPEN but must carry
  `serverinfo_confirmed=false` for the self-audit to catch it.
- **Protocol-version retry (2026-12-07):** if the server rejects our offered
  version and names one it speaks (`supportedVersions`, "This server speaks
  2025-11-25"), RE-POST ONCE with that version before classifying. A version
  rejection is never a defect of the endpoint.
- **Remapped challenge header (2026-12-07):** read `WWW-Authenticate` OR any
  header ending in `www-authenticate` — AWS API Gateway sends
  `x-amzn-remapped-www-authenticate`. A 401 carrying Bearer there is OAUTH-GATED,
  not KEY-GATED.
- `401/407` with `Bearer` / `resource_metadata` / `oauth` in `WWW-Authenticate`
  → **OAUTH-GATED**; bare 401 (no challenge) → **KEY-GATED**.
- `403`: auth-error body (`MissingAuthenticationTokenException`, `invalid_token`,
  `invalid api key`, …) → **KEY-GATED**; `Bearer`/`resource` challenge →
  **OAUTH-GATED**; otherwise (Cloudflare interstitial) → **WAF-BLOCKED**.
- `402` → **KEY-GATED** (payment-gated — never DEAD).
- `405` on POST initialize → route exists (GET-only SSE) — **never UNREACHABLE**;
  treat as alive.
- `429` → RATE-LIMITED, resolved by retry; a persistent 429 is never
  auto-KEY-GATED.
- Gateway-alive 5xx (502/503/504/522/523/530/1042) → **TEMPORARILY DOWN**
  (≠ DEAD).
- **DEAD only after retry-once** (longer timeout + GET-vs-POST). A 404 +
  platform error page (Vercel `DEPLOYMENT_NOT_FOUND`) IS dead evidence.

- **Plain-English reasons (user rule):** the parenthetical must say WHY in words a
  non-technical teammate understands ("Domain no longer exists", "Vendor removed
  this endpoint", "Deprecated - use <url>"), never a bare code (`1042`, `NXDOMAIN`).
  The renderer rewrites known codes to text; write readable reasons up front.
- **Common error:** labeling a Bearer-challenge 401 as KEY-GATED, or a single
  timeout as DEAD.
- **Boundary test:** 401 + `WWW-Authenticate: Bearer resource_metadata="…"` →
  OAUTH-GATED; bare 401 → KEY-GATED; 402 → KEY-GATED; 405 → alive.
- **Log:** record the HTTP code + the `WWW-Authenticate` value seen.

## R5 — Output shape (STRICT — frozen 5-column contract)

Emit a leading `S.No` serial column (1..N) followed by EXACTLY these 5 columns, in
this order, nothing else added/renamed/reordered:
`S.No, endpoint_status, endpoint_url, name, distribution, category`.

- Description / Pricing / Hosting / TLS / Transport / Deployment / capabilities /
  authentication columns are **OUT OF SCOPE** — they belong to `/mcp-basic-info`,
  never this CSV. Do NOT add such columns.
- **DEAD rows** carry only `endpoint_status` (with reason) + `endpoint_url`;
  `name`/`distribution`/`category` are EMPTY.
- **Boundary test:** a CSV carrying a `description`, `pricing_free`, `tls`,
  `transport`, or `hosting` column is a defect, not a deliverable.
- **Log:** the renderer blocks the write on a contract violation (error, not
  warning).

## R5a — Batch ceiling & sub-pass research (STRICT)

- **Batch ceiling: 70 endpoints** per research batch. Larger inputs are chunked
  into sequential ≤70 batches — never one giant batch. Every run updates the
  SAME fixed-name team masters (`Endpoint_identity_master.csv` +
  `Endpoint_identity_master_inactive.csv`, dedupe key = endpoint_url, newest run
  wins), so a chunked input still yields ONE consistent report pair.
- **Research sub-passes: ≤35 servers each.** The LLM-judgment attributes (name,
  distribution, category) degrade when a single research context carries ~50+
  servers, so `scripts/intake.py` slices every batch into sub-passes of ≤35 and
  each is researched with a fresh context. **No research context may hold more
  than 35 servers.** The sub-pass split governs research grouping ONLY — it never
  splits the output file.
- The probe sweep (Step 1) is deterministic and has no context cost — it runs
  across the whole batch at once; the ≤35 limit applies to Step 2 research only.
- **Common error:** researching a full 70-row batch in one context "to save
  time" — this is exactly the accuracy cliff the sub-pass split exists to avoid.
- **Boundary test:** a 70-row batch is researched as 35 + 35; a 40-row batch as
  35 + 5; a 30-row batch as a single 30 sub-pass.
- **Log:** record how many sub-passes the batch was sliced into.

## R6 — No invented values (STRICT — anti-invention)

Every closed-vocabulary attribute is filled ONLY from its allowed set — never an
invented, synonym, or plural variant.
- **Category** — exactly one of: `File and Document Management`, `Developer and
  Coding Tools`, `Data and Information Retrieval`, `Productivity and
  Communication`. **"Business and Finance", "Business & Finance", "Finance and
  Payments", "Healthcare", "IoT Management" are INVENTED and FORBIDDEN** —
  classify by the tool's FUNCTION into the nearest of the 4.
- **Distribution** (`Official`/`Community`) — same anti-invention rule.
- **Boundary test:** a finance data API → `Data and Information Retrieval`,
  NEVER "Business and Finance".
- **Never fabricate a value (2026-12-07):** `NA`, `N/A`, `Unknown`, `TBD`, `-`,
  `null`, `not determinable` are NOT values — they are a failure to research. If a
  value truly cannot be established, report it as unverifiable with the reason;
  never ship a placeholder, and never copy a similar server's value.
- **Log:** record which allowed value was chosen + why.

## R7 — Inactive rows & non-production hosts (STRICT — 2026-12-07)

The ACTIVE file holds ONLY `OPEN` / `OAUTH-GATED` / `KEY-GATED`. Everything else
is INACTIVE, and every inactive row must carry a readable reason in its status
cell:
- `WAF-BLOCKED` / `RATE-LIMITED` / `UNREACHABLE` — unconfirmed live; keep their
  researched attributes (they are not dead) and move to active only after a later
  re-probe confirms the endpoint.
- `DEAD` / `REMOVED` — no attributes at all; the reason names what happened
  (`DEAD (Domain no longer exists)`, `REMOVED (non-production: sandbox host)`).
- `TEMPORARILY DOWN` — gateway-alive 5xx; keeps its attributes; retried once.

**Non-production hosts:** a host label containing `sandbox`, `preprod`,
`staging`, `stage`, `uat`, `demo` or `qa` is NOT a production endpoint. Exclude it
as `REMOVED (non-production)` unless the VENDOR's own page lists that host as a
production endpoint (then state the vendor page in evidence). It is never left in
the ACTIVE set.

- **Common error:** leaving a sandbox/preprod/UAT row in the active file because it
  answered the probe.
- **Boundary test:** `mcp.sandbox.example.com` answering 200 is still REMOVED
  (non-production); `api.example.com` answering 200 is OPEN.
- **Log:** the host token that fired and the vendor evidence (or its absence).

## R8 — Self-audit before render (STRICT — 2026-12-07)

The validator re-probes only the ACTIVE report. A row moved to INACTIVE is never
identity-validated, so the researcher is the FIRST and sometimes ONLY check for
those rows. Before rendering, run `scripts/self_audit.py` over ALL rows (active and
inactive) with `--live`, and report its MAJOR errors to the user yourself.

- MAJOR errors block the render: out-of-vocabulary status, invented/blank
  distribution or category, placeholder values, DEAD/REMOVED carrying attributes,
  DEAD/REMOVED without a reason, non-production host in the active set,
  `{token}` endpoints, duplicate URLs, reported status ≠ live probe, OPEN without
  `serverInfo`.
- Warnings are reported and queued for human review; they never auto-drop a row.
- **Common error:** trusting the validator to catch an inactive-row mistake. It
  cannot — it never sees that row.
- **Boundary test:** a DEAD row with a name is a major error even though the
  validator's active report would never include it.
- **Log:** the self-audit verdict is part of the chat report for every run.
