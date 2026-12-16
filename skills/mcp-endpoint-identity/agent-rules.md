<!-- RULES_VERSION: 1.9.0 | Updated: 2026-12-09 -->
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
   `(Unofficial)` / doubled vendor parenthetical, **English only** (brands and
   acronyms excepted), no tool count / pack-size annotation, no
   `", … discarded"` harness clause.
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

- **Name authority — ALWAYS the vendor page (absolute):** the Name comes from
  the vendor's canonical product title on their own docs/website pages. This
  holds in EVERY case — single endpoint or many. Canonical does NOT mean the
  first HTML title: collect H1, JSON-LD, breadcrumb, HTML title, and social
  titles, then follow `references/source-title-resolution.md`. Confirm an input
  title against the page; prefer H1+JSON-LD agreement; never use an SEO title
  merely because it is first or shorter.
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
- **SOLE EXCEPTION — per-utility declarations on a utility/catalog gateway
  (trap 52, 2026-12-09):** when each mount of a utility gateway declares a
  DIFFERENT per-utility `serverInfo.name` (e.g. Open Agent Utility Index
  `/s/<slug>/mcp` mounts), that declaration IS the vendor's own utility title
  and is the preferred name source when no public utility page exists. A
  SHARED/gateway-wide wire identity stays forbidden. See R2 trap 52.
- **`&`/`and` (user override):** match the vendor page verbatim. Vendor writes
  `&` (Domain & Company, MotherDuck & DuckDB) → keep `&`. Vendor writes "and" →
  keep "and". Never fold one into the other.
- **Strip:** `(Unofficial)` and doubled vendor parentheticals (`… (Pipeworx)
  MCP`) are distribution signals, not name tokens. Strip possessives and
  parenthesized function names. Also strip (2026-12-08): tool counts / pack-size
  annotations (`2-Tool Pack`, `(7 Tools)`, `(part 2, 12 Tools incl. X)`) and
  harness clauses (`…, number discarded`, `…, body discarded`).
- **English only (2026-12-08):** translate generic/institutional descriptors to
  English, keep brands and acronyms (`MPT`, `INPI`, `ANAC`, `Mercado Livre`).
  Drop foreign-language expansion parentheticals
  (`MPT (Ministerio Publico do Trabalho)` → `MPT`). Connectors translate
  (`e`/`y` → `and`). **Translation is word-for-word (user rule 2026-12-13):**
  one-to-one word mapping, original word order, no reordering/smoothing/added
  or dropped words, no re-pluralizing; translate institution names in full,
  not their acronym. Confirmed:
  `MCP.ai Conselho Federal de Contabilidade: Cadastro de Profissionais e
  Empresas MCP` → `MCP.ai Federal Council of Accounting: Registry of
  Professionals and Companies MCP`; `Processo` → `Process`.
  **Read EVERY name and judge its language yourself** — a
  keyword list is only a backstop; names it does not know are still your
  responsibility.
- **Special-character registry recheck (2026-12-08):** if a selected source
  title contains `:`, `,`, `-`, `&`, parentheses, or another special character,
  recheck AgentAtlas, Glama, Docker/mcp-registry, or another public registry for
  THE SAME endpoint/actor. Confirm the mapping by actor ID/endpoint/repository.
  A registry-confirmed concise base beats a long H1 feature descriptor:
  `Lead List Contact Enricher: Verified Emails, Phones & Socials` →
  `Lead List Contact Enricher` when AgentAtlas/Glama confirm that name for the
  same actor. A registry-confirmed functional qualifier such as
  `(No Login Required)` stays. No mapped registry evidence or conflicting
  identities → Human Review, never a guess.
- **Apify canonical titles (2026-12-08):** for `mcp.apify.com`, parse the
  product actor IDs, excluding `actors`, `docs`, `fetch-actor-details`,
  `apify/web-fetch`, and `apify/web-search`. A single product actor uses its
  public `apify.com/<namespace>/<actor>` page and `scripts/apify_name.py`.
  Multiple product actors are a pack: use the confirmed pack title or a
  documented shared publisher/capability, never one actor's name, an actor
  list, or `(N Actors)`. Preserve functional qualifiers such as
  `(No Login Required)` and `(No Cookies)`; strip prices and SEO decoration.
  Remove feature/freshness/format suffixes after `:` / spaced `-` / `|`
  (`New Postings Since Any Date`, `Salary, Remote, Last 24 Hours`), but keep a
  short functional descriptor such as `Job Listings API`. If two actors then
  share a product base, append the documented creator:
  `Apify Lever Jobs Scraper & API by Public Records MCP` vs
  `Apify Lever Jobs Scraper & API by Anshuman Atrey MCP`. Never restore the
  marketing suffix to force uniqueness. Third-party actors are Community.
- **Precedence (2026-12-08):** the English rendering OUTRANKS vendor-verbatim
  spelling. The vendor page is authority for the product identity and the
  brand/acronym tokens; it is not permission to ship a non-English descriptor.
  Record `name_source_title`, `name_source_language`,
  `name_english_rendering`, and `name_brand_tokens` on every live/gated row.
  The final `name` must equal the normalized English rendering. See
  `references/name-translation.md`. A deterministic script cannot translate;
  it only checks that the translation evidence exists and that no non-ASCII
  script or unchanged foreign title leaks through.
- **Name character contract (user rule 2026-12-04; amended 2026-12-10 and
  2026-12-12):** NOTHING is default in a Name. The Name is exactly what the
  vendor page says (registry title only when no vendor page exists) — the
  allowlist below is a FILTER on the source title's characters and never
  contributes, adds, or substitutes any character itself.
  - The ONLY permitted specials are `_` `#` `*` `@` `:` `!` `+` `/` `(` `)`
    `&` `-`. Vendor branding that uses these is kept VERBATIM — `E-Data Now!`,
    `EasyTrack: Oil & Gas`, `E*TRADE`, `C++`, `Yahoo!`, `focus@will`, `@Assist`,
    `C#`, `TAS_MAP`, `N.GAGER*`.
  - Space, period, comma are permitted ONLY because the SOURCE title carries
    them (`St. Louis`, `N.GAGER*`, `Smith, Jones Analytics`) — they are never
    injected as defaults.
  - Any character outside the allowlist (`'` `;` `$` `%` `^` `~` `` ` `` `|`
    `<` `>` `[` `]` `{` `}` `\`) is resolved out by the agent AT RESOLUTION
    TIME, BEFORE render. Worked examples: `$199 Domains` -> `199 Domains`;
    `Drivers' Hours Calculator` -> `Drivers Hours Calculator`; `Martyn's Law
    Cost` -> `Martyns Law Cost`.
  - The vendor page is the authority ONLY for characters already inside the
    allowlist: match its spelling for those. It never licenses a character
    outside the list.
  - `render_batch.py` NEVER rewrites a Name (user rule 2026-12-13): a name
    carrying an out-of-list character HARD-FAILS the render with re-resolution
    guidance — there is no strip, no silent normalization. `self_audit.py`
    (Step 3.5) flags out-of-list characters as MAJOR before render, so the
    agent fixes the resolution, not the renderer.
- **ASCII folding:** accented LETTERS still fold to their base letter (ã→a, ç→c,
  ó→o) and typographic dashes to a plain hyphen; non-Latin scripts use the
  romanized brand name (Клод Кот → Klod Kot). Folding applies to letters/dashes
  only — the allowed special characters above are kept as-is.
- **Boundary test:** `MockMCP` (MCP embedded) and `Model Context Protocol` take
  NO appended suffix. `Asana MCP Server` → `Asana MCP`. Embedded means a letter
  OR digit immediately before `MCP` in the same token — `Action2MCP` (2026-12-07),
  `AgentsMCP`. `MCPaaS` (MCP is the FIRST token) and `80call VOS-MCP` (hyphen
  before MCP) are NOT exceptions: append the suffix (`MCPaaS MCP`).
- **Vendor-verbatim casing (2026-12-07; casing authority added 2026-12-15):**
  keep the vendor's own letter case. `agentdatafeed` stays lowercase because the
  vendor writes it that way (page title + H1); do NOT title-case it. Never invent
  capitalization the vendor does not use.
  - **Casing comes only from a title surface** — H1, JSON-LD `name`, breadcrumb,
    HTML `<title>`, `og:title`/`twitter:title`, or the vendor's nav/product-card
    label. **Running prose is wording evidence, never casing evidence:** a name
    lifted mid-sentence ("...connect loadbay to your agent...") carries sentence
    casing, not vendor intent — `loadbay MCP` is a defect where the catalogue
    needs `Loadbay MCP`.
  - **Sentence-initial / title-initial position proves nothing, either way.** The
    capital may be positional only, and a genuinely lowercase brand gets
    capitalized when it opens a sentence. So `Agentdatafeed MCP` taken from a
    sentence opening is just as wrong as prose-cased `loadbay MCP`.
  - **Lowercase-first ships only on positive proof:** the token appears lowercase
    in a NON-INITIAL position of a title surface, OR lowercase across 2+
    INDEPENDENT title surfaces. Record `name_casing_source` +
    `name_casing_noninitial` and quote the surfaces in evidence; without that
    proof the row goes to Human Review — never silently capitalized, never
    shipped lowercase on prose alone.
  - Intra-word vendor casing (`mxHERO`, `LlamaCloud`, `0xArchive`, `AutoRAG`) is
    untouched by this rule and stays verbatim.
  - Full procedure: `references/source-title-resolution.md` section 3b.
- **`(host)` disambiguator (2026-12-07; narrowed 2026-12-13):** the trailing
  `(<host>)` marker is only a TRANSIENT during duplicate resolution — under the
  consolidated rule, one product on two hosts ships as ONE row (the updated,
  vendor-documented endpoint), so the marker never appears in a final report.
  Region/capability/utility mounts use their qualified names instead.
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
| `mcp.apify.com` / `*.apify.actor` | Apify |
| `cotlet.dev` | Cotlet |
| `*.usefulapi.io` | UsefulAPI |
| `api.universalmcp.app` | Universal MCP |
| `api.superglue.cloud` | superglue |
| `*.smithery.ai` | Smithery |
| `agent-observatory-sensor.nolimit-observatory.workers.dev` | Open Agent Utility Index |

**Trap 52 — slug-derived utility names on utility/catalog gateways
(2026-12-09, real incident: 67 of 79 Open Agent Utility Index rows wrong).**
The registry prefix being right does NOT make the per-utility name right.

1. **A URL slug is a lead, never a name.** Never ship a raw slug
   (`mph-to-kmh MCP`, `mime-pdf MCP`) and never guess the function from the
   slug (`mach-ms` was named `Mach Number Conversion MCP`; the vendor's utility
   is "Mach number to m/s at STP").
2. **Naming authority per utility:** public utility page / catalog title →
   the utility's OWN declared name at its endpoint (initialize
   `serverInfo.name`). Utility pages may 404 on every mount — then the
   per-utility declaration is the ONLY source and MUST be probed. Strip
   harness clauses (trap 50: `, number discarded`, `, value discarded`,
   `, bytes discarded`, `, body discarded`), then normalize casing.
3. **Gateway-root mount:** if the mount declares the gateway-WIDE identity
   (e.g. `open-agent-utility-index`), it is not a utility — name it by the
   capability its `tools/list` actually serves (`Open Agent Utility Index
   General Tools MCP`), never by its slug (`pom-ok`).
4. **Identical vendor titles on different mounts** get a slug qualifier:
   `MD2 Hex Length (md2-len) MCP` vs `MD2 Hex Length (md2-ok) MCP` (also md4,
   metro64, meters-to-feet, markdown-heading-count pairs). Never ship two
   identical names; never delete one as a duplicate without fingerprint
   evidence — same title does not mean same server.
5. **Log:** record the declared utility title + the probe/page used as
   evidence for every utility row.
| `mcp.viridisconservation.com` | Viridis |
| `apim-agentforge-*.azure-api.net` | AgentForge |
| `tooloracle.io` | ToolOracle |
| `feedoracle.io` | FeedOracle |

**Mandatory-prefix rule (user rule 2026-12-08 — supersedes 2026-12-05):**
every known gateway/registry host carries its canonical prefix, including
wrapper hosts. The prefix ALONE is invalid: `Apify MCP`, `Apify Tools MCP`, and
`Universal MCP` fail; a specific publisher/product/capability is mandatory.
`Name = <Registry> <Underlying product> MCP` — e.g.
`Pipeworx Cloudflare Observability MCP`, `MCP.ai MPT MCP`,
`Cotlet MyFitnessPal MCP`, `UsefulAPI MyGymDesk MCP`. The earlier rule that
`usefulapi.io` / `cotlet.dev` wrappers must NOT appear in the Name is withdrawn.

Rationale: the registry prefix tells the reader the endpoint is served by a
gateway/registry, not by the underlying vendor's own domain. One prefix per
host keeps the team master consistent. Distribution still records whether the
pack is Official or Community.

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
   - **`/sse`-only inputs are canonicalized too (user rule 2026-12-16):** when
     the input is an `/sse` URL with NO `/sse` sibling in the input, still probe
     the `/mcp` spelling of the same path live; if it answers initialize for
     the same server (identical serverInfo or identical challenge, or vendor
     server.json/docs name `/sse` legacy), the row ships the `/mcp` spelling
     and the original `/sse` input is recorded in the review sheet. If `/mcp`
     fails, keep the input verbatim.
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



**Exception hosts (no prefix — personal proxies only):**
`nexgendata-mcp-proxy.steve-corbeil.workers.dev`.

- **Brand-joined prefix stays verbatim:** the prefix rule is satisfied when the
  Name STARTS with the prefix token even if the vendor joins it to the next word
  (`ViridisOS MCP`). Never split a one-word brand to force a space.
- **Duplicate-Name guard (hard gate):** two endpoints resolving to the same
  normalized name are resolved per the consolidated procedure above (keep the
  one updated, vendor-documented endpoint; region/capability/utility mounts
  retained with qualified names). Bare duplicates never ship and FAIL the render/validation. For gateway
  packs that differ only by tool selection, disambiguate with the distinguishing
  tool/content descriptor (`Apify KR Data Health Recalls MCP`), never with a
  tool count. The check runs within the batch, against the run master, and
  against the fixed-name master.
- **Cross-gateway guard:** the Name's vendor token must match the URL host's
  vendor family. A FeedOracle product on `tooloracle.io` → `ToolOracle FeedOracle
  <Product> MCP` + a relationship note in the Endpoint URL evidence.
- **Boundary test:** `gateway.pipeworx.io/gunbroker/mcp` → `Pipeworx GunBroker
  MCP`; `server.smithery.ai/@blockscout/mcp-server/mcp` → `Smithery Blockscout
  MCP`.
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
- **Platform-hosted endpoints (2026-12-08):** a generic platform host
  (`*.vercel.app`, `*.netlify.app`, `*.workers.dev`, `*.up.railway.app`,
  `*.onrender.com`, `*.fly.dev`, `*.pages.dev`, `*.run.app`, `*.supabase.co` …)
  is NOT Official merely because it redirects to the vendor or serves identical
  `serverInfo`. Official requires the vendor's own domain OR the vendor's
  official docs explicitly listing THIS endpoint. Otherwise it is a third-party
  deployment → **Community**, and the official vendor endpoint reserves the
  plain `<Product> MCP` name. The Community Name carries the creator/maintainer:
  `<Product> by <Creator> MCP`; if no creator is identifiable, use the HOSTING
  PROVIDER as the prefix — never invent an author and never use brackets:
  `<Hosting Provider> <Product> MCP` (`Vercel Jiggicons MCP`,
  `Polsia JestSprout MCP`). Record `name_creator` or
  `name_deployment_prefix`; the renderer/self-audit fail a Community platform
  row without it. Example: `jiggicons.com/mcp` → `Jiggicons MCP` / Official;
  `jiggicons.vercel.app/mcp` → `Jiggicons by John MCP` / Community when John is
  documented, otherwise `Vercel Jiggicons MCP` / Community.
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
  into sequential ≤70 batches — never one giant batch. All chunks of one input
  set render FLAT into ONE run folder `<root>/runN/` (`batchK_active/inactive.csv`
  per chunk + the combined `runN_master.csv` / `runN_master_inactive.csv`), so a
  chunked input still yields ONE consistent report pair. NO per-batch subfolders
  (`batch_001/` etc.) and NO loose/ad-hoc master CSVs at the root. Only the run
  master flows downstream: validator output goes to `runN/validation/` and QA
  output to `runN/qa/`; per-batch handoffs/annotated copies are forbidden.
  The fixed-name team masters (`Endpoint_identity_master.csv` +
  `Endpoint_identity_master_inactive.csv`, dedupe key = endpoint_url, newest run
  wins) are built ONLY ON REQUEST (`--update-master` / `--rebuild-master`).
  Before delivering, run `scripts/check_layout.py --root <root>` and fix every
  violation (merge stray files into runN/, never drop rows).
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
