# Fill Rules — mcp-basic-info (self-contained)

<!-- RULES_VERSION: 2.9.0 | 2026-12-07 hardening: canonical-endpoint selection (root/advanced wins by live probe), closed status vocabulary, same-server render guard; previously 2026-12-03 hardening: (2026-12-03 user override) '&' is ALLOWED in name/description — match the vendor page, never fold to 'and'; new agent-rules.md decision rulebook (R1–R7: name waterfall, gateway prefix, distribution decision procedure, status class, description, frozen 13-col output, anti-invention); combined_all_attributes long format REMOVED (batch + wide only, datetime-stamped filenames). Earlier hard rules (2026-12-01): (1) Description = catalogue style (references/mcp_server_catalogue.csv is the STYLE AUTHORITY — purely functional, concrete tools, never probe/status facts or research-process meta-commentary); (2) completely-DEAD endpoints carry NO attribute values (only endpoint_status + input_name + endpoint_url); (3) pricing never NA on live/gated rows (unfound = Free); (4) category always classified into the 4-value taxonomy, never blank/NA/not-determinable/INVENTED; (5) TEMPORARILY DOWN ≠ DEAD — gateway-alive 5xx (502/503/522…) = TRANSIENT-DOWN, stays in the main report; (6) active/dead split at render — DEAD rows → separate basicinfo_dead_<date>.csv, both files in exact input order (order source cleaned_endpoints.csv never deleted); (7) ASCII-only name/description — accents fold to base letters (ã→a), non-Latin scripts use the romanized brand name; (8) sentence-1 verb slot = a real verb phrase (never a dataset blurb/noun list/truncation), sentence 2 per-server (no boilerplate across servers), vendor-page casing for proper nouns (NASA never nASA); (9) forbidden special chars in name/description — only parentheses () allowed, no : ; @ # $ % ^ * _ etc ('&' ALLOWED per 2026-12-03 override); (10) sensitive phrases ("chapter 11 bankruptcy") never written — reworded functionally; (11) the server name appears exactly once (the opener) — sentences 2/3 use pronouns (It provides / This hosted remote endpoint allows), never the name again. Earlier: v2.4 style authority + traps 25–29; v2.2 no-generic-fallback + batch description verbatim; v2.3 placeholder drops, same-server consolidation, name waterfall, hosting decision order. -->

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
6. **Canonical endpoint (2026-12-07 user rule)**: run `scripts/canonical_endpoint.py <url>` on
   every URL whose path matches a variant pattern. Stages, each decided by a live initialize
   probe (score 2 = handshake, 1 = auth-gated MCP, 0 = dead/not MCP):
   - SSE suffix at any depth (`/mcp/sse`, `/mcp/v1/sse`) -> streamable base when it scores >= 1
   - doubled mount `/mcp/mcp` -> `/mcp` when it scores >= 1
   - version `/vN/` -> `/vN+1/` when the newer version scores >= 1 (never Supabase `/functions/v1/`)
   - `host/mcp` -> bare root ONLY when root scores 2; gated/health-JSON/HTML roots do not earn it
   - root that scores 0 -> `/mcp` when it scores >= 1
   Probes must send `--compressed`: gzip initialize bodies read as binary garbage otherwise and a
   live handshake mis-scores 0 (live case 2026-12-07: claribi, maha-os, makeitrun, masaro).
7. **Render guard**: `render_batch.py` fails on same-host variant rows and on any endpoint_status class
   outside OPEN/OAUTH-GATED/KEY-GATED/WAF-BLOCKED/DEAD/TEMPORARILY DOWN/RECOVERED
   (legacy TRANSIENT-DOWN, RATE-LIMITED and BLOCKED are mapped to TEMPORARILY DOWN, WAF-BLOCKED and WAF-BLOCKED).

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
**STYLE AUTHORITY (user rule, 2026-12-01): the existing catalogue
`references/mcp_server_catalogue.csv` in this skill (1,288 servers, 1,274 with
descriptions — Box, Canva, Atlassian, Sentry, Square, Notion, PayPal, Neon,
Vercel, Alchemy…) is the
PREFERRED method of writing MCP app descriptions. Every basic-info Description
is written in that catalogue's style. Measured across the catalogue: 1,039/1,274
descriptions are exactly 3 sentences; 978 open with "{Name} MCP Server enables
AI assistants to … programmatically through the {Vendor} platform"; 879 carry
"It provides tools for …" as sentence 2; sentence 3 integrates personas + the
capability summary. Average length ~493 chars (our hard cap stays 450 — write
tight but concrete, like Linear/Asana's short entries, not Box's 500+ ones).
When a new server's description is written, ask: "would this sentence sit
naturally next to the catalogue's entries for similar servers?"**

Reference format (mirrors the catalogue + the user's approved examples — Retell AI, SAP LeanIX, Supadata, JumpCloud, Tredict, Superset):

> **Line 1:** `{Name} MCP Server enables AI assistants to {primary function} programmatically through the {Vendor} platform.`
> **Line 2:** `It provides tools for {tool capabilities — 3–4 concrete gerund phrases, named from actual tool evidence where available}.`
> **Line 3:** `This hosted remote endpoint allows {personas}, and AI agents to integrate {capability summary} directly into conversational workspaces.`

Catalogue exemplars (style targets, quote-length):
- Box: "Box MCP Server provides AI assistants with a secure, identity-enforced bridge to enterprise content stored in Box. It enables agents to search across files, perform multi-document analysis, and manage folders… It supports tools for metadata extraction, document generation and AI-powered Q&A…"
- Atlassian: "Atlassian MCP Server enables AI assistants to search, manage, and collaborate across Jira and Confluence programmatically through the Atlassian platform. It provides tools for searching and updating Jira issues, querying project boards, creating and editing Confluence pages, and managing workspace comments. This hosted remote endpoint allows software teams, product managers, and AI agents to streamline project management and documentation workflows directly within conversational workspaces."
- Neon: "…It provides tools for creating and deleting projects, managing branches and compute endpoints, executing SQL queries and transactions, running schema migrations, inspecting database tables, and fetching documentation. This hosted remote HTTP endpoint allows developers and AI coding agents to automate serverless database operations directly from conversational LLM environments."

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
- **SENTENCE-1 VERB SLOT = A VERB PHRASE, NOTHING ELSE (hard rule, 2026-12-02).**
  The `{primary function}` slot in Line 1 is what the server LETS THE USER DO —
  it MUST open with a verb (search, query, fetch, create, manage, send, convert,
  translate, analyze, track…). NEVER place a dataset blurb, product description,
  noun list, or truncated fragment in that slot. Live defects from the
  2026-12-02 batch3 run (132/380 rows — all validator trap 33 now):
  - truncated dataset blurb: "…to nASA Exoplanet Archive, query confirmed planets, composite par through…" — the slot is a cut-off dataset summary, not a function
  - noun list: "…to deepL, neural machine translation for text, with glossary support…" — a product blurb pasted after "to"
  - non-verb start: "…to japanese government statistics, ~5000 tables across population, economy, labor, t through…" — truncated AND non-functional
  - possessive: "…to germany's official statistics (Destatis GENESIS-Online) through…"
  - doubled word: "…manage email programmatically programmatically through…"
  - mid-word cut before "through": "…labor, t through the Pipeworx gateway…"
  THE FIX when writing: state the FUNCTION as a verb phrase — "to query confirmed
  exoplanets and Kepler candidate parameters from the NASA Exoplanet Archive
  programmatically through the Pipeworx gateway platform."
- **NO GENERIC SENTENCE 2 ACROSS SERVERS (hard rule, 2026-12-02).** Line 2 is
  written PER SERVER from that server's own tool evidence. Reusing one
  boilerplate sentence for many servers — the 2026-12-02 batch3 run shipped
  "It provides tools for querying this dataset via the gateway ask tools with
  grounded source citations." for 39 DIFFERENT Pipeworx datasets and "querying
  the dataset with grounded citations" for 39 more — is a defect even though the
  sentence is individually well-formed. For gateway/dataset servers, line 2
  names THAT dataset's actual queryable dimensions (e.g. "searching papers by
  author and topic, fetching citation graphs" for arXiv; "querying bird
  sightings by region and date, retrieving notable-sighting flags" for eBird).
- **THE SERVER NAME APPEARS EXACTLY ONCE — IN THE OPENER (hard rule,
  2026-12-02 user rule).** After "{Name} MCP Server enables AI assistants
  to…", the name is NEVER repeated in the body. Sentences 2 and 3 refer to
  the server with pronoun subjects — "It provides tools for…", "This hosted
  remote endpoint allows…" (the fixed template already does this), and the
  platform/vendor is referenced generically or with "its" where needed:
  - BAD: "…browse the Dussmann das Kulturkaufhaus bookstore catalogue
    programmatically through the Dussmann das Kulturkaufhaus platform."
  - GOOD: "…browse the bookstore catalogue of one of Europe's largest
    culture department stores programmatically through the Dussmann das
    Kulturkaufhaus platform." — the ONLY body mention is inside the fixed
    "through the {Vendor} platform" phrase, which is part of the template.
  - The fixed template's "through the {Vendor} platform" carries the vendor
    identity ONCE; sentences 2 and 3 never re-state the name. A name that
    repeats anywhere else in the 450 chars is a defect (validator trap 36).
- **VENDOR CASING FROM THE VENDOR PAGE (hard rule, 2026-12-02).** Proper nouns
  in the description are written with the vendor's exact casing — "NASA" (never
  "nASA"), "Cornell Lab" (never "cornell Lab"), "DeepL" (never "deepL" mid-
  sentence), "INNEGI" as the vendor writes it. Lowercase-first mangled tokens
  are a defect. (The ASCII-only rule still applies: accents fold, but casing
  follows the vendor page.)
- Line 2 = concrete tool capabilities from docs/registry (3–4 capability phrases joined with commas and "and"). **Concrete means CONCRETE (catalogue style): name the actual operations, not a vague summary.** Compare catalogue entries — "creating and deleting projects, managing branches and compute endpoints, executing SQL queries and transactions, running schema migrations" (Neon), not "project functions as described by the vendor". On OPEN endpoints, enumerate the real tool names from the live tools/list response and turn each into a gerund phrase; the user reading the description should know exactly which tools the endpoint exposes to help them use it.
- **NO PROBE/STATUS FACTS IN THE DESCRIPTION (hard rule, 2026-12-01).** HTTP status
  codes (402, 404, 401, 502, 522, 1042…), DNS/probe outcomes ("does not resolve",
  "endpoint unreachable", "deployment deleted", "WAF-blocked", "Netskope 403"),
  auth-gating remarks ("all requests 401", "auth-gated"), and enumeration-failure
  phrases ("no tools could be enumerated", "functions that could not be enumerated",
  "request-limit-exceeded at admission") NEVER appear in the Description. Those facts
  live ONLY in the batch `endpoint_status` column — that is its entire job. A gated
  server still gets a functional Description from vendor docs / registry /
  server-card evidence; when no capability evidence exists, line 2 states the service's
  actual function inferred from its name, domain, and registry text — never the reason
  enumeration failed. (Added after the 2026-12-01 merged report shipped 23/121
  descriptions with 402/404/502/suspended leakage — a defect class the validator now
  flags as trap 25.)
- **NO RESEARCH-PROCESS META-COMMENTARY IN THE DESCRIPTION (hard rule, 2026-12-01,
  same defect family as above).** Phrases describing the state of the RESEARCH, not
  the endpoint, never appear: "no documentation was found", "vendor publishes no MCP
  documentation", "no MCP capability text is published", "archived metadata only",
  "no verified users", "cannot integrate", "under construction", "not yet
  documented", "none identified", "work-in-progress", and the filler "as described
  by the vendor" / "where available". The Description is PURELY about the endpoint:
  what it does, its use case, how it works, and (on open endpoints) which tools it
  exposes for the user. When capability evidence is thin, write the function you CAN
  derive (from the name, domain, registry about text, archived vendor text) — never
  the state of the evidence hunt.
- **DEAD ENDPOINTS CARRY NO ATTRIBUTE VALUES (hard rule, 2026-12-01).** When the
  probe classifies an endpoint DEAD (confirmed completely dead — DNS NXDOMAIN,
  deployment deleted/suspended, persistent 404 with no live app, 410 Gone: not merely
  gated/blocked/transient), the batch row writes NO researched attributes: name,
  distribution, pricing_free, pricing_paid, hosting, category, tls, transport,
  deployment, description are all left EMPTY. Only endpoint_status (with the dead
  reason), input_name, and endpoint_url are written. Source-derived values gathered
  for a dead endpoint are discarded at render time, not shipped. Gated/blocked-but-
  alive endpoints (OAUTH-GATED, KEY-GATED, WAF-BLOCKED, transient UNREACHABLE,
  TRANSIENT-DOWN) are NOT dead — they keep their source-derived attributes, labeled
  "Connection Failed, marked based on source".
- **TEMPORARILY DOWN ≠ DEAD (hard rule, 2026-12-01).** A gateway-alive 5xx state —
  502/503/504/522/523/530/1042 (Cloudflare origin down, Vercel/Render cold start,
  Railway "Application failed to respond") — is TRANSIENT-DOWN, never DEAD: the edge
  answers, the origin does not, and that is not provably permanent. It is reported
  as `TEMPORARILY DOWN (…)` and the row moves to the separate dead/not-active
  report WITH its source-derived attributes (only confirmed-DEAD rows are blank).
  Only permanently-provable failures are DEAD: DNS NXDOMAIN, Vercel
  DEPLOYMENT_NOT_FOUND, platform suspended/deleted page, 404 on all paths (host
  alive), 410 Gone. Live case (2026-12-01): A2A Artifact Handoff on Render was
  classified DEAD from a cold-start; a recheck answered a full initialize
  (serverInfo "Artifact Handoff" v1.29.0) — it was alive all along.
- **ACTIVE/DEAD SPLIT + INPUT ORDER (hard rule, 2026-12-01).** The main
  basicinfo_<date>.csv carries ONLY active rows (OPEN / gated / blocked / rate-
  limited / unreachable-with-attributes — everything the user can still work
  with). Not-active rows — confirmed-DEAD and TEMPORARILY DOWN — move to a
  separate basicinfo_dead_<date>.csv (same frozen 13-col contract): DEAD rows
  blank, TEMPORARILY DOWN rows keep attributes, the two identified separately in
  endpoint_status. BOTH files preserve the user's exact input order — the user
  tracks them side-by-side in a spreadsheet. .intake_order.json (the hidden internal order +
  input_name source) is NEVER deleted by the render hygiene sweep; deleting it
  made re-renders fall back to alphabetical and silently rearranged the user's
  rows. Previously-dead and temporarily-down endpoints are re-probed once in
  every later run — a revived endpoint returns to the active report.
- Line 3 = personas who use the server + a 3–5 word capability summary + the fixed tail "directly into conversational workspaces."
- Hosted/remote endpoints (all in this skill — input is remote URLs): "This hosted remote endpoint allows…"
- STDIO-only servers (rare here): line 3 becomes "This {local/stdio} server allows…" — never fabricate "hosted remote" for a local server.
- Dead endpoints: still describe the server's function (from registry/docs); line 3 keeps "hosted remote endpoint" if the registry documents it as remote — cite registry as source.
- Total ≤ 450 characters. **3 lines stored as ONE continuous paragraph in the CSV cell** (lines joined with a single space — no newlines inside the CSV cell, keeping the CSV valid; visually it reads as the 3-line block when displayed). No installation instructions, no version info, no marketing fluff.
- **ASCII ONLY — no special characters in Name or Description (hard rule, 2026-12-01).** Even when the vendor's own app text uses accented/typographic characters, the batch CSV carries the plain base letter instead: ã→a, ç→c, á→a, í→i, ó→o, ü→u… and —/– → plain hyphen. Live cases: vendor "Aclimação MCP" / "São Paulo" → rendered "Aclimacao MCP" / "Sao Paulo"; "Ablakunio Nyílászáró MCP" → "Ablakunio Nyilaszaro MCP". render_batch.py enforces this mechanically (ascii_fold at render); the researcher writes the folded form directly. input_name is NOT folded — it must byte-match what the user supplied.
  Non-Latin scripts (Cyrillic, CJK) are NEVER folded letter-by-letter — they are
  replaced with the vendor's romanized/ASCII brand name from the domain or the
  sentence's own ASCII name (live cases: "Клод Кот" → "Klod Kot" at klodkot.ai;
  "срезAI" → "SrezAI" at srezai.ru; a parenthetical native name "(コエカツ)" /
  "(衍象坊)" is simply DROPPED when the ASCII name is already in the sentence).
  NFKD accent folding covers Latin diacritics only (ã, ç, á, ü…).
- **FORBIDDEN SPECIAL CHARACTERS in Name/Description (hard rule, 2026-12-02
  user rule; amended 2026-12-03 user override):** no `: ; @ # $ % ^ * _ ~ \` |
  < > [ ] { } \` — parentheses `( )` are the ONLY special bracket characters
  allowed (but see the "(Unofficial)" ban below). The AMPERSAND `&` is ALLOWED
  (2026-12-03 user override) — match the vendor page: vendor `&` → keep `&`
  (Domain & Company, Cassandra M&A, MotherDuck & DuckDB); vendor "and" → keep
  "and" (Infobip `applications and entities`). Never fold one into the other. A
  colon in a vendor phrase ("SEC EDGAR: full-text search") is rewritten without
  it ("SEC EDGAR full-text search"); `@aliases` → "at-aliases" or "aliases";
  `ad_reader` tool names → "ad reader" (spaces for underscores); `Code::Stats` →
  "Code Stats". Hyphens and commas are fine.
- **"(Unofficial)" NEVER WRITTEN in Name/Description (hard rule, 2026-12-02
  user rule):** a vendor/registry title marker "(Unofficial)" (Pipeworx pack
  pages: "GunBroker (Unofficial)", "Bamboohr (Unofficial)") is a distribution
  declaration, not a name token — it is dropped from Name and Description and
  recorded as Distribution Type: Community = Yes (the wrapper is not endorsed
  by the underlying vendor), with the unofficial status noted in the
  Distribution evidence cell. "GunBroker (Unofficial)" → "GunBroker MCP"
  (prefixed register form: "Pipeworx GunBroker MCP").
- **SENSITIVE WORDS NEVER WRITTEN (hard rule, 2026-12-02 user rule):** the
  phrase "chapter 11 bankruptcy" (and similar sensitive-legal/sensitive-topic
  wording) never appears in a Description, even when the server's own domain
  is bankruptcy-docket research. Rewrite functionally: ElevenFlo — "research
  US corporate restructuring cases from structured docket data"; Bankruptcy
  Observer — "search and monitor US business insolvency cases". The category
  and vendor name keep their normal identity; only the sensitive phrase in
  the description prose is reworded.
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
Exactly ONE of these 4 values — never invent (anti-invention rule, 2026-12-03):
| Category | When |
|---|---|
| File and Document Management | primary function is file CRUD, document storage, content management |
| Developer and Coding Tools | code, repos, CI/CD, developer workflow |
| Data and Information Retrieval | search, analytics, data querying, monitoring |
| Productivity and Communication | messaging, project management, collaboration |

**INVENTED values are FORBIDDEN.** "Business and Finance", "Business & Finance",
"Finance and Payments", "Healthcare", "IoT Management", "E-Commerce", or any other label
outside the 4 above is an invented category and a defect — classify by the tool's PRIMARY
FUNCTION into the nearest of the 4 (a finance data API → Data and Information Retrieval;
a payments API → Data and Information Retrieval or Productivity and Communication by
function, never "Finance and Payments"). The same anti-invention rule applies to Hosting
(SaaS Vendor / 3rd Party SaaS / repo-hosts only), Distribution, Pricing, TLS, Transport,
and Deployment — never a synonym or plural variant.

Choose by the server's PRIMARY tool function. Map registry `meta.category` values
(productivity, crm, payments, analytics, ai, devops, documentation, boating,
communication…) onto the 4-value taxonomy by primary function, citing the registry
category in Evidence.

**NEVER blank / NA / "not determinable" (hard rule, 2026-12-01).** A category row
that ships empty, `NA`, or "not determinable — …" is a defect. When registry/vendor
evidence is unavailable, CLASSIFY from the evidence you do have — the endpoint
hostname, the server's name, and its functional Description — and, where needed,
fetch the vendor's homepage/docs live and classify from what the product actually
does (worked cases: everything-app on alpic.live → the platform builds/tests MCP
apps → Developer and Coding Tools; 1325.ai → business-directory + agentic-employees
marketplace → Data and Information Retrieval; 9192 → remote execution bridge →
Developer and Coding Tools). The chosen value MUST be one of the 4 in-scope values
above — never invent a category outside the taxonomy, and never leave the row
unclassified. (Exception: DEAD endpoints carry no attributes at all — see the
Description section's dead-endpoint rule.)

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

### Remote-endpoint decision procedure (the ONLY test — do not infer)
The "vendor" is the underlying data/product provider named by the pack page (via the
name waterfall), NOT the host serving the bytes. Apply **in order, STOP at first match**:
1. Is the endpoint hostname the underlying vendor's own domain (the provider named in the
   resolved Name)? → **Official**
2. Do the underlying vendor's official docs describe THIS server, or does an official
   registry list it under that vendor's identity? → **Official**
3. Otherwise — endpoint on a non-vendor domain, vendor docs absent, community listing →
   **Community**

### Gateway / registry fan-out (pipeworx, smithery, mcp.ai, olyport, apify.actor, waystation, agishub, doc2mcp, workers.dev proxies …)
When ONE gateway host serves many packs for MANY underlying vendors, decide **PER PACK**
against the pack's underlying vendor — never give the whole gateway one blanket value:
- The gateway host being reachable / paid / operated by the gateway company does NOT make a
  pack Official. Official is about the pack's underlying vendor, not the gateway operator.
- "(Unofficial)" in the pack title is an explicit Community signal, but its ABSENCE is NOT
  an Official signal — a clean pack title still resolves to Community when the underlying
  vendor did not publish the server (rule 3 above).
- A gateway's OWN house packs (the gateway company IS the underlying vendor — pipeworx-catalog,
  pipeworx-faq; Apify's own actors on mcp.apify.com; ToolOracle/FeedOracle/Viridis/flashalpha
  own products; a vendor's own APIM) → **Official** (rule 1: gateway domain IS the vendor's
  own domain).
- Reference outcomes (2026-12-03 master correction): pipeworx 819 Community / 2 Official
  (house tools only); smithery / mcp.ai / olyport / waystation / agishub / doc2mcp /
  workers.dev proxies / *.apify.actor → all Community; mcp.apify.com, tooloracle.io,
  feedoracle.io, api.lazy-mac.com, mcp.viridisconservation.com, lab.flashalpha.com,
  vendor-owned azure-api APIM → all Official.
- **Publisher-vs-vendor:** registry namespace/author ≠ the service vendor → Community
  unconditionally (the cyanheads case). "One app, many products" → check THIS endpoint's
  publisher, not whether the vendor is famous.

## Pricing
- Pricing = the MCP SERVER, not the underlying API/service (a free server fronting a paid
  API is Free; the API's own pricing is a separate concern).
- Free = Yes: registry entry with free usage described / vendor docs free tier / open-source
  license cited by registry or docs — and no paid tiers for the server.
- Paid = Yes: paid tiers, subscription required for the server, usage-based server billing,
  freemium with paid server features, closed-source proprietary server with paid access.
- Mutually exclusive. Absence of published server pricing + free registry listing → Free
  with the registry citation. Never fetch LICENSE files from GitHub to decide pricing.
- **Pricing is NEVER left NA (hard rule, 2026-12-01).** When no pricing evidence is
  found anywhere (no registry entry, no vendor pricing page, gated with no docs),
  the row defaults to **Free = Yes, Paid = No** — an unfound price is never `NA`.
  `NA` is reserved for DEAD endpoints, which carry no attributes at all.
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
- **Endpoint-path inference fallback (user rule 2026-12-01) — the ONE non-probe
  path for HTTP/SSE and StreamableHttp:** when NO live probe is possible at all
  (UNREACHABLE / BLOCKED / WAF-BLOCKED — the endpoint is in the input so it
  exists, but nothing can be probed through it), infer the transport from the
  endpoint URL path the vendor authored: path ends `/sse` → HTTP/SSE; path
  contains `/mcp` (including `/api/mcp`, `/mcp/v1/...`) or is a bare host root
  → StreamableHttp. Render with the honest label, e.g.
  `StreamableHttp — inferred from endpoint path (/mcp), live probe unavailable`.
  Gated rows do NOT need this fallback — a 401/402/403 answer on `/mcp` already
  proves the transport endpoint exists (live probe succeeded). Dead rows carry
  no transport at all (dead⇒blank rule). Cross-checked against
  /mcp-researcher-skill's live-probe discriminators (L15 / Pattern #37: /sse
  endpoint existence, Mcp-Session-Id, initialize acceptance; Content-Type never
  a discriminator) — that authenticated tier forbids fallbacks by design
  (Godwell Rule: no probe = No); this no-auth tier adds path inference because
  the input URL itself is vendor-authored transport evidence.
- HTTP/SSE and StreamableHttp get NO other source fallback — probe, path
  inference, or No.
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

1. `basicinfo_YYYY-MM-DD_HHMMSS.csv` — the merged batch (frozen 13-column contract)
2. `mcp_attributes_single_row_YYYY-MM-DD_HHMMSS.csv` — the wide format (1 row per server)

(2026-12-03: the `combined_all_attributes` long format was REMOVED — redundant with batch
+ wide. Filenames carry a datetime stamp so same-day runs never collide. The batch is
frozen at exactly these 13 columns in this order: `endpoint_status, input_name,
endpoint_url, name, distribution, pricing_free, pricing_paid, hosting, category, tls,
transport, deployment, description` — tool/resource/capability/authentication attributes
belong to mcp-tool and are NEVER added as columns.)

Everything else the run produced (per-server CSVs, the hidden order source,
intake_report.csv, discovered_sets.csv, intake_summary.json, probe_results.json,
endpoint_status.json, per_server/) is a WORKING INPUT or pipeline
artifact and is DELETED by render_batch.py's run-hygiene sweep after rendering.
Debug escape hatches: `--keep-artifacts` (retain everything), `--keep-per-server`
(retain only per-server CSVs), `--formats batch,wide` (default). The validator never
depends on the run's stored probe files — it re-probes live.

## Evidence standard (every attribute)
- Evidence column = source URL/file + the exact quote or probe result that proves the value.
- Status column conventions per SKILL.md.
- Verification Method = short method name (e.g. `Official MCP Registry (server.yaml)`,
  `Vendor Documentation`, `Live Probe (WWW-Authenticate)`, `TLS Probe A (curl uncapped)`,
  `Endpoint Probe (POST /mcp)`).
- Internal Evidence Ledger built during research; never printed to chat.
