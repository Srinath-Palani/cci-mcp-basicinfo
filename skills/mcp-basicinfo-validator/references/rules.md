# mcp-basicinfo-validator — per-category re-verification rules

This file is the rulebook for Phases 3–5. The validator checks claims made by
`/MCP:mcp-basic-info`; these rules mirror that skill's fill rules as *check* rules,
plus the researcher's known failure modes recast as validator traps.

---

## Phase 1 — Load & Parse

**Format detection:**
- 5 columns `Category,Attribute,Status,Evidence / Value,Verification Method` → per-server CSV
- 13 columns `input_name,endpoint_url,name,distribution,pricing_free,pricing_paid,hosting,category,tls,transport,deployment,description,endpoint_status` → batch CSV
- Directory → all per-server CSVs + any batch CSV

**Schema version detection (per-server):**
- 20 rows → v1 (6 categories)
- 43 rows → v2 (11 categories)
- Anything else → schema violation, Phase 2 will enumerate missing/extra/renamed rows

**Batch ↔ per-server mapping:** slug from `endpoint_url` → `<slug>.csv` in same dir.
Per-server emission is OPTIONAL (batch-only is the default output) — a batch row with no
paired per-server CSV is a standalone row: recorded as an INFO note and re-derivation is
skipped for it, NOT a defect. When the per-server CSV IS present, full re-derivation runs.

---

## Phase 2 — Schema & Rule Conformance (scripts/validate.py, deterministic)

1. **Row set & order** — exact attribute names, exact category names, exact order for
   the detected schema version. Any add/remove/rename/reorder = defect.
2. **Name suffix** — `Status` of the Name row ends with `" MCP"` (one space, uppercase,
   last) unless documented exception (MCP embedded in a word / the protocol itself).
3. **Description guards** (v1 & v2):
   - opens with `"{Base} MCP Server enables AI assistants to "` (Base = Name minus `" MCP"`)
   - ends with `"directly into conversational workspaces."`
   - exactly 3 sentences, ≤ 450 chars
   - no placeholder boilerplate ("documented capabilities access", "the server's tools",
     generic fallback strings)
4. **Mutual exclusions:**
   - Distribution Type: exactly one of Official/Community = Yes (or both NA-with-reason)
   - Pricing: exactly one of Free/Paid = Yes (or both NA-with-reason)
   - Tools Operations (v2): at most one row Yes (highest level only)
5. **Status vocabulary** — only: `Yes`, `No`, `Connection Pass – Yes`,
   `Connection Failed, marked based on source: Yes`, `NA`, `BLANK` (handshake only),
   or free text on Name/Description/Category/Endpoint URL/Traffic-name rows.
   Every `NA` carries a reason in Evidence.
6. **Batch re-derivation** — for each batch row with a mapped per-server CSV:
   - `tls` = join of Yes rows in Data Protection (order: TLS 1.3, TLS 1.2, Lower…)
   - `transport` = join of Yes rows in Transport Protocol
   - `deployment` = join of Yes rows in Deployment Approach (order: Local, Container, Remote)
   - `description` = byte-identical to the per-server Description cell
   - `distribution` / `pricing_*` / `hosting` / `category` derived per condensation rules
   - any mismatch = defect (batch rendered from notes, not from per-server CSVs)
   - batch header ≠ exactly the 13 columns = defect

---

## Phase 3 — BLOCKER re-verification (Name & Endpoint URL)

The six endpoint guardrails and four name guardrails from SKILL.md are executed here,
in full, for every server. Outputs per server:

- `endpoint_probe`: classification (OPEN / OAUTH-GATED / KEY-GATED / WAF-BLOCKED / DEAD)
  + transport structure observed (/sse, /mcp) + TLS negotiated versions
- `name_resolution`: waterfall result (docs → server-card → registry) + normalized name

**Verdict mapping:**
- probe classification == reported `endpoint_status` AND resolved name == reported Name → `✓ Verified`
- either mismatches → `✗ Wrong` (BLOCKER) with the found value recorded
- endpoint dead after retry AND docs unreachable → `⚠ Unverifiable` + `🔍 Human Review`

**Brotli body-decoding fallback (2026-12-03):** Cloudflare-fronted servers force
`Content-Encoding: br`; the macOS system curl (LibreSSL) cannot decode Brotli, so the
response body arrives garbled and must NEVER be trusted as evidence (a garbled body once
produced false "OPEN-BODY-ODD" reads). When a probe response carries
`Content-Encoding: br`, decode it before reading: fetch to a file and run
`brotli -d -c <file>` (Homebrew `brotli` CLI) as a fallback. If Brotli is unavailable and
the body is unreadable, treat the body as NO evidence (rely on status line + headers, which
are not encoded) — never classify from a garbled body.

---

## Phase 4 — Grounded-source re-verification (per category)

For every row, re-fetch the URL cited in Evidence and confirm (a) the quoted text
appears on the fetched content and (b) it supports the claim. Per-category specifics:

| Category | Re-verification rule |
|---|---|
| Server Info — Description | Quote must appear on cited page; the primary-function sentence must be derivable from THAT server's evidence. Generic sentence with a real-looking quote = `✗ Wrong` (placeholder defect, failure mode #15). |
| Server Info — Category | Taxonomy value must be justifiable from the cited description text; `not determinable` with reason is honest — keep, verify the reason is true. |
| Server Info — Traffic name (v2) | Registry server.yaml name / headers; re-check registry entry exists. |
| Server Info — Handshake name/title (v2) | Live-initialize only. If your re-probe gets an unauthenticated initialize response, compare serverInfo.name/title; if gated, `BLANK` is correct labeling — verify gating is real (401/403 with challenge). |
| Distribution Type | Official ⇒ vendor domain match (endpoint host ∈ vendor domain) OR official registry listing OR vendor docs statement. Community ⇒ third-party. Re-check the mutual exclusion holds against your own finding, not the CSV's. |
| Pricing | Pricing = the SERVER, not the underlying API. Free API key ≠ Free server (trap #10). NA-both-rows with reason is honest. Vendor pricing page that appeared since research date → `🔍 Human Review`. |
| Hosting Provider | SaaS Vendor = vendor-managed endpoint on vendor domain (headers / no PaaS markers). 3rd Party SaaS = platform evidence (vercel.app etc. error pages/headers). GitHub/GitLab/… = ONLY when registry server.yaml or vendor docs explicitly state the host — re-check that citation. |
| Authentication (v2) | Re-run unauthenticated initialize: 401 + `WWW-Authenticate: Bearer resource_metadata=` ⇒ OAuth 2.1 Auth Code + Bearer; AS metadata `client_credentials` ⇒ CC Flow; 401 no challenge + docs patterns ⇒ Bearer/PAT/API Token. Co-occurrence: PAT→Bearer Yes, OAuth→Bearer Yes, STDIO→OAuth No. A changed challenge header since research = `✗ Wrong` + queue. |
| Data Protection | Re-run Probe A uncapped + Probe B `--tlsv1.2` (curl, never Python ssl; never `--tlsv1.3` — client code-4 trap, failure mode #3). BOTH probes always — re-derive each row from the Probe A × Probe B decision matrix (A=1.3/B=1.2 → both Yes; A=1.3/B=fail → 1.3 Yes, 1.2 No; A=1.2/B=1.2 → 1.3 No, 1.2 Yes; neither → Lower/None Yes unless Container=Yes). STDIO ⇒ all No. Container Yes ⇒ Lower/None No. TLS must be independent of the Authentication rows — a TLS Yes resting only on Bearer/OAuth evidence = `✗ Wrong` (TLS-vs-Bearer independence). |
| Transport Protocol | Re-probe `/sse` AND `/mcp` (no short-circuit) + garbage-path control when uniformly 403'd. HTTP/SSE Yes ONLY if dedicated GET /sse non-404/410. StreamableHttp Yes ONLY if POST /mcp accepts initialize (200/401/403). Content-Type never a discriminator (trap #4). **Bare-root rule:** when the Endpoint URL has no `/mcp`/`/sse` path, POST initialize to the URL as given — a JSON-RPC MCP envelope (any status) at the root confirms StreamableHttp and is NOT a defect (never flag a bare-root URL just for lacking a path suffix); still re-probe `/sse` for HTTP/SSE. Source-derived STDIO labeled `Connection Failed…` is acceptable; HTTP/SSE + StreamableHttp must be live-verified — a source-only Yes here = `✗ Wrong`. |
| Tools Operations (v2) | Open: live tools/list annotations. Gated: registry server.yaml dynamic-tools / vendor docs exact tool names — re-fetch and confirm. Highest-level-only exclusivity. |
| Deployment Approach | STDIO Yes ⇒ Local Yes; HTTP transport Yes ⇒ Remote Yes; Container Yes only with a documented container workflow — docker build/run/compose instructions, `smithery.yaml` docker startCommand, or `server.json`/`mcp.json` docker transport config (a bare Dockerfile alone is NEVER sufficient — re-check the citation; a Container Yes backed only by "Dockerfile present" = `✗ Wrong`). |
| Compliance (v2) | Yes requires EXPLICIT vendor statement for THIS MCP server. Vendor-wide program (AWS FedRAMP ≠ ECS MCP FedRAMP) cited as evidence = `✗ Wrong` (trap: wider-program inference). |
| Capabilities (v2) | Open: live initialize capabilities object. Gated: registry/docs evidence with `Connection Failed…` labeling — verify label + citation. |

**Evidence-quality rules (apply to every row):**
- Dead cited link → `⚠ Unverifiable` (unless live probe independently confirms → `✓` with note)
- Quoted text not found on re-fetched page → `✗ Wrong` (fabricated or stale evidence)
- Quote found but does not support the claim → `✗ Wrong`
- Third-party blog/directory as SOLE source for an official fact → `🔍 Human Review`
- `NA`/`not determinable` rows: verify the stated reason is actually true (e.g. page
  really has no pricing mention); a false reason = `✗ Wrong`

---

## Phase 5 — Consistency & false-positive filtering

**Cross-attribute conflict checks:**
- STDIO Yes AND any TLS Yes → conflict
- Remote No AND StreamableHttp Yes → conflict
- OAuth any-flow Yes AND Bearer Token No → co-occurrence violation
- PAT Yes AND Bearer Token No → co-occurrence violation
- HTTP/SSE Yes AND endpoint re-probe shows 410/404 on /sse → live wins → `✗ Wrong`
- Batch contains an endpoint_url with an unresolved `{token}` segment → `✗ Wrong` (placeholder URLs must be dropped at Step 0, logged USER-INPUT-REQUIRED; check discovered_sets.csv names the missing input)
- Duplicate (name, endpoint) pairs across batch rows → `✗ Wrong` (same-server duplicates unresolved)
- Identical Description strings on multiple rows of one vendor WITHOUT relationship evidence in the Endpoint URL cells → flag: either unresolved duplicates or missing consolidation
- Batch row order ≠ input order (after accounting for Step-0 drops and same-server consolidations) → `✗ Wrong`
- Live-probed TLS/transport rows with plain `Yes` status (renderer convention requires `Connection Pass – Yes`) → `✗ Wrong`

**False-positive exclusions (never report these as defects):**
- Honest `Connection Failed, marked based on source: Yes` labeling on gated servers
- `NA` with a true, verified reason
- `BLANK` handshake on a genuinely gated server
- Registry-stale values where the CSV already cites live-probe precedence
- WAF-blocked rows recorded as blocked (not hammered, not failed)
- Identical Descriptions across the CONSOLIDATED rows of one server (same server — expected)
- An alternate-hostname row of a known product whose Endpoint URL evidence explicitly
  states the same-product relationship and its verifiability (that is correct handling,
  not a duplicate)

---

## Validator traps (researcher failure modes recast — always check)

1. WAF 403-no-challenge misread as KEY-GATED (and vice versa via SigV4 body)
2. Single-timeout DEAD verdicts (retry + GET/POST + platform error page rule)
3. `--tlsv1.3` client trap (validator itself must use uncapped Probe A; a report whose
   TLS evidence cites a capped probe = suspect → re-probe)
4. Content-Type used as transport discriminator in Evidence → `✗ Wrong`
5. Missing garbage-path control on uniformly-403 gateways
6. Wire identity (`serverInfo.name`) cited as Name evidence → defect
7. Vendor server-card treated as live evidence instead of source-audit labeling
8. Marketing name vs wire name conflation (Zoom pattern)
9. Pricing guessed "Free" from free API key
10. Registry transport stale vs live 410 — live outranks, both cited
11. Corporate-proxy (Netskope) blocks recorded as server failures
12. Generic/placeholder Description sentences (52/58 shipped empty once — trap #15)
13. Batch description truncated to the primary-function clause (trap #16) — caught by
    Phase 2 byte-identical check
14. Batch columns filled from notes instead of per-server CSVs — Phase 2 re-derivation
15. Handshake name/title filled from source instead of live initialize (live-only
    mandate) — if a gated server shows a value, it's a defect
16. Extra columns in batch CSV / renamed rows — Phase 2 header + row-set checks
17. Bare-root StreamableHttp endpoint (MCP at host root, no `/mcp`/`/sse` suffix) wrongly
    flagged as a defect, OR a bare-root URL marked StreamableHttp = No without POSTing
    initialize to the root — bare-root is a valid mount; probe the URL as given
18. TLS rows contradicted by the Probe A × Probe B matrix (e.g. 1.3 Yes + 1.2 No with no
    failed Probe B cited), or a TLS Yes whose only support is an Authentication row
    (TLS-vs-Bearer independence violated)
19. Container = Yes whose only evidence is "Dockerfile present" (no build/run/compose
    instructions, no smithery.yaml/server.json docker config) — Dockerfile alone is never
    sufficient
20. Placeholder/user-input URLs present as researched rows → `✗ Wrong` (defect). Any
    batch row whose endpoint_url contains an unresolved `{token}` segment
    ({studio}-{game}, {connector_token}, {namespace}, {private_cloud_url} …) should
    never have been researched — the researcher must drop such URLs at Step 0 and log
    them in discovered_sets.csv (set_type USER-INPUT-REQUIRED) with the exact missing
    input named. A live host does NOT redeem a token-gated path; wildcard DNS resolving
    a template host is still a placeholder.
21. Same-server duplicates shipped as parallel rows → `✗ Wrong` (defect). Signals:
    identical (name, transport-pair endpoints) across multiple rows; two hosts of one
    vendor where the vendor's `/.well-known/mcp/server.json` remotes[] lists only one of
    them; identical Descriptions on multiple endpoint rows of one vendor. Correct
    handling (per researcher v2.3): same-host transport pair (/mcp + /mcp/sse) = ONE
    row with the legacy URL in the Endpoint URL evidence; same-product alternate
    hostname = separate row WITH the relationship stated in its Endpoint URL evidence
    (same product / different endpoint / not third-party / verifiability). When
    validating, fetch the vendor server.json remotes[] yourself and check the report
    against it.
22. A 402 Payment Required on initialize read as DEAD → `✗ Wrong`: 402 proves the
    transport endpoint exists (not 404/410); correct class is KEY-GATED
    (payment-gated), and Pricing Paid=Yes is consistent evidence.
23. Batch row order that does not match the input list order (excluding Step-0 drops
    and same-server consolidations) → `✗ Wrong` (order contract). Also check the
    trailing-slash trap: per-server Endpoint URL spelling must equal the
    cleaned_endpoints.csv spelling, or the renderer silently appends unmatched rows
    out of order.
24. TLS/transport rows marked plain `Yes` on a LIVE-probed server, causing the batch
    tls/transport cell to render `NA — no successful handshake` /
    `No confirmed remote transport` → `✗ Wrong` (status-convention defect):
    probe-verified rows must read `Connection Pass – Yes` (renderer joins only that
    exact value).
25. Probe/status facts inside a Description → `✗ Wrong` (desc-probe-leak, 2026-12-01:
    a merged report shipped 23/121 descriptions containing "endpoint refuses requests
    with a 402", "no tools could be enumerated", "deployment deleted", "502 Bad
    Gateway", "Render suspended"…). The Description describes the server's FUNCTION
    (vendor docs / registry / server-card evidence) — never its current reachability
    or auth state. Checked patterns (case-insensitive, `check_desc_probe_leak`):
    HTTP codes (40x/41x/50x/52x/10xx), "refuses requests", "function undocumented",
    "upstream is dead", "endpoint persistently/unreachable", "could not be
    enumerated", "no tools could be", "request-limit", "unrecoverable", "no
    information is recoverable", "no archived or reachable", "deployment is gone",
    "does not resolve", "origin is down", "waf-blocked", "suspended"/"deleted
    service"/"site deleted/not found", "DEPLOYMENT_NOT_FOUND", "Netskope", "NXDOMAIN",
    "all requests 401", "unrouted", "error 1042". Product names legitimately
    containing digits (Klymax402, x402, Seedance 2.0) are whitelisted. The check runs
    on per-server Description rows AND the batch description column. Those facts have
    exactly one home: `endpoint_status`.
26. Attributes present on a DEAD batch row → `✗ Wrong` (dead-attrs): when
    endpoint_status is DEAD, every researched attribute column (name, distribution,
    pricing_free, pricing_paid, hosting, category, tls, transport, deployment,
    description) must be EMPTY. Dead endpoints write only endpoint_status (with the
    dead reason), input_name, and endpoint_url. Gated/blocked-alive rows are exempt —
    they keep source-derived attributes.
27. Pricing NA on a live/gated row → `✗ Wrong` (pricing-na): unfound pricing is
    never NA — it defaults to Free=Yes / Paid=No. NA pricing is reserved for DEAD
    rows (which are blank anyway per trap 26).
28. Category blank / `NA` / "not determinable" on a live/gated row → `✗ Wrong`
    (category-blank): the category must always be classified into the 4-value
    taxonomy (File and Document Management / Developer and Coding Tools / Data and
    Information Retrieval / Productivity and Communication) from the endpoint,
    description function, or vendor homepage — never left unclassified, never a
    category outside the taxonomy.
29. Transport `NA` / "No confirmed remote transport" on a non-dead row whose
    endpoint URL path carries a transport signal → `✗ Wrong` (transport-na,
    2026-12-01 user rule): when the endpoint exists but cannot be probed
    (UNREACHABLE / BLOCKED / WAF-BLOCKED), transport is inferred from the URL
    path — `/sse` → HTTP/SSE; `/mcp` (any depth) or bare root → StreamableHttp —
    rendered with the honest label "… — inferred from endpoint path (/mcp), live
    probe unavailable". Cross-checked against mcp-researcher-skill's live-probe
    discriminators (L15 / Pattern #37); that authenticated tier forbids fallbacks
    (Godwell Rule) — this no-auth tier adds path inference because the
    vendor-authored URL is itself transport evidence. Gated rows are exempt
    (401/402/403 on /mcp already proves StreamableHttp); DEAD rows are exempt
    (no attributes at all).
30. TEMPORARILY DOWN mislabeled DEAD → `✗ Wrong` (transient-not-dead, 2026-12-01
    user rule): a gateway-alive 5xx state (502/503/504/522/523/530/1042, Render
    cold start, Railway "Application failed to respond") is NOT provably dead —
    the report must carry `TEMPORARILY DOWN (…)` for such rows, not DEAD. Rows
    with a TEMPORARILY DOWN / TRANSIENT-DOWN status never enter the DEAD-blank
    regime (trap 26): they keep their source-derived attributes, and the
    pricing/category guards (traps 27/28) still apply to them. Live case:
    a2a-artifact-handoff.onrender.com was DEAD-mislabeled from a Render cold
    start and answered a full initialize on recheck.
31. Batch row order ≠ input order → `✗ Wrong` (batch-order, 2026-12-01 user
    rule): the batch rows must follow the user's input sequence (the order in
    the hidden internal order source / the input list), never alphabetical — the user
    tracks rows against a spreadsheet. The active and dead split files each
    preserve the input sequence. A report whose rows are alphabetically sorted
    when the input was not is an order defect.
32. Special characters in name/description → `✗ Wrong` (special-chars,
    2026-12-01 user rule): the batch CSV is ASCII-only. Accented Latin letters
    must be folded to their plain base letter (ã→a, ç→c, á→a, ó→o) and
    typographic dashes to a plain hyphen — even when the vendor's app text uses
    them (live cases: "Aclimação MCP" / "São Paulo" → "Aclimacao" / "Sao Paulo";
    "Ablakunio Nyílászáró MCP" → "Ablakunio Nyilaszaro MCP"). Non-Latin scripts
    (Cyrillic/CJK) must be replaced with the romanized brand name (Клод Кот →
    Klod Kot; срезAI → SrezAI; parenthetical "(コエカツ)"/"(衍象坊)" dropped when
    the ASCII name is already in the sentence). input_name is exempt (byte-match
    the user's input).
33. Description grammar/shape broken → `✗ Wrong` (desc grammar, 2026-12-02 user
    rule; batch3 live run shipped 132/380 broken descriptions). The mandatory
    3-sentence template is checked mechanically (`check_desc_grammar`):
    (a) sentence-1 verb slot — after "enables AI assistants to" the next token
    must be a VERB phrase stating the function, never a dataset blurb, noun
    list, or possessive ("to query confirmed exoplanets from the NASA Exoplanet
    Archive…", not "to nASA Exoplanet Archive, query confirmed planets…");
    (b) no mangled casing — proper nouns keep vendor-page casing (NASA, DeepL,
    Cornell Lab — never nASA / cornell Lab / deepL);
    (c) no generic sentence-2 boilerplate shared across servers ("querying this
    dataset via the gateway ask tools…" reused for 78 Pipeworx datasets) — line
    2 is written per server from that server's tool evidence;
    (d) no mid-word truncation before "through"; (e) no doubled consecutive
    words ("programmatically programmatically"); (f) no spacing errors (double
    spaces, space before comma/period, missing space after comma). Sub-checks:
    desc-nonverb, desc-casing, desc-nounlist, desc-possessive,
    desc-generic-sent2, desc-truncated, desc-doubled, desc-spacing. Dual-use
    verbs (store, research, shop, archive…) and dot-brands (.prompts) are
    exempt to avoid false positives.
34. Forbidden special characters in name/description → `✗ Wrong`
    (forbidden-chars, 2026-12-02 user rule; amended 2026-12-03 user override):
    parentheses "( )" are the ONLY allowed special bracket characters — colons,
    semicolons, @ # $ % ^ * _ ~ ` | < > [ ] { } \ are all rewritten out. The
    AMPERSAND "&" is ALLOWED (2026-12-03 user override) when the vendor's own
    branding uses it (MotherDuck & DuckDB, Weights & Biases) — match the vendor
    page, do NOT rewrite "&" to "and". Tool names use spaces (ad_reader →
    "ad reader", ask_pipeworx → "ask pipeworx"); "SEC EDGAR:" → "SEC EDGAR";
    "Code::Stats" → "Code Stats"; "@aliases" → "aliases". Hyphens, commas,
    periods, apostrophes, and parentheses are fine. Checked on the batch name +
    description columns.
35. Sensitive phrases in a description → `✗ Wrong` (sensitive-phrase,
    2026-12-02 user rule; live case ElevenFlo): "chapter 11 bankruptcy" and
    similar sensitive wording are never written, even when the server's domain
    is that topic — reword the function without the sensitive term ("research
    US corporate restructuring cases from structured docket data"). Checked
    case-insensitively on the batch description column.
36. Server name repeated in the description body → `✗ Wrong` (name-repetition,
    2026-12-02 user rule; live case "Dussmann das Kulturkaufhaus" 3x in one
    sentence; scale 313/380 batch3 rows): the server name appears exactly ONCE
    — the opener — plus at most once inside the fixed "through the {Vendor}
    platform" template phrase. Sentences 2 and 3 use pronoun subjects ("It
    provides tools for…", "This hosted remote endpoint allows…") and never
    re-state the name. More than 2 occurrences of the name base = defect.
    Checked on the batch name + description columns.
37. "(Unofficial)" in name or description → `✗ Wrong` (unofficial-marker,
    2026-12-02 user rule; live cases Pipeworx pack pages "GunBroker
    (Unofficial)", "Bamboohr (Unofficial)"): the marker is a DISTRIBUTION
    signal, never a name token — it declares the wrapper is not endorsed by the
    underlying vendor, which is exactly what Distribution Type: Community = Yes
    records. Drop it from Name and Description (register form with vendor
    prefix: "Pipeworx GunBroker MCP"); the unofficial status is stated in the
    Distribution evidence cell instead. Checked on per-server Name rows and
    batch name/description columns (case-insensitive).
38. Wrapper-gateway Name missing the gateway prefix → `✗ Wrong`
    (gateway-prefix, 2026-12-03 user rule): a row whose endpoint host is a known
    wrapper gateway (gateway.pipeworx.io→Pipeworx, api.lazy-mac.com→Lazymac,
    api.mcp.ai→MCP.ai, mcp.apify.com→Apify, mcp.viridisconservation.com→Viridis,
    apim-agentforge-*.azure-api.net→AgentForge, tooloracle.io→ToolOracle,
    feedoracle.io→FeedOracle) must have a Name starting with the gateway prefix
    (substring — a brand-joined prefix like "ViridisOS MCP" passes). Prefix
    evidence comes from the gateway's own root page/JSON, never wire
    serverInfo.name. Exception hosts (server.smithery.ai,
    nexgendata-mcp-proxy…workers.dev) keep the tool's own name, no prefix.
39. Doubled vendor parenthetical in a Name → `✗ Wrong` (gateway-dup-paren,
    2026-12-03 user rule): `^<Prefix> … (<Prefix>) MCP$` — a pack page titled
    "GBIF Biodiversity (Pipeworx)" prefixed with Pipeworx becomes "Pipeworx GBIF
    Biodiversity MCP", never "Pipeworx GBIF Biodiversity (Pipeworx) MCP".
    Parenthetical vendor markers are distribution signals, not name tokens.
40. Same Name on distinct endpoints → `✗ Wrong` (dup-name, 2026-12-03 user
    rule): one normalized Name on two or more distinct endpoint URLs is a
    duplicate-name collision — disambiguate at research time with the vendor
    page's per-endpoint descriptor (AgentReady Store Audit vs Docs Search), or
    annotate an intentional regional/product variant. Bare duplicates never ship.
41. Cross-gateway name mismatch → `✗ Wrong` (gateway-mismatch, 2026-12-03 user
    rule): a Name leading with gateway-vendor token A on a host belonging to
    gateway-vendor family B (a FeedOracle product served from tooloracle.io) is
    flagged with the evidence — verify the vendor family; name it
    `HostVendor OtherVendor Product MCP` and note the relationship in the
    Endpoint URL evidence.
42. Doubled word anywhere in the description → `✗ Wrong` (desc-doubled-word,
    2026-12-03 user rule): extends trap 33's opener check to a full-string scan
    for `\b(\w{3,}) \1\b` ("Pipeworx Pipeworx", "directly directly"). Legitimate
    doubled brand tokens (Coc Coc) are whitelisted.
43. Invented category/hosting value → `✗ Wrong` (category-invented /
    hosting-invented, 2026-12-03 user rule): category must be EXACTLY one of the
    4-value taxonomy (File and Document Management / Developer and Coding Tools
    / Data and Information Retrieval / Productivity and Communication) — any
    other value ("Business and Finance", "Finance and Payments", "Healthcare",
    "IoT Management") is INVENTED and forbidden; classify by tool function.
    Hosting must come from the closed hosting vocabulary (SaaS Vendor / 3rd
    Party SaaS / repo hosts). Anti-invention applies to every closed-vocabulary
    attribute.

---

## Report delivery (2026-12-01 user rule — replaces the old file-output rule)

- The FULL validation report — overall verdict, blocker results, per-attribute
  verdict table, Human Review Queue, notes — is rendered IN THE CHAT. The user
  reviews the data with all the information right in the output window.
- NO separate .md report file is written to disk. (Old runs may leave
  validation_*.md files behind — harmless artifacts of the previous rule.)
- If the user reviews and asks to update the report, apply the updates in the
  same session and re-render the report in chat.
- Sub-agents (if parallel re-verification is used) still return compact JSON:
  `{attribute: {verdict, found_value, source_url, note}}` — no prose. The
  compact-JSON rule is about SUB-AGENT returns, not the final report.

## Master-merge convention (2026-12-03 user rule)

When per-batch actives are merged into a master register (master_active.csv /
master_inactive.csv), follow ONE published procedure so future merges are consistent:
- **Dedup by normalized URL** (lowercase scheme+host, trailing-slash-insensitive) — keep
  the first-seen row, drop later duplicates.
- **Gateway-block hosts sorted to the BOTTOM** of the master (all pipeworx rows, then all
  other wrapper-gateway rows, grouped), so hand-reviewed vendor rows stay on top.
- **Each half name-sorted** (the non-gateway top half and the gateway bottom half are each
  sorted by Name), so the register is scannable and diffs are stable.
- **Rename sync:** any Name change applied during merge must sync the description
  name-mentions in the SAME edit, in place — never write a new file or a `.bak` alongside.
  **No backup files ever (2026-12-07 user rule):** fixes are applied in place and every
  change is recorded in a fix log; `.backup_*` copies are never generated.
- **C1 — pre-merge validation gate (2026-12-07):** no batch or master may enter a
  `master_active.csv` without a clean `validate.py --batch` run under the CURRENT
  validator version. The validator version used is recorded in the fix log. Live case:
  Set8 was researched under pre-trap-38 rules and merged unvalidated — 104 name-prefix
  defects shipped to the master.
- **C2 — status-refresh window (2026-12-07):** auth posture drifts fast (14 KEY→OAUTH
  flips and 2 deaths in 4 days on Set8). Any master older than ~72h gets a status-only
  re-probe sweep (`scripts/probe_sweep.py`, one initialize per row) before being called
  "validated-final". A DEAD verdict requires a second confirmation on a LATER DAY before
  the row moves to master_inactive (top-gun lesson: a single-day DEAD was a Vercel pause).


---

## Changelog

### 1.20.0 — 2026-12-07 (Set8 validation session — 498-endpoint full live validation)
- MINOR: **A1 — trap 44 endpoint identity now includes the query string.** Two rows on
  the same host are duplicates only when path-variants AND query strings match. Live
  false positive fixed: `mcp.apify.com?tools=apifmcpfactory/tech-stack-detector` vs
  `?tools=dizzyvinci/building-permit-aggregator` are distinct actors = distinct servers
  behind a query-parameter gateway (Set8 rows 32/316). Decision recorded: such pairs are
  KEPT as two rows, never consolidated.
- MINOR: **A2 — gateway table externalized to `scripts/gateways.json`** (prefix map,
  globs, exceptions, per-gateway distribution class). New gateways registered from the
  Set8 session: `mcp.mcpbundles.com` → MCPBundles, `mcp.olyport.com` → Olyport. An
  unrecognized host carrying ≥5 rows now emits an `[unknown-gateway]` info note
  (never a defect) so it surfaces for table review. validate.py falls back to built-in
  defaults if the JSON is missing/malformed.
- MINOR: **A3 — standalone-rows warning.** When 0 rows pair with a per-server CSV, the
  batch summary now emits `[warn] mechanical re-derivation IMPOSSIBLE: 0/N rows paired`
  instead of silently degrading (live case: Set8 validated with 498/498 standalone rows;
  the tls/transport/deployment/distribution/description re-derivation never ran and the
  report did not say so).
- MINOR: **A4 / trap 45 — gateway-distribution blanket check.** A per-pack gateway host
  with ≥5 rows ALL Official is a defect (distribution must be decided per pack against
  the underlying vendor). Operator-run gateways are exempt — **pipeworx stays Official
  by recorded decision (2026-12-07)**: matches the validated b1–b6 master convention
  (89/89 Official, prefixed names) and pipeworx.io's own root page confirms it operates
  every pack endpoint. Distribution classes live in gateways.json.
- MINOR: **B1–B5 — new hardened Phase-3 probe tool `scripts/probe_sweep.py`.** B1: SSRF
  guard resolves AF_INET only (macOS IPv4-mapped `::ffff:` results falsely flagged
  188/498 endpoints as private). B2: initialize probe follows redirects and records the
  effective final URL (30x → OTHER misclassifications fixed). B3: DEAD requires the
  mechanical retry ladder (POST 10s → GET 30s → DEAD) + a `last_seen` timestamp, so
  platform pauses (top-gun vercel recovered within the hour) are distinguishable from
  real deaths. B4: TLS 1.2/1.3 verified via openssl s_client handshakes (curl
  `--tlsv1.2` timeouts proved meaningless — 6/6 curl-timeout hosts completed openssl
  handshakes). B5: brotli bodies (curl error 61) get a no-redirect fallback and are
  never treated as evidence.
- MINOR: **C1 — pre-merge validation gate (user process rule).** No batch or master may
  enter a `master_active.csv` without a clean `validate.py --batch` run under the
  CURRENT validator version; the validator version used is recorded in the fix log.
  Live case: Set8 was researched 2026-12-03 under pre-trap-38 rules and merged
  unvalidated — 104 name-prefix defects shipped to the master.
- MINOR: **C2 — status-refresh window.** Auth posture drifts fast (14 KEY→OAUTH flips
  and 2 deaths in 4 days on Set8). Any master older than ~72h gets a status-only
  re-probe sweep (one initialize per row, via probe_sweep.py) before being called
  "validated-final". A DEAD verdict requires a second confirmation on a LATER DAY
  before the row moves to master_inactive (top-gun lesson: single-day DEAD was wrong).
- MINOR: **C3 — closed status vocabulary at WRITE time (researcher-side rule).** The
  researcher must never invent status class tokens (Set8 row 132 shipped free-text
  `ALIAS-REDIRECT (…)`). Class token first from the closed vocabulary; annotations go
  in a parenthetical AFTER the token (`KEY-GATED (payment-gated: 402 on initialize)`).
- Tests: 12 unit tests (7 existing + 5 new: A1 query distinction, trap-45 operator
  exemption, trap-45 per-pack blanket flag, A3 warning, A2 unknown-host note).

### 1.19.0 — 2026-12-07
- MINOR: Phase 3 guardrails 12-13 — canonical-endpoint re-check (root/advanced selection by live
  probe, mirrors the researcher's canonical_endpoint rule) and mandatory `--compressed` probing.
  Adds unit tests (tests/test_validate.py) for trap 44, the desc-truncated FP fix and the status vocab.

### 1.18.2 — 2026-12-07
- PATCH: renumber the same-server duplicate check from trap 43 to trap 44 (number collision with
  the category/hosting taxonomy trap). No behavior change.

### 1.18.1 — 2026-12-06
- PATCH false-positive fix (trap 33 / desc-truncated): the truncation regex now
  fires only when the cut-off pattern lands within 40 chars of the description
  END (a true truncation ends the string there). Previously any mid-sentence
  "API through the …" match flagged a complete description (live case: Pipeworx
  Lyrics OVH batch-10 row). No rule change.

### 1.18.0 — 2026-12-06
- NEW trap 44 (`dup-endpoint`; first numbered 43 in error — trap 43 is the category/hosting taxonomy): deterministic same-server duplicate detection in
  batch mode — two rows on the same host whose paths are known variants
  (trailing-slash desync, root vs /mcp, same-mount SSE transport pair, doubled
  /mcp mount) are one server and must be consolidated to one row with the legacy
  URL in the Endpoint URL evidence. Catches renamed duplicates that evade trap 40
  (verified with the 2026-12-06 24-URL dedup pattern test). Cross-host variants
  and path-sibling alternates (/mcp vs /mcp-admin, /api/mcp vs /api/v2/) remain
  Phase-3 agent checks — not decidable offline.

### 1.17.0 — 2026-12-03
- **New traps 38–43** (user rules, post-validation hardening): gateway-prefix
  (38), doubled vendor parenthetical (39), duplicate Name on distinct endpoints
  (40), cross-gateway name mismatch (41), doubled-word full-string scan (42),
  invented category/hosting value (43).
- **Status-vocab check (V1):** endpoint_status class token must be in the closed
  vocabulary (OPEN/OAUTH-GATED/KEY-GATED/WAF-BLOCKED/DEAD/TEMPORARILY DOWN/
  RECOVERED) — validate.py previously read only DEAD/TRANSIENT prefixes and was
  blind to the KEY-vs-OAUTH class.
- **Forbidden-column extension (output contract):** the batch is frozen at 13
  columns; agent-invented tool/resource/authentication attribute columns
  (tools, resources, prompts, authentication, auth, scopes, read, write, delete,
  sampling, detailed_info) are rejected alongside the existing
  capabilities/tools_operations/authentication_detail.
- **False-positive fixes:** trap 34 no longer bans "&" (2026-12-03 override —
  match the vendor page); trap 36 now uses whole-word matching (no
  "Time"→"timezones"), a 3-slot template allowance (opener + "through the
  {base} platform" + "{base} Server"), and strips URL substrings before
  counting; desc-nonverb allowlists dual noun/verb words (file, record, report,
  map, track, scan, query, search); doubled-word checks whitelist the Coc Coc
  brand; a new banned-marketing-word check (specialized/amazing/powerful/super/
  great/excellent/helps) matches whole-word, lowercase-only (proper nouns like
  Great Britain / Great Firewall exempt), brand phrases (Great Question,
  Streamline HQ) exempt.

### 1.16.0 — 2026-12-02
- **Trap 37 (unofficial-marker):** "(Unofficial)" never appears in a name or
  description — it is a distribution signal (the wrapper is not endorsed by
  the underlying vendor), not a name token (user rule; live cases: Pipeworx
  pack pages "GunBroker (Unofficial)", "Bamboohr (Unofficial)"). The register
  name drops the marker ("Pipeworx GunBroker MCP") and Distribution Type:
  Community = Yes carries the meaning, with the status noted in the
  Distribution evidence cell. Checked on per-server Name rows and batch
  name/description columns (case-insensitive).

### 1.15.0 — 2026-12-02
- **Trap 36 (name-repetition):** the server name appears exactly once in the
  description (the opener), plus at most once in the template's "through the
  {Vendor} platform" phrase — any further occurrence is a defect. Sentences
  2/3 use pronouns (It provides… / This hosted remote endpoint allows…).
  Live cases: Dussmann das Kulturkaufhaus 3x, Actimate 6x; 313/380 batch3 rows.

### 1.14.0 — 2026-12-02
- **Trap 34 (forbidden-chars):** parentheses are the only allowed special
  characters in name/description — colons, @, &, _, ::, etc. must be rewritten
  out (user rule; batch3 live cases: "SEC EDGAR:", ad_reader, Code::Stats,
  Agents & Swarms, @aliases).
- **Trap 35 (sensitive-phrase):** "chapter 11 bankruptcy" and similar
  sensitive wording never appear in a description — reworded functionally
  (user rule; live case: ElevenFlo).

### 1.13.0 — 2026-12-02
- **Trap 33 (description grammar/shape):** the batch3 live run shipped 132/380
  broken descriptions (dataset blurbs in the verb slot, mangled casing nASA/
  cornell/deepL, generic sentence-2 boilerplate shared across 78 servers,
  mid-word truncations, doubled words). New mechanical checks: desc-nonverb,
  desc-casing, desc-nounlist, desc-possessive, desc-generic-sent2,
  desc-truncated, desc-doubled, desc-spacing. Verified: all 10 clean reports
  PASS 0 defects; the broken batch3 run FAILs with 189 defects; dual-use
  verbs and dot-brands exempt (no false positives).

### 1.12.0 — 2026-12-01
- **Trap 32 (special-chars):** name/description must be ASCII-only — accents
  folded to base letters, non-Latin scripts replaced with the romanized brand
  name; input_name exempt. Live cases from batches 4 and 5.

### 1.11.0 — 2026-12-01
- **Report delivery changed (user rule):** the validation report + Human Review
  Queue are rendered IN THE CHAT for in-session review — no separate .md file
  is written. Requested updates happen in the same session.

### 1.10.0 — 2026-12-01
- **Trap 30 (transient-not-dead / split-misplaced):** TEMPORARILY DOWN /
  TRANSIENT-DOWN statuses never enter the DEAD-blank regime — in the split
  (dead) report they keep attributes and are exempt from traps 27/28/29
  (deliberately unresearched); a DEAD/transient row in the MAIN report, or an
  active row in the dead report, is a split-misplaced defect (user rule:
  temporarily down is identified separately from dead in the not-active
  report). `basicinfo_merged_*` (the master archive, all rows by design) and
  the 11-column CLEAN report (no status column) are exempt from split checks.
- **Trap 31 (batch-order):** batch rows must follow the user's input order,
  never alphabetical — documented from the 2026-12-01 Excel tracking bug
  (hygiene sweep deleted cleaned_endpoints.csv, the order source).
- **Clean header recognized:** the shareable 11-column report
  (`endpoint_url,name,…,description` — v1 minus endpoint_status/input_name)
  validates instead of being header-rejected; status traps skip, content traps
  (pricing/category) still apply.

### 1.9.0 — 2026-12-01
- **Trap 29 (transport-na):** transport left NA/"no confirmed" on a non-dead row
  whose endpoint path carries a transport signal (/sse or /mcp) is `✗ Wrong` —
  infer from the path, labeled "inferred from endpoint path (…), live probe
  unavailable" (user rule, cross-checked against mcp-researcher-skill L15).
  Canary-tested; all three live reports pass.

### 1.8.0 — 2026-12-01
- **Trap 25 extended:** research-process meta-commentary ("no documentation was
  found", "archived metadata only", "as described by the vendor", "under
  construction", "no verified users", "cannot integrate"…) now also flagged —
  the Description is purely about the endpoint's function, use case, and exposed
  tools, per the catalogue style authority (researcher v2.4,
  references/mcp_server_catalogue.csv).
- **Trap 26 (dead-attrs):** a DEAD batch row carrying any attribute values
  (name/distribution/pricing/hosting/category/tls/transport/deployment/description)
  is `✗ Wrong` — dead endpoints write only endpoint_status + input_name +
  endpoint_url.
- **Trap 27 (pricing-na):** pricing NA on a live/gated row is `✗ Wrong` —
  unfound pricing defaults to Free=Yes/Paid=No.
- **Trap 28 (category-blank):** category blank/NA/"not determinable" on a
  live/gated row is `✗ Wrong` — must be one of the 4-value taxonomy.
- Row-level checks run on EVERY batch row independent of per-server pairing.

### 1.7.0 — 2026-12-01
- **Trap 25 (desc-probe-leak):** probe/status facts (HTTP codes, DNS/probe outcomes,
  enumeration-failure phrases, suspended/deleted language) inside a Description are
  `✗ Wrong` — those facts belong in `endpoint_status` only. Enforced by
  `check_desc_probe_leak` on per-server Description rows, NA-name rows, AND the batch
  description column; product names with legit digits (Klymax402, x402) whitelisted.
  Live case: the 2026-12-01 merged report shipped 23/121 descriptions leaking 402/404/
  502/suspended phrasing (e.g. "(function undocumented; endpoint refuses requests with
  a 402)").

### 1.6.0 — 2026-12-01
- **UNIFIED SCHEMA:** v1 is now 24 rows / 7 categories (core + FastAPI transport +
  Deployment Approach), matching the single retained skill structure (the plugin's
  old 20-row variant is retired; the researcher skill's auth-gated rows — Handshake
  name/title, Traffic name, Authentication, Tools Operations, Compliance,
  Capabilities — are excluded and belong to /mcp-researcher-skill). The legacy
  43-row schema remains readable as "v2 legacy" for validating old batches only.
- **Batch contract:** v1 batch is 13 columns with endpoint_status FIRST and
  deployment before description. deployment re-derivation now runs on BOTH headers
  (both carry the column).
- Deployment fill rule mirrored from the research skill: remote HTTP endpoint
  input ⇒ Remote=Yes, Local/Container=No; Container only from vendor-documented
  docker workflow (never Dockerfile-alone, never GitHub).

### 1.5.0 — 2026-12-01
- **Frozen batch column contract enforced (format-drift defect class):**
  `endpoint_status` must be the FIRST column of any batch; forbidden auth-gated
  columns (capabilities, tools_operations, authentication_detail) must never
  appear. Live case: the 2026-11-30 wave-A run shipped 16 columns including all
  three forbidden ones plus `id` and buried endpoint_status at position 13 —
  four different headers across four runs (10/13/16/12 cols) before this freeze.
- v1 batch header reordered to match: endpoint_status, input_name, endpoint_url,
  name, distribution, pricing_free, pricing_paid, hosting, category, tls,
  transport, description.

### 1.4.0 — 2026-12-01
- **Placeholder/user-input endpoint rule (trap 20):** a batch row whose endpoint_url
  contains an unresolved `{token}` segment is `✗ Wrong` — such URLs must be dropped at
  the researcher's Step 0 and logged in discovered_sets.csv (USER-INPUT-REQUIRED, with
  the exact missing input named). Live host does not redeem a token-gated path;
  wildcard-DNS resolution of a template host is still a placeholder.
- **Same-server duplicate resolution checks (trap 21 + Phase 5 conflicts):** duplicate
  (name, endpoint) pairs, and same-vendor multi-endpoint rows without relationship
  evidence, are `✗ Wrong`. Validator fetches the vendor `/.well-known/mcp/server.json`
  remotes[] itself and checks the report's consolidation against it. False-positive
  exclusion added: identical Descriptions across consolidated rows of ONE server, and
  alternate-hostname rows that DO state the same-product relationship.
- **402 Payment Required classification (trap 22):** 402 on initialize proves the
  endpoint exists — DEAD is `✗ Wrong`; correct class KEY-GATED (payment-gated).
- **Batch order + trailing-slash desync check (trap 23):** batch row order must match
  input order (after Step-0 drops and same-server consolidations); per-server Endpoint
  URL spelling must equal cleaned_endpoints.csv spelling.
- **Status-convention check (trap 24):** live-probed TLS/transport rows must read
  `Connection Pass – Yes` (plain `Yes` makes render_batch.py derive NA/no-transport
  batch cells).

### 1.3.0 — 2026-11-30
- **Added `deployment` to the batch contract** (12→13 columns):
  `…,tls,transport,deployment,description,endpoint_status`. New Phase 2 re-derivation
  check `batch-deployment` (join of Deployment Approach Yes rows, order Local, Container,
  Remote) when the paired per-server CSV is present.
- **Standalone batch mode:** per-server emission is now optional (batch-only is the
  research skill's default output). A batch row with no paired per-server CSV is a
  standalone row — INFO note, re-derivation skipped — NOT a `batch-orphan` defect.
  Re-derivation still runs for every row whose per-server CSV is present. `--batch`
  summary line now reports `N defects, M standalone rows`.
- Deployment Approach fill rule (mirrors research skill): remote HTTP endpoint input
  (HTTP/SSE or StreamableHttp) ⇒ Remote=Yes, Local=No, Container=No; Local/Container only
  evaluated for GitHub-repo inputs (clone/STDIO ⇒ Local; documented docker workflow ⇒
  Container; bare Dockerfile alone never sufficient).

### 1.2.0 — 2026-11-30
- **Aligned Transport / Data Protection / Deployment re-verification with the full
  mcp-researcher-skill method** (agent-rules.md Steps 5.7/5.8/5.10), adding five rule
  deltas that were missing or under-specified:
  - Transport: **bare-root / non-`/mcp` path acceptance** — POST initialize to the
    Endpoint URL as given; a JSON-RPC MCP answer at the host root confirms StreamableHttp
    and is explicitly NOT a defect (covers servers that mount MCP at the root).
  - Data Protection: **Probe A × Probe B decision matrix** for marking each TLS row, and
    the **TLS-vs-Bearer independence** rule (TLS never inferred from Authentication rows).
  - Deployment: Container = Yes now also accepted from `smithery.yaml` docker startCommand
    and `server.json`/`mcp.json` docker transport config — not only README docker
    instructions; a bare Dockerfile alone is still never sufficient.
  - New validator traps #17 (bare-root misflag/underprobe), #18 (TLS matrix / independence
    violation), #19 (Dockerfile-only Container evidence).

### 1.1.1 — 2026-11-30
- **False-positive fixes (found by validating a real 49-server batch):**
  - `Name = NA` (and other status tokens) no longer trigger the name-suffix or
    description-opener checks — NA-with-reason is honest labeling, not a free-text
    name. Description guards for NA names reduce to tail/length/sentence/placeholder
    (new `check_description_na`), never the name-derived opener.
  - Embedded-MCP exception generalized from a 2-string list to a pattern: any name
    containing `MCP` inside a word without a trailing `" MCP"` (e.g. `0nMCP`,
    `MockMCP`) is accepted, matching the research skill's documented exception class.
  - Confirmed a true positive survives: a Name/Description base mismatch
    (`0xHumans Proxy MCP` vs `0xHumans MCP Proxy …`) is still flagged.

### 1.1.0 — 2026-11-30
- **Removed MCP Protocol Version** from the v2 schema (category deleted; 48→43 rows,
  12→11 categories), mirroring the same removal in `/MCP:mcp-basic-info`. The
  `initialize` probe still SENDS a `protocolVersion` offer to complete the handshake,
  but the value is never read back or validated — Protocol Version is out of scope.
- Dropped the Protocol Version mutual-exclusion check and the never-released
  `KNOWN_PROTOCOL_VERSIONS` table from `validate.py`.
- Cross-skill v2 schema verified byte-identical to the research skill (43 rows, same
  categories, same order). Legacy 48-row CSVs are now rejected as schema-invalid
  (intended breaking change for past reports).

### 1.0.0 — 2026-11-30 (initial release)
- Six-phase pipeline: Load/Parse, Schema & Rule Conformance, BLOCKER Name & Endpoint
  re-verification, Grounded-Source re-verification, Consistency & FP filtering, Report.
- Auto-detects v1 (20-row/6-category) and v2 (43-row/11-category) per-server schemas
  and the 12-column merged batch CSV.
- `validate.py` Phase 2: schema/order, name-suffix, description guards (opener/tail/
  3-sentence/≤450/placeholder), mutual exclusions (Distribution, Pricing, Tools
  Operations), Authentication co-occurrence (PAT→Bearer, OAuth→Bearer,
  STDIO→no-OAuth), batch re-derivation (description byte-identical, tls/transport/
  distribution/name/category).
- **Security hardening:** CSV formula-injection sanitization on all echoed cell values;
  symlink rejection; batch path containment (realpath+commonpath); 10 MiB input bound;
  read-only/no-network/no-subprocess; secrets-blocking `.gitignore`.
- Version tracked via `__version__` in validate.py (`--version`) + SKILL_VERSION marker.

