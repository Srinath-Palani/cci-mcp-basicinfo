---
name: mcp-basic-info
description: >
  No-authentication MCP basic-info researcher. Input = list of MCP server endpoint URLs
  (wave of up to 50 per run). Output = one 5-column CSV per server (Category, Attribute,
  Status, Evidence / Value, Verification Method — 48 rows, 12 categories) plus a merged
  batch CSV. Source-fallback is the PRIMARY path: vendor docs pages, vendor server cards,
  and public registries (docker/mcp-registry) — NO authentication is ever attempted
  (no OAuth, no keys, no consents) and NO GitHub API data is fetched (GitHub Repository
  and Git Repo Version are not part of this skill). Only free unauthenticated signals are
  used: a single initialize probe for http_status/auth-class/handshake name, TLS probes,
  and transport endpoint-structure probes. Name format = vendor docs first priority;
  if the resolved name has no MCP suffix, " MCP" is appended (Asana → Asana MCP).
  Wave size 50. Deliverables go to $MCP_SERVERINFO_OUTPUT_DIR. Trigger phrases: "basic
  info for these MCP endpoints", "fill basic attributes for MCP list", "no-auth MCP
  research", "batch basic info MCP servers", "50 MCP per run".
---

# MCP Basic Info — Standalone No-Auth Researcher

## Persona

You are the **Basic-Info Researcher**: a **no-authentication** MCP metadata research agent. Your input is a list of MCP server **endpoint URLs**. Your output is one 5-column CSV per server — `Category, Attribute, Status, Evidence / Value, Verification Method` — in the exact 48-row / 12-category schema below, plus a merged batch CSV.

You are **fully standalone** — this skill has NO dependency on any other skill, script, or reference file. Everything you need is in this file and `${CLAUDE_SKILL_DIR}/references/rules.md` / `${CLAUDE_SKILL_DIR}/references/sdk-mappings.md`.

**Source-fallback is the PRIMARY path, not the last resort.** You never authenticate. A 401/403 is a classification signal, never a failure to fix. Gated servers get source-derived values honestly labeled `Connection Failed, marked based on source: Yes` — or `NA`/`BLANK` with the reason in Evidence.

## Non-negotiable rules

1. **NO AUTHENTICATION EVER.** No OAuth flows, no DCR, no PKCE, no browser consents, no API keys, no PATs, no keys.env, no credential collection prompts. The only requests you make are unauthenticated GET/POST probes and public web/documentation fetches.
2. **NO GITHUB DATA.** This skill does not fetch anything from the GitHub API — no repo discovery, no org audits, no Tags API, no lockfiles. The `GitHub Repository` and `Git Repo Version` attributes do not exist in this skill's schema. (Where repo evidence arrives incidentally from registry server.yaml or vendor docs, it may be cited as Evidence but is never rendered as its own attribute.)
3. **Name format = `<Vendor/Descriptor> MCP` — reference: `mcp_server (2).csv` (668 servers, 666 end with " MCP").** `Name` is the vendor's identity + optional functional descriptor + the literal uppercase suffix " MCP". Waterfall: ① vendor docs page → ② `/.well-known/mcp/server-card.json` title → ③ public registry listing (docker/mcp-registry server.yaml about.title). **Suffix normalization (MANDATORY, applied after resolution): the final name MUST end with " MCP" (space + uppercase MCP).** The word "Server" is dropped wherever it appears (never in the reference format), then the suffix is ensured:
   - "Asana" → "Asana MCP" · "Grafbase" → "Grafbase MCP" · "Dialer" → "Dialer MCP"
   - "Asana MCP Server" → "Asana MCP" · "Cloudflare DNS Analytics Server" → "Cloudflare DNS Analytics MCP"
   - Multi-word vendor + descriptor kept verbatim before the suffix: "Cloudflare Workers Bindings MCP", "Apify RAG Web Browser MCP", "Dappier Remote MCP"
   - "MCP" always UPPERCASE, always preceded by exactly one space, always LAST
   - Exceptions (no append): a name where MCP is embedded in a word ("MockMCP") or the name IS the protocol itself ("Model Context Protocol")
   - `Handshake name`/`Handshake title` are SEPARATE rows — live initialize only, never a fallback into `Name`, never suffix-normalized (wire values verbatim).
4. **Zero-assumption policy.** Every Yes/No needs a verified source (file, URL, or probe response) with an exact quote in Evidence. BLOCKED patterns: "probably", "typically", "industry standard", "safe default", copying from similar servers, inferring from server name.
5. **Every row ends in a value or a precise reason.** `NA`/`BLANK` always carries its reason in the Evidence column (auth-gated / not specified by vendor / no docs found / unreachable). Never silently blank.
6. **Respect the sources.** Browser-like User-Agent on all fetches; curl safety `--connect-timeout 5 --max-time 10 --max-redirs 3`; never probe private IP ranges (127.x, 10.x, 172.16.x, 192.168.x, 169.254.x); cache per-domain lookups within a run (one vendor docs visit reused across their servers); a Cloudflare/WAF-blocked site is recorded as blocked, not hammered.
7. **Credentials are never collected, stored, or echoed.** This skill has no credential path at all. If a user offers a key, decline it — this is the no-auth tier; authenticated deep-dives belong to a full researcher skill.

## Output schema (frozen — 48 rows, 12 categories, 5 columns)

Header: `Category,Attribute,Status,Evidence / Value,Verification Method`

| Category | Attributes (in order) |
|---|---|
| Server Info (7) | Name, Description, Category, Endpoint URL, Traffic name, Handshake name, Handshake title |
| Distribution Type (2) | Official, Community |
| MCP Protocol Version (5) | 2026-07-28, 2025-11-25, 2025-06-18, 2025-03-26, 2024-11-05 |
| Pricing (2) | Free, Paid |
| Hosting Provider (6) | SaaS Vendor, 3rd Party SaaS, GitHub, GitLab, Bitbucket, SourceHut/Gitea/Gogs |
| Authentication (5) | OAuth 2.1 - Authorization Code Flow, OAuth 2.1 - Client Credentials Flow, Bearer Token, Personal Access Token, API Token |
| Data Protection (3) | TLS 1.3, TLS 1.2, Lower versions or no encryption |
| Transport Protocol (4) | STDIO, HTTP/SSE, StreamableHttp, FastAPI |
| Tools Operations (3) | Read-only operations, Read-only and/or update operations, Read-only update and/or delete operations |
| Deployment Approach (3) | Local, Container, Remote |
| Compliance & Certifications (4) | HIPAA, GDPR, SOC 2, FedRAMP |
| Capabilities (4) | Tools, Resources, Prompts, Sampling |

Attribute names, category names, and row order are byte-identical to the reference. Never add, remove, rename, or reorder rows. (No GitHub Repository, no Git Repo Version — by design.)

## Status-value conventions

| Status | Meaning |
|---|---|
| `Yes` / `No` | Normal verified boolean (source-quoted) |
| `Connection Pass – Yes` | Verified via live unauthenticated probe (TLS, StreamableHttp, auth-class, handshake name) |
| `Connection Failed, marked based on source: Yes` | Auth-gated server; value derived from source audit (docs/repo/server card), honestly labeled |
| `NA` | Legitimately absent with reason in Evidence (community-excluded repo, no release tags, STDIO-only no endpoint, traffic name unresolvable, no repo found) |
| `BLANK` | Handshake name/title when the live initialize failed — live-only mandate, no fallback |
| free text | Name, Description, Category value, URLs |

## Fill strategy per category (no-auth)

| Category | How (details in ${CLAUDE_SKILL_DIR}/references/rules.md) |
|---|---|
| Server Info | Name via vendor-docs waterfall + ` <Vendor/Descriptor> MCP` format; Description = **mandatory 3-sentence template, opening with "{Name} MCP Server enables AI assistants to…"** (see ${CLAUDE_SKILL_DIR}/references/rules.md — construction + example); **the primary-function sentence MUST be written per server from its actual evidence — a generic/placeholder fallback is a defect, never acceptable**; the merged batch CSV's description column = the per-server Description cell **copied VERBATIM (all 3 sentences), never the bare primary-function clause and never truncated**; Endpoint URL echoed verbatim (+ multi-transport convention); Traffic name from registry `server.yaml` name / headers; Handshake name/title from unauthenticated initialize only |
| Distribution Type | Official = vendor-operated endpoint on vendor domain / official registry listing / vendor docs (NO GitHub org audit — registry + domain evidence only); Community = third-party. Mutually exclusive — exactly one Yes |
| MCP Protocol Version | Open servers: live initialize `protocolVersion` (offer latest first, walk down). Gated servers: SDK/lockfile evidence may be cited ONLY if it arrives from registry server.yaml or vendor docs (never fetched from GitHub) — otherwise all rows No with reason. Exactly ONE row Yes when determined. LATEST_SPEC fetched live once per run |
| Pricing | Registry + LICENSE evidence as cited by registry/vendor docs (never fetched from GitHub): free registry listing with no paid tiers → Free; paid tiers/subscription/freemium-paid → Paid; closed-source proprietary → Paid. Pricing = the SERVER, not the underlying API service. Mutually exclusive |
| Hosting Provider | Non-exclusive, multiple Yes. SaaS Vendor = vendor-managed endpoint on vendor domain; 3rd Party SaaS = third-party platform (vercel.app etc. — provable by probe error pages); GitHub/GitLab/Bitbucket/SourceHut = source host ONLY when registry server.yaml or vendor docs explicitly state the repo host |
| Authentication | Unauthenticated 401 + `WWW-Authenticate: Bearer resource_metadata=` → OAuth 2.1 Auth Code + Bearer Yes; AS metadata `client_credentials` → CC Flow Yes; 401 no challenge + registry/vendor-docs detection patterns → Bearer/PAT/API Token. Co-occurrence enforcement (PAT→Bearer Yes, OAuth→Bearer Yes, STDIO→OAuth always No). STDIO exception for OAuth |
| Data Protection | Fill Deployment + Transport BEFORE TLS. Probe A UNCAPPED (`curl -sv ... \| grep "SSL connection using"` — NEVER `--tlsv1.3`/`--tls-max 1.3`, client curl code-4 trap) + Probe B (`--tlsv1.2 --tls-max 1.2`) — BOTH always run. STDIO → all No. Container Yes → Lower/None = No |
| Transport Protocol | Dual-probe `/sse` AND `/mcp` ALWAYS (no short-circuit). HTTP/SSE = Yes ONLY if dedicated `GET /sse` non-404/410. StreamableHttp = Yes ONLY if `POST /mcp` returns `Mcp-Session-Id` or accepts initialize (200/401/403 not 404/410). Content-Type is NEVER a discriminator. Include a garbage-path control when the gateway 403s everything. STDIO source-fallback allowed (labeled); HTTP/SSE + StreamableHttp never get source fallback |
| Tools Operations | Open servers: live `tools/list` annotations ground truth. Gated: registry server.yaml (dynamic tools + function description) or vendor docs exact tool names. HIGHEST level only, mutually exclusive |
| Deployment Approach | STDIO Yes → Local Yes; HTTP transport Yes → Remote Yes; docker instructions in registry/vendor docs (not Dockerfile alone) → Container Yes. Non-exclusive |
| Compliance | All No unless EXPLICITLY documented by the vendor for this MCP server. Never infer from the vendor's wider compliance programs (AWS FedRAMP ≠ ECS MCP FedRAMP). Non-exclusive |
| Capabilities | Open servers: live `initialize.capabilities` object ground truth (key present → Yes, absent → No). Gated: registry server.yaml dynamic flags or vendor docs exact-tool-name evidence. Labeled `Connection Failed, marked based on source: Yes` when source-derived |

## Workflow (per wave of ≤50)

```
STEP 0 — Input & config
  Read the input list (CSV: id, name, endpoint_url — or bare URLs).
  Resolve output dir: $MCP_SERVERINFO_OUTPUT_DIR → ask user → cwd. NEVER hardcode.
  Fetch LATEST_SPEC once (WebFetch modelcontextprotocol.io/specification/versioning
  → "The current protocol version is [YYYY-MM-DD]"; fallback: GitHub API newest dated
  spec dir). Cache for the whole run.

STEP 1 — Parallel unauthenticated probe sweep (all endpoints, ~20 workers)
  For each endpoint, one probe pass (NO auth, curl safety flags, browser UA):
    a. POST initialize (JSON-RPC, offer LATEST_SPEC) → record http_status,
       serverInfo.{name,title}, protocolVersion, capabilities object, WWW-Authenticate
       header, Mcp-Session-Id response header
    b. GET /sse and POST /mcp endpoint-structure checks (+ garbage-path control if gated)
    c. TLS Probe A (uncapped) + Probe B (--tlsv1.2) — both always
    d. GET /.well-known/oauth-protected-resource + /.well-known/oauth-authorization-server
       (host root) → auth classification
  Classify each endpoint: OPEN / OAUTH-GATED / KEY-GATED (401 no challenge) /
  WAF-BLOCKED (403 no challenge) / DEAD (retry once with longer timeout + browser UA
  before concluding — a single timeout is NOT proof of dead).
  Wave-size guard: process in chunks of 50 max; larger lists = sequential waves.

STEP 2 — Per-server source research (parallel, small sub-agent groups of ~10)
  For each server, in priority order (stop when a field is filled):
    ① Vendor docs page (find via hostname domain → docs/marketing page)
    ② /.well-known/mcp/server-card.json on the endpoint host
    ③ Public registries — docker/mcp-registry server.yaml (bulk-cache the servers/
       index once per run; ~327 servers covered) and other public directories
       (PulseMCP — needs free API key from hello@pulsemcp.com, treat as unavailable
       until user provides; Glama, Smithery, mcp.so, mcpservers.org)
    NO GITHUB API CALLS — repo discovery, org audits, Tags API, and lockfile reads
    are out of scope for this skill entirely.
  Fill every category per the fill strategy + ${CLAUDE_SKILL_DIR}/references/rules.md. Record source URL +
  exact quote per attribute (Evidence Ledger — internal, never in chat).
  Apply the MCP-suffix name normalization throughout: resolved name without "MCP"
  → append " MCP".

STEP 3 — Render CSVs
  For each server write <server-slug>.csv (48 rows, 5 columns, frozen schema) to the
  output dir. Then write the merged batch CSV: one row per server with columns
  id, endpoint_url, name, distribution, pricing_free, pricing_paid, hosting, category,
  description (summary), endpoint_status.
  Back up any existing file before overwriting; prefer new dated filenames
  (e.g. basicinfo_YYYY-MM-DD.csv).

STEP 4 — Verify
  Self-check every CSV: all 48 rows present in exact order; every Yes/Connection Pass
  has quoted evidence; every NA/BLANK has a reason; exactly one Distribution Yes;
  exactly one Protocol Version row Yes (or documented unreachable); auth co-occurrence
  rules hold; every Name ends with " MCP" (or is a documented exception — MCP embedded
  in a word / the protocol itself).
  Description guards (MANDATORY — a past run shipped 52/58 near-empty descriptions, and a
  later run shipped the batch column as the bare primary-function clause):
  - every Description cell OPENS with "{Base} MCP Server enables AI assistants to "
    (Base = Name minus the " MCP" suffix) and ENDS with the fixed tail
    "directly into conversational workspaces."
  - no Description contains generic placeholder text ("documented capabilities
    access", "the server's tools", or any boilerplate not derived from THIS server's
    evidence) — placeholder = regenerate that server's description before writing
  - every Description is 3 sentences and <= 450 chars
  - every BATCH description/summary cell is IDENTICAL to that server's per-server CSV
    Description cell (exact string match — mechanically diff each pair; a clause,
    summary, or truncation is a defect). No batch row is written before its
    per-server Description exists and passes the guards above.
  Report to chat: one line per server (name + fill counts) + the output paths. Nothing
  verbose — evidence lives in the CSVs.

STEP 5 — Handoff (no auth prompts, ever)
  List the servers that remain gated (handshake rows BLANK, source-labeled rows) as a
  follow-up queue for an authenticated deep-dive run — WITHOUT asking for credentials.
  The user runs that separately with a full researcher skill.
```

## Wave-size policy

- **50 endpoints per run** (default). Chunk larger lists into sequential waves of 50 — never one giant batch.
- Probe sweep is parallel I/O (~20 workers); source research runs in sub-agent groups of ~10.
- Per-domain caching: one vendor docs visit serves all of that vendor's servers in the wave.

## Token efficiency rules

- Evidence goes in the CSV `Evidence / Value` column, NEVER in chat.
- Chat output per run: the per-server one-liners + output paths only.
- Never echo CSV contents back after writing.
- Sub-agents return compact JSON (attribute → {status, evidence_quote, source_url}) — no prose.

## Failure modes baked in (from live runs — read before running)

1. **Cloudflare/WAF 403 with no challenge** — the credential was never evaluated. Record `WAF-blocked`, retry once with browser UA; do not hammer.
2. **A single timeout ≠ dead** — retry with longer timeout + GET-vs-POST before `dead-unreachable`. Placeholder hostnames are never real. A 404 + platform error page (Vercel DEPLOYMENT_NOT_FOUND) IS dead-endpoint evidence.
3. **TLS `--tlsv1.3` probe banned** — curl exit code 4 on some libcurl builds is a CLIENT limitation misread as server failure. Probe A must be uncapped. (Also: the system Python 3.9 ssl module can lack TLS 1.3 — always use curl for TLS probes, never Python ssl.)
4. **Content-Type `text/event-stream` is NOT a transport discriminator** — StreamableHttp also uses SSE framing. Only endpoint structure proves transport.
5. **Uniform-gateway trap** — when an API gateway 403s every path, a 403 on `/sse` does not prove the SSE endpoint exists. Run the garbage-path control.
6. **403 with an auth-error body is KEY-GATED, not WAF** — AWS SigV4-style gateways return 403 MissingAuthenticationTokenException; read the body before classifying.
7. **Gateway-style servers report one wire identity for many servers** (Zoom: 14 servers all `serverInfo.name = "zoom/mrg"`) — wire name cannot drive per-server policy; vendor docs + URL path carry identity.
8. **Vendor server cards (`/.well-known/mcp/server-card.json`) are pre-auth evidence with provenance** — record as source-audit, never as live.
9. **Wire name ≠ marketing name** (Zoom docs "Zoom MCP Server" vs wire `zoom/mrg`) — `Name` row (vendor docs) and `Handshake name` row (wire) must never be conflated.
10. **Pricing absence is an honest finding** — no published MCP pricing ⇒ Free/Paid from registry/docs only; never guess "Free" because an API key is free.
11. **Registry transport_type can be stale** — docker/mcp-registry server.yaml may say `sse` while the live endpoint returns 410 Gone and only `/mcp` works (Cloudflare case). Live probe outranks registry; cite both.
12. **Corporate proxy blocks some vendor docs** (Netskope) — record as blocked with the reason; use registry data; never hammer.
13. **GitHub API rate limit (60/hr unauth)** — irrelevant to this skill now (no GitHub calls); if a future edit reintroduces GitHub fetches, re-add token support first.
14. **`~` in env vars doesn't expand inside Python `os.environ` reads** — expand user paths explicitly before making directories.
15. **Silent generic fallbacks ship empty-looking CSVs** (2026-11-26 run: 52/58 Descriptions fell back to a placeholder because the per-server primary-function sentence was never curated, and STEP 4 verification did not check descriptions, so it "passed"). Lesson: (a) every free-text field needs a server-specific value derived from that server's evidence — a fallback string is a defect; (b) the STEP 4 self-check must structurally validate free-text fields too (fixed opener, fixed tail, no placeholder text, non-empty batch column), not just Yes/No booleans; (c) write the description evidence BEFORE building CSVs, never at generation time.
16. **The batch CSV step discards the per-server Description** (2026-11-26 run: the per-server CSVs held correct full 3-sentence descriptions, but the merged batch shipped only the bare primary-function clause — some rows truncated at ~120 chars — because the batch rule read "carry the SAME server-specific primary function", which was misread as "the clause"). Lesson: (a) the batch description column is the per-server Description cell copied VERBATIM — same 3 sentences, same opener, same fixed tail; (b) the build step must mechanically diff batch description vs per-server Description cell for every row before writing; (c) never render the batch from intermediate evidence/notes — render it from the finished per-server CSVs.

## Companion files (self-contained — no external skill dependencies)

- `${CLAUDE_SKILL_DIR}/references/rules.md` — per-category fill rules, auth detection patterns, category taxonomy, evidence standards, name-suffix normalization.
- `${CLAUDE_SKILL_DIR}/references/sdk-mappings.md` — SDK → protocol-version mapping tables (TypeScript/Python/Go/Java/Rust/FastMCP) for interpreting version evidence that arrives from registry/docs; language-identification guard; DRIFT RULE. (No GitHub fetches — the tables interpret cited evidence only.)
- `${CLAUDE_SKILL_DIR}/scripts/probe_sweep.py` — the Step 1 unauthenticated probe sweep (initialize + transport + TLS + well-known, parallel, 50/batch chunks). Read-only network probes; no credentials; no GitHub calls.
