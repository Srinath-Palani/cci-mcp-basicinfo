# Fill Rules — mcp-basic-info (self-contained)

<!-- RULES_VERSION: 2.2.0 | No-GitHub edition + description no-generic-fallback hard rule + batch-CSV description column rule: v2.2 hardens the batch rule — the batch description column is the per-server Description cell copied VERBATIM (full 3 sentences), never the bare primary-function clause. -->

## Server Info

### Name
Format contract: **`<Vendor/Descriptor> MCP`** — reference file `mcp_server (2).csv`
(668 servers; 666 names end with the literal suffix " MCP"). The name is the vendor
identity (+ optional functional descriptor), then a single space, then uppercase "MCP"
as the FINAL token. Nothing after "MCP" — no "Server", no "App", no version.

Vendor-docs waterfall (STOP at first confirmed match):
1. Vendor docs page — the vendor's own name for their MCP server
2. `/.well-known/mcp/server-card.json` title field
3. Public registry listing (docker/mcp-registry server.yaml `about.title`; other public directories)

**Suffix normalization (MANDATORY, applied after resolution):**
1. Drop the word "Server" wherever it appears as a standalone designation (it never
   appears in the reference format): "Asana MCP Server" → "Asana MCP";
   "Cloudflare DNS Analytics Server" → "Cloudflare DNS Analytics MCP";
   "Dodo Payments MCP Server" → "Dodo Payments MCP".
2. If the remaining name does not already end with " MCP", append it:
   "Asana" → "Asana MCP" · "Grafbase" → "Grafbase MCP" · "Dappier Remote" → "Dappier Remote MCP"
3. "MCP" is always UPPERCASE, always the last token, always exactly one space before it.
4. Multi-word vendor + functional descriptors kept verbatim BEFORE the suffix:
   "Cloudflare DNS Analytics MCP" · "Cloudflare Workers Bindings MCP" · "Apify RAG Web Browser MCP" ·
   "Norman Finance MCP" · "Mobile Text Alerts MCP"
5. Registry-title → reference-format mapping examples: server.yaml about.title "Cloudflare DNS Analytics"
   (registry) → "Cloudflare DNS Analytics MCP"; "Close MCP Server" (vendor docs) → "Close MCP";
   "Docker Docs" (registry) → "Docker Docs MCP".
6. Exceptions (no append): MCP embedded inside a word ("MockMCP") or the name is the
   protocol itself ("Model Context Protocol").
7. Record both in Evidence: `resolved "Asana" (server.yaml about.title) — normalized to
   "Asana MCP" per name-format contract (mcp_server (2).csv reference)`.
- Never use the wire `serverInfo.name` for this row — that is Handshake name's row.
- The Handshake name/title rows are NEVER suffix-normalized — they report the wire
  values verbatim.

### Description
**Format contract (MANDATORY — exactly 3 lines, server name first, template wording fixed):**
Reference format (from the user's approved examples — Retell AI, SAP LeanIX, Supadata, JumpCloud, Tredict, Superset):

> **Line 1:** `{Name} MCP Server enables AI assistants to {primary function} programmatically through the {Vendor} platform.`
> **Line 2:** `It provides tools for {tool capabilities — gerund phrases}.`
> **Line 3:** `This hosted remote endpoint allows {personas}, and AI agents to integrate {capability summary} directly into conversational workspaces.`

Storage rules:
- The Description cell stores the 3 sentences as **one continuous paragraph** (joined with a single space — CSV-safe, no embedded newlines). Displayed, it reads as the 3-line block of the reference examples.
- **Do NOT reword the template.** The three openings ("…MCP Server enables AI assistants to…", "It provides tools for…", "This hosted remote endpoint allows…") and the fixed tail ("…directly into conversational workspaces.") are FIXED STRINGS. Only the brace placeholders vary per server.

Construction rules:
- **NO GENERIC FALLBACK (hard rule).** The `{primary function}` sentence is written
  PER SERVER from that server's own evidence (live tools/list descriptions, server-card
  description, vendor docs, homepage meta description). If no evidence is found, the
  Description is built from whatever IS known (e.g. "query medical-equipment service
  knowledge through the Service Engineer Academy platform") — never from a canned
  placeholder like "access the server's documented capabilities". A placeholder
  description is a run defect: fix it before writing the CSV. (Added after a live run
  shipped 52/58 near-empty descriptions via a silent fallback.)
- Line 1 ALWAYS opens with the server name: `{Base} MCP Server enables…` — where `{Base}` is the name WITHOUT the " MCP" suffix (never "…MCP MCP Server…"): name "Asana MCP" → "Asana MCP Server enables AI assistants to…"
- The placeholders `{primary function}` / `{tool capabilities}` / `{personas}` / `{capability summary}` / `{Vendor}` VARY from server to server — filled from vendor docs / registry evidence. The template wording itself never changes.
- Primary function = the server's core verbs + domain objects (from vendor docs / registry about.description)
- Line 2 = concrete tool capabilities from docs/registry (3–4 capability phrases joined with commas and "and")
- Line 3 = personas who use the server + a 3–5 word capability summary + the fixed tail "directly into conversational workspaces."
- Hosted/remote endpoints (all in this skill — input is remote URLs): "This hosted remote endpoint allows…"
- STDIO-only servers (rare here): line 3 becomes "This {local/stdio} server allows…" — never fabricate "hosted remote" for a local server.
- Dead endpoints: still describe the server's function (from registry/docs); line 3 keeps "hosted remote endpoint" if the registry documents it as remote — cite registry as source.
- Total ≤ 450 characters. **3 lines stored as ONE continuous paragraph in the CSV cell** (lines joined with a single space — no newlines inside the CSV cell, keeping the CSV valid; visually it reads as the 3-line block when displayed). No installation instructions, no version info, no marketing fluff.
- Merged batch CSV: the description/summary column must carry the **SAME FULL 3-SENTENCE
  DESCRIPTION as the per-server CSV's Description row — copied VERBATIM, character for
  character.** It is NOT the primary-function clause alone, NOT a summary, NOT a
  truncation — the batch column and the per-server Description cell must be identical
  strings (both open with "{Base} MCP Server enables AI assistants to ", both end with
  the fixed tail "directly into conversational workspaces."). The build step MUST
  mechanically diff every batch description against its per-server CSV Description cell
  before writing the batch file; any mismatch = regenerate that batch row from the
  per-server cell. (Added after a live run shipped the batch column as the bare
  primary-function clause, some rows truncated at ~120 chars, because this rule read
  "the SAME server-specific primary function".)
- Evidence cites the source of the capability phrases (vendor docs / registry server.yaml about.description).

### Category
Exactly ONE of these 4 values — never invent:
| Category | When |
|---|---|
| File and Document Management | primary function is file CRUD, document storage, content management |
| Developer and Coding Tools | code, repos, CI/CD, developer workflow |
| Data and Information Retrieval | search, analytics, data querying, monitoring |
| Productivity and Communication | messaging, project management, collaboration |

Choose by the server's PRIMARY tool function. Map registry `meta.category` values
(productivity, crm, payments, analytics, ai, devops, documentation, boating,
communication…) onto the 4-value taxonomy by primary function, citing the registry
category in Evidence.

### Endpoint URL
- Echo the input URL verbatim.
- Multi-transport convention: `https://host/mcp (StreamableHttp), https://host/sse (SSE)` when both confirmed live.
- Deprecated-endpoint convention: `https://host/mcp (StreamableHttp, current per vendor docs), https://host/sse (SSE, legacy — 410 Gone)` when the input URL is a dead legacy path and the current path is documented.
- Write-back rule: after a confirmed connection probe, the confirmed URL must appear here.
- STDIO-only servers (no hosted endpoint, discovered from docs) → `N/A`.

### Traffic name
Resolve in order, record provenance, never fabricate:
1. Proxy/map header conventions (if the environment provides one)
2. Public registry `server.yaml` name field (docker/mcp-registry)
3. Live handshake serverInfo (only if initialize passed)
All exhausted → `NA` with the attempts listed in Evidence.

### Handshake name / Handshake title
- LIVE initialize response only. Unauthenticated initialize passes for ~36% of public servers.
- Gated/dead → `BLANK` + reason in Evidence (`Live initialize failed: 403 ...`).
- NEVER fall back to registry/docs values for these rows (live-only mandate).
- Absent title is normal (optional in spec) — if initialize passed but title absent → `BLANK`, Evidence `initialize passed; serverInfo.title not provided (optional per spec)`.

## Distribution Type
- Official = Yes when the endpoint is vendor-operated on the vendor's own domain (mcp.asana.com for Asana), or the vendor's official docs describe the server, or an official registry lists it under the vendor's identity. NO GitHub org audit — domain + registry + docs evidence only.
- Community = Yes when the server is a third-party build (vendor docs absent, endpoint on a non-vendor domain, community listing). Mutually exclusive — exactly one Yes.

## MCP Protocol Version
- Mark exactly ONE of the 5 rows Yes when determinable.
- OPEN servers: live initialize `protocolVersion` = ground truth. Offer LATEST_SPEC first;
  if the server returns a lower version, that returned value IS the truth; if it returns
  UnsupportedProtocolVersionError, re-offer the highest version from its supported list.
- GATED servers: version evidence ONLY if it arrives from registry server.yaml or vendor
  docs (e.g. a vendor docs page stating the SDK version) — interpret via
  references/sdk-mappings.md, status `Connection Failed, marked based on source: Yes`,
  evidence logs the numeric comparison + `server=X vs latest=Y`.
- No such evidence → all 5 rows No + Evidence `auth-gated; no version evidence in registry/vendor docs; not determinable without auth`.
- LATEST_SPEC: fetch live once per run (WebFetch modelcontextprotocol.io/specification/versioning
  → "The current protocol version is [YYYY-MM-DD]"; fallback GitHub API newest dated spec dir,
  excluding "draft" — this one spec-version fetch is the ONLY permitted GitHub API call).
  Record in evidence. If newer than the mapping tables → DRIFT RULE (references/sdk-mappings.md).

## Pricing
- Pricing = the MCP SERVER, not the underlying API/service (a free server fronting a paid
  API is Free; the API's own pricing is a separate concern).
- Free = Yes: registry entry with free usage described / vendor docs free tier / open-source
  license cited by registry or docs — and no paid tiers for the server.
- Paid = Yes: paid tiers, subscription required for the server, usage-based server billing,
  freemium with paid server features, closed-source proprietary server with paid access.
- Mutually exclusive. Absence of published server pricing + free registry listing → Free
  with the registry citation. Never fetch LICENSE files from GitHub to decide pricing.
- Evidence: registry server.yaml + vendor docs/pricing page URL.

## Hosting Provider (non-exclusive)
| Value | Criteria |
|---|---|
| SaaS Vendor | vendor-hosted/managed endpoint on the vendor's own domain (registry + endpoint host) |
| 3rd Party SaaS | hosted on a third-party platform — provable by endpoint hostname (vercel.app) or platform error pages (Vercel DEPLOYMENT_NOT_FOUND) |
| GitHub | source hosted on GitHub — ONLY when registry server.yaml or vendor docs explicitly state it |
| GitLab | source on GitLab — same evidence standard |
| Bitbucket | source on Bitbucket — same evidence standard |
| SourceHut/Gitea/Gogs | same evidence standard |
Multiple Yes allowed (Grafbase: SaaS Vendor + 3rd Party SaaS — vendor endpoint on Vercel infra).

## Authentication (no-auth detection)
Detection patterns (vendor docs pages, registry server.yaml oauth/headers/config sections, 401/403 probe, AS metadata):
```
API Token: "api key", "api_token", "api_key"
PAT:       "personal access", "pat", "personal token", "personal_access_token"
Bearer:    "Authorization: Bearer", "credentials", "token required"
env:       TOKEN, API_KEY, SECRET, BEARER, AUTH, CREDENTIAL, ACCESS_KEY, PASSWORD
args:      --token, --api-key, --secret, --auth, --bearer, --pat
headers:   Authorization: Bearer, X-API-Key, X-Auth-Token, Close-API-Key, apiKey query param
```
- OAuth 2.1 Auth Code = Yes: 401 + `WWW-Authenticate: Bearer resource_metadata=...` (RFC 9728),
  or `authorization_endpoint` in `/.well-known/oauth-authorization-server` (probe host root),
  or vendor docs describing OAuth sign-in.
- OAuth 2.1 Client Credentials = Yes: `client_credentials` grant in AS metadata/docs,
  `CLIENT_ID`+`CLIENT_SECRET` pairs, "machine-to-machine"/"service account" in docs.
- 402 with an API-key error body = KEY-GATED, API Token Yes (delivery method per body/docs).
- Co-occurrence enforcement (MANDATORY):
  - PAT Yes ⇒ Bearer Yes (PAT rides the Authorization: Bearer header)
  - OAuth (either flow) Yes ⇒ Bearer Yes (OAuth access tokens are Bearer)
  - API Token Yes ⇒ cite the delivery evidence (server.yaml headers / docs / 402 body);
    explicit Bearer delivery → Bearer Yes; X-API-Key/query-param → Bearer No; none found → No.
  - STDIO transport Yes ⇒ both OAuth flows = No ALWAYS.
  - All auth = No ⇒ re-search registry entry + vendor docs before accepting.
- Non-exclusive — multiple Yes allowed.

## Data Protection (TLS)
FILL ORDER: Deployment (→) Transport (→) then TLS.
- Probe A (UNCAPPED — never `--tlsv1.3`/`--tls-max 1.3`, the curl-code-4 client trap;
  and never the Python ssl module — system Python 3.9 OpenSSL can lack TLS 1.3 and
  silently negotiate 1.2 for every host):
  `curl -sv --connect-timeout 5 --max-time 10 https://<url> 2>&1 | grep "SSL connection using"`
  TLSv1.3 found → TLS 1.3 Yes. TLSv1.2 found → TLS 1.3 No (1.2 is its max).
- Probe B (floor): `curl -sv --tlsv1.2 --tls-max 1.2 ... | grep "SSL connection using"`
  TLSv1.2 → TLS 1.2 Yes; handshake fails → TLS 1.2 No.
- BOTH probes ALWAYS run — no short-circuit (a server can support both).
- STDIO-only → all three rows No. Container Yes → Lower/None = No always.
- Both probes timeout → all No + Evidence `unreachable`. Host alive but app dead
  (404 + platform error page) → TLS rows still probe the host: cite that TLS is
  host-level, app-level endpoint is dead.
- TLS never inferred from authentication; independent layers.

## Transport Protocol
- Dual-probe ALWAYS: `GET <host>/sse` AND `POST <host>/mcp`, no short-circuit.
- HTTP/SSE = Yes ONLY if dedicated `GET /sse` non-404/non-410. Content-Type alone NEVER proves it
  (StreamableHttp also SSE-frames its responses).
- 410 Gone on `/sse` = the legacy SSE endpoint is REMOVED — HTTP/SSE No; check `/mcp` for the current path.
- StreamableHttp = Yes ONLY if `POST /mcp` returns `Mcp-Session-Id` response header OR
  accepts the initialize POST (200/401/402/403, not 404/410).
- Uniform-gateway control: when every path returns 403, ALSO GET a garbage path — if it
  also 403s, the 403 proves nothing about `/sse` existence; fall back to registry/docs
  evidence and say so in Evidence.
- Registry `transport_type` is REFERENCE ONLY — live probe outranks it (real case:
  Cloudflare server.yaml says `sse` but live /sse = 410 Gone and /mcp = 401 works).
  When they disagree, cite both in Evidence and mark from the live probe.
- STDIO = Yes from registry/vendor-docs config (`"type": "stdio"`) — source fallback
  ALLOWED for STDIO, labeled `Connection Failed, marked based on source: Yes`.
- HTTP/SSE and StreamableHttp NEVER get source fallback — probe or No.
- FastAPI = Yes from registry/docs evidence or server response headers.
- Non-exclusive.

## Tools Operations
- OPEN servers: live `tools/list` ground truth. `readOnlyHint` true → read-only candidate;
  false → update/delete. Fewer live tools than documented = trust live.
- GATED: registry server.yaml (dynamic tools: true + about.description function wording)
  or vendor docs exact tool names. Decision tree: Read-only get_/list_/search_/query_/
  fetch_/describe_; Update create_/update_/set_/add_/edit_/modify_/push_; Delete delete_/
  remove_/destroy_/archive_/revoke_/cancel_/purge_. External-API calls judged by PURPOSE:
  POST to search returning results = read-only; POST/PUT/DELETE changing remote state =
  update/delete. Vendor scopes (Close: mcp.read/mcp.write_safe/mcp.write_destructive)
  map directly: write_destructive present → highest level.
- Mark the HIGHEST level ONLY. Mutually exclusive. Live annotations always outrank docs.

## Deployment Approach (non-exclusive)
- STDIO Yes ⇒ Local Yes. HTTP/SSE or StreamableHttp Yes ⇒ Remote Yes.
- Container = Yes ONLY with docker build/run/compose instructions in registry entry or
  vendor docs. **Dockerfile presence alone is NEVER sufficient.**
- Vendor-hosted endpoint ⇒ Remote Yes (even if currently dead — cite status).

## Compliance & Certifications
- All four rows No unless the vendor EXPLICITLY documents compliance for THIS MCP server
  (HIPAA BAA, GDPR DPA page, SOC 2 report, FedRAMP marketplace listing).
- NEVER infer from the vendor's wider programs (AWS FedRAMP ≠ ECS MCP FedRAMP; Stripe PCI ≠
  Stripe MCP compliance). Non-exclusive.

## Capabilities
- OPEN servers: live `initialize` capabilities object = ground truth — key present → Yes,
  key absent → No (the server chose not to declare it).
- GATED: registry server.yaml `dynamic` flags, or vendor docs naming exact registered
  tools (backtick-formatted names with descriptions — prose feature lists are NEVER
  sufficient; Dodo Payments docs listing search_docs/read_docs_page/search/execute/
  feedback IS sufficient). Label source-derived Yes as
  `Connection Failed, marked based on source: Yes`.
- No docs/registry evidence → all four rows No + Evidence `auth-gated; no declaration
  evidence in registry/vendor docs; not determinable without auth`.

## Evidence standard (every attribute)
- Evidence column = source URL/file + the exact quote or probe result that proves the value.
- Status column conventions per SKILL.md.
- Verification Method = short method name (e.g. `Official MCP Registry (server.yaml)`,
  `Vendor Documentation`, `Live Probe (WWW-Authenticate)`, `TLS Probe A (curl uncapped)`,
  `Endpoint Probe (POST /mcp)`, `Live Handshake (tools/list)`).
- Internal Evidence Ledger built during research; never printed to chat.
