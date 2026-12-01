# Fill Rules — mcp-basic-info (self-contained)

<!-- RULES_VERSION: 2.2.0 | No-GitHub edition + description no-generic-fallback hard rule + batch-CSV description column rule: v2.2 hardens the batch rule — the batch description column is the per-server Description cell copied VERBATIM (full 3 sentences), never the bare primary-function clause. -->

<!-- RULES_VERSION: 2.3.0-v2 | v2-schema edition (43-row/11-category batch with deployment, handshake, auth, compliance rows). v2.3 adds the placeholder/user-input drop rule (no URL with an unresolved {token} segment is researched — logged as USER-INPUT-REQUIRED with exactly what the user must supply), the same-server duplicate-resolution rule (vendor server.json remotes[] is the authoritative same-server map; same-host transport pairs merge; alternate hostnames stay separate rows with relationship evidence), and name-waterfall extension (/.well-known/mcp/server.json title is a vendor-docs-tier source). Builds on v2.2: no-GitHub edition + description no-generic-fallback hard rule + batch-CSV description verbatim rule. -->

## Placeholder / user-input URLs (Step 0 rule — applies BEFORE any research)

Any input URL containing an unresolved template token (`{studio}-{game}`, `{private_cloud_url}`,
`{namespace}`, `{connector_token}`, `{region}`, `{project_id}` …) is **not researched**:

1. **Pure template (no live host)** — drop at Step 0; `discovered_sets.csv` row with
   set_type `USER-INPUT-REQUIRED`, in_input=yes, status `not-researched-placeholder`, and
   an action_needed cell naming exactly what the user must supply (e.g. "needs the user's
   AccelByte studio + game namespace IDs"). Audit row in `intake_report.csv`.
2. **Live host, token-gated path** (host answers probes, `{connector_token}` in the path) —
   drop too: the full endpoint cannot be resolved without user input. Same
   `USER-INPUT-REQUIRED` logging, status `not-researched-needs-user-token`, action_needed
   names the token AND where it comes from (e.g. "per-tenant connector token minted from
   the user's own API key via the vendor link generator at vendor.com/mcp").
3. **Wildcard-DNS trap** — a template host may still resolve and complete TLS
   (`{studio}-{game}.prod.gamingservices.accelbyte.io` connected with TLS 1.3 via wildcard
   DNS). A resolving wildcard is NOT a live endpoint; the URL stays a placeholder.
4. Never research the token-free host root as a substitute for the real per-tenant path.
5. A path containing a version segment (`/mcp/v1`) or a product slug is NOT a placeholder —
   only unresolved `{token}` segments qualify.

## Same-server duplicate resolution (Step 2 rule — before per-server CSVs)

When the input contains multiple URLs that may be ONE server (canonical + legacy transport,
alternate hostname), resolve it — never ship parallel duplicate rows:

1. **Authoritative map**: the vendor's `/.well-known/mcp/server.json` (or server-card)
   `remotes[]` lists the canonical streamable-http URL and the legacy sse URL of ONE server.
   Fetch it whenever one vendor has multiple input URLs. (Live case: ObligationSign's
   server.json documented `mcp.obligationsign.com/mcp` (streamable-http) +
   `mcp.obligationsign.com/mcp/sse` (sse) as the two remotes of one server, "AGTS MCP
   Server" — while `agts-mcp.obligationsign.com` was NOT in remotes and its host was dead.)
2. **Same host, transport pair** (`/mcp` + `/mcp/sse`, or `/mcp` + `/sse`) = ONE research
   unit: keep the canonical URL, note the legacy URL in the Endpoint URL evidence
   (multi-transport convention). Transport-pair matching must look at the `/sse` SUFFIX at
   any path depth, not only host-root `/sse`.
3. **Same product, alternate hostname** = separate row (never auto-merged), but the
   Endpoint URL evidence cell MUST state the relationship: same product / different
   endpoint / not third-party / whether alias-vs-independent-deployment is verifiable
   (dead host → unverifiable; cite the shared OAuth realm or registry name as the
   same-product evidence, labeled `marked based on source`).
4. **Identical descriptions across rows of different servers are a defect**; identical
   descriptions across consolidated rows of ONE server are expected (same server).
5. STEP 4 checks: no duplicate (name, endpoint) pairs in the batch; every same-vendor
   multi-URL input has been through the same-server check.

## Server Info

### Name
Format contract: **`<Vendor/Descriptor> MCP`** — reference file `mcp_server (2).csv`
(668 servers; 666 names end with the literal suffix " MCP"). The name is the vendor
identity (+ optional functional descriptor), then a single space, then uppercase "MCP"
as the FINAL token. Nothing after "MCP" — no "Server", no "App", no version.

Vendor-docs waterfall (STOP at first confirmed match):
1. Vendor docs page — the vendor's own name for their MCP server
2. `/.well-known/mcp/server-card.json` title field (also `/.well-known/mcp/server.json`
   `title` — same tier: vendor-served, pre-auth, provenance-labeled)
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
- Never use the wire `serverInfo.name` for this row — wire identity is not collected in
  this skill at all (it sits behind auth on most servers and belongs to an authenticated tier).
  The vendor-docs waterfall above is the only source for Name.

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
- Merged batch CSV: carries every attribute provable WITHOUT authentication, condensed
  (input_name, endpoint_url, name, distribution, pricing_free, pricing_paid, hosting,
  category, tls, transport, description,
  endpoint_status). Hard rule: a batch column must be fillable on every server —
  open or gated — from unauthenticated evidence. protocol_version, tools_ops and
  capabilities are excluded (their ground truth needs a successful handshake);
  they live only in the per-server CSV. Every batch cell is derived from the
  finished per-server CSV — never from intermediate notes. The description column
  must carry the **SAME FULL 3-SENTENCE DESCRIPTION as the per-server CSV's
  Description row — copied VERBATIM, character for character.** It is NOT the
  primary-function clause alone, NOT a summary, NOT a truncation — the batch
  column and the per-server Description cell must be identical strings (both open
  with "{Base} MCP Server enables AI assistants to ", both end with the fixed tail
  "directly into conversational workspaces."). The build step MUST mechanically
  diff every batch description against its per-server CSV Description cell before
  writing the batch file; any mismatch = regenerate that batch row from the
  per-server cell. Same derive-and-diff discipline applies to every other
  condensed column.
  (Added after a live run shipped the batch column as the bare primary-function
  clause, some rows truncated at ~120 chars, because this rule read "the SAME
  server-specific primary function".)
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
- Echo the input URL verbatim — the EXACT spelling the user supplied (including a trailing slash or its absence). render_batch.py orders rows by matching this URL against cleaned_endpoints.csv; a re-spelled URL (host-root slash added/dropped, /api/mcp/ normalized) desyncs the batch order — keep both spellings identical.
- Multi-transport convention: `https://host/mcp (StreamableHttp), https://host/sse (SSE)` when both confirmed live.
- Deprecated-endpoint convention: `https://host/mcp (StreamableHttp, current per vendor docs), https://host/sse (SSE, legacy — 410 Gone)` when the input URL is a dead legacy path and the current path is documented.
- Same-server consolidation convention: `https://host/mcp (StreamableHttp, canonical), https://host/mcp/sse (SSE, legacy — same server per vendor server.json)` when the input contained both transport paths of one server — the legacy sibling's URL is recorded HERE, not as a separate batch row.
- Alternate-hostname convention: when this row's host is an alternate/undocumented hostname of a server whose canonical host is a different row, the Evidence cell states the relationship: same product (cite shared OAuth realm / registry name / server.json), different endpoint, not third-party, and whether alias-vs-deployment is verifiable (dead host → unverifiable, `marked based on source`).
- Placeholder/user-input URLs never appear here (dropped at Step 0 — see the Placeholder section above).
- Write-back rule: after a confirmed connection probe, the confirmed URL must appear here.
- STDIO-only servers (no hosted endpoint, discovered from docs) → `N/A`.

## Distribution Type
- Official = Yes when the endpoint is vendor-operated on the vendor's own domain (mcp.asana.com for Asana), or the vendor's official docs describe the server, or an official registry lists it under the vendor's identity. NO GitHub org audit — domain + registry + docs evidence only.
- Community = Yes when the server is a third-party build (vendor docs absent, endpoint on a non-vendor domain, community listing). Mutually exclusive — exactly one Yes.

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

**DECISION ORDER (user rule 2026-12-01 — the two SaaS values are the expected,
endpoint-provable answers for a remote endpoint):**
1. Is the endpoint hostname the vendor's own domain? → **SaaS Vendor = Yes**
2. Is it a platform hostname (vercel.app / onrender.com / workers.dev /
   herokuapp.com / fly.dev / deno.dev …) or a platform error page
   (Vercel DEPLOYMENT_NOT_FOUND)? → **3rd Party SaaS = Yes**
3. GitHub / GitLab / Bitbucket / SourceHut = Yes ONLY when the VENDOR's own
   server.json / server card `repository` field or registry server.yaml
   explicitly states the source host — NEVER via any GitHub/repo lookup
   (incidental vendor citation only; this is a no-GitHub skill). Otherwise No.

| Value | Criteria |
|---|---|
| SaaS Vendor | vendor-hosted/managed endpoint on the vendor's own domain (registry + endpoint host) |
| 3rd Party SaaS | hosted on a third-party platform — provable by endpoint hostname (vercel.app) or platform error pages (Vercel DEPLOYMENT_NOT_FOUND) |
| GitHub | source hosted on GitHub — ONLY when registry server.yaml or vendor docs explicitly state it |
| GitLab | source on GitLab — same evidence standard |
| Bitbucket | source on Bitbucket — same evidence standard |
| SourceHut/Gitea/Gogs | same evidence standard |
Multiple Yes allowed (Grafbase: SaaS Vendor + 3rd Party SaaS — vendor endpoint on Vercel infra). For remote endpoints the batch `hosting` cell is expected to contain SaaS Vendor and/or 3rd Party SaaS; a repo host appears only when the vendor volunteered it.

## Data Protection (TLS)
- Probe A (UNCAPPED — never `--tlsv1.3`/`--tls-max 1.3`, the curl-code-4 client trap;
  and never the Python ssl module — system Python 3.9 OpenSSL can lack TLS 1.3 and
  silently negotiate 1.2 for every host):
  `curl -sv --connect-timeout 5 --max-time 10 https://<url> 2>&1 | grep "SSL connection using"`
  TLSv1.3 found → TLS 1.3 Yes. TLSv1.2 found → TLS 1.3 No (1.2 is its max).
- Probe B (floor): `curl -sv --tlsv1.2 --tls-max 1.2 ... | grep "SSL connection using"`
  TLSv1.2 → TLS 1.2 Yes; handshake fails → TLS 1.2 No.
- BOTH probes ALWAYS run — no short-circuit (a server can support both).
- STDIO-only → all three rows No.
- Both probes timeout → all No + Evidence `unreachable`. Host alive but app dead
  (404 + platform error page) → TLS rows still probe the host: cite that TLS is
  host-level, app-level endpoint is dead.
- TLS is negotiated BEFORE any authentication — it never needs credentials, and is
  never inferred from anything else.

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
- Non-exclusive.

## Transport — FastAPI row
- FastAPI = Yes ONLY from live probe evidence: an ASGI/FastAPI signature in the
  response (e.g. `server: uvicorn` / `server: fastapi` header on any probed path).
- No evidence = No. NO source fallback (probe-only row, same as HTTP/SSE and
  StreamableHttp). Never inferred from Python/uvicorn mentions in vendor docs alone.

## Deployment Approach (3)
- **Remote HTTP endpoint input (HTTP/SSE or StreamableHttp alive or gated) ⇒
  Remote = Yes; Local = No; Container = No** — a hosted endpoint is remote even
  if currently dead.
- Container = Yes ONLY from a vendor-documented container workflow (docker
  build/run/compose instructions, `smithery.yaml` docker startCommand, or
  `server.json`/server-card docker transport config) — a bare Dockerfile mention
  is NEVER sufficient. Never fetched from GitHub.
- Local = Yes only for STDIO/local-clone inputs (rare in this skill — input is
  remote URLs).
- Non-exclusive. Batch `deployment` = joined Yes rows (remote endpoints expected
  to render `Remote`).

## Output contract (run directory — hard rule, 2026-12-01)

A finished run leaves the local output folder with EXACTLY TWO deliverables:

1. `basicinfo_YYYY-MM-DD.csv` — the merged batch
2. `combined_all_attributes_YYYY-MM-DD.csv` — the long format (1 row per attribute)

Everything else the run produced (per-server CSVs, cleaned_endpoints.csv,
intake_report.csv, discovered_sets.csv, intake_summary.json, probe_results.json,
endpoint_status.json, per_server/, the wide report) is a WORKING INPUT or pipeline
artifact and is DELETED by render_batch.py's run-hygiene sweep after rendering.
Debug escape hatches: `--keep-artifacts` (retain everything), `--keep-per-server`
(retain only per-server CSVs), `--formats batch,wide,long` (also write the wide
report — a written report is kept by the sweep). The validator never depends on
the run's stored probe files — it re-probes live.

## Evidence standard (every attribute)
- Evidence column = source URL/file + the exact quote or probe result that proves the value.
- Status column conventions per SKILL.md.
- Verification Method = short method name (e.g. `Official MCP Registry (server.yaml)`,
  `Vendor Documentation`, `Live Probe (WWW-Authenticate)`, `TLS Probe A (curl uncapped)`,
  `Endpoint Probe (POST /mcp)`).
- Internal Evidence Ledger built during research; never printed to chat.
