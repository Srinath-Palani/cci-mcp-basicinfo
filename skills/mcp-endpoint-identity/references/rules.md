# Fill Rules — mcp-endpoint-identity (self-contained)

> Scoped from mcp-basic-info `references/rules.md` to the four identity
> attributes (endpoint_url, name, distribution, category). The Name,
> Distribution, Category, and Endpoint URL contracts are carried over in full;
> Description / Pricing / Hosting / TLS / Transport / Deployment sections are
> OUT OF SCOPE and intentionally omitted.

## Placeholder / user-input URLs (Step 0 rule — applies BEFORE any research)

Any input URL containing an unresolved template token (`{studio}-{game}`,
`{private_cloud_url}`, `{namespace}`, `{connector_token}`, `{region}`,
`{project_id}` …) cannot be fully resolved without user-specific input. Rules:

- (a) Pure template (no live host — or a wildcard-DNS host that resolves but is
  not a real endpoint) → drop at Step 0, log as `USER-INPUT-REQUIRED` with an
  action_needed cell naming exactly which values the user must supply.
- (b) Live host with a token-gated path (e.g. `{connector_token}`) → drop too —
  the full endpoint cannot be resolved without the user's own token; name the
  token and its source.
- (c) Never research the bare host root as a substitute.
- (d) Audit every drop in the intake log.
- Version segments (`/mcp/v1`) and product slugs are NOT placeholders — only
  unresolved `{token}` segments qualify. A wildcard-DNS host that resolves a
  template URL is still a placeholder (TLS completing does NOT make it live).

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

## Name

Format contract: **`<Vendor/Descriptor> MCP`** — the vendor identity (+ optional
functional descriptor), then a single space, then uppercase "MCP" as the FINAL
token. Nothing after "MCP" — no "Server", no "App", no version.

**Canonical source-title selection is mandatory before normalization.** Collect
H1, JSON-LD, breadcrumb, HTML title, and social titles; confirm any input title
against the page; prefer H1+JSON-LD agreement; use independent-field support,
not whichever title appears first. Preserve functional qualifiers such as
`(No Login Required)` and `(No Cookies)`; remove prices, promotional years, and
SEO-only decoration. Full procedure and Apify rules:
`references/source-title-resolution.md`.

Vendor-docs waterfall (STOP at first confirmed match):
1. Vendor docs page — the vendor's own name for their MCP server
2. `/.well-known/mcp/server-card.json` title field (also
   `/.well-known/mcp/server.json` `title` — same tier: vendor-served, pre-auth)
3. Public registry listing (docker/mcp-registry server.yaml `about.title`; other
   public directories)

**Suffix normalization (MANDATORY, applied after resolution):**
1. Drop the word "Server" wherever it appears as a standalone designation:
   "Asana MCP Server" → "Asana MCP"; "Cloudflare DNS Analytics Server" →
   "Cloudflare DNS Analytics MCP".
2. If the remaining name does not already end with " MCP", append it:
   "Asana" → "Asana MCP" · "Grafbase" → "Grafbase MCP" · "Dappier Remote" →
   "Dappier Remote MCP".
3. "MCP" is always UPPERCASE, always the last token, always exactly one space
   before it.
4. Multi-word vendor + functional descriptors kept verbatim BEFORE the suffix:
   "Cloudflare DNS Analytics MCP" · "Apify RAG Web Browser MCP" · "Norman
   Finance MCP".
5. Registry-title mapping examples: server.yaml about.title "Cloudflare DNS
   Analytics" → "Cloudflare DNS Analytics MCP"; "Close MCP Server" → "Close
   MCP"; "Docker Docs" → "Docker Docs MCP".
6. Exceptions (no append): MCP embedded inside a word — a LETTER OR DIGIT
   immediately before MCP ("MockMCP", "Action2MCP") — or the name is the protocol
   itself ("Model Context Protocol"). `MCPaaS` (MCP first) and `80call VOS-MCP`
   (hyphen before MCP) are NOT exceptions: append the suffix.
7. Vendor-verbatim casing: keep the vendor's letter case ("agentdatafeed", never
   title-cased). **Casing authority (2026-12-15):** the letter case comes ONLY
   from a title surface (H1, JSON-LD `name`, breadcrumb, HTML `<title>`,
   `og:title`, nav/card label). Running prose is wording evidence, never casing
   evidence — a name lifted mid-sentence ships sentence casing, not vendor intent
   (`loadbay MCP` where the catalogue needs `Loadbay MCP`). Sentence-initial and
   title-initial position proves nothing in EITHER direction: the capital may be
   positional, and a lowercase brand is routinely capitalized when it opens a
   sentence. Lowercase-first therefore ships only on positive proof — the token
   lowercase in a NON-INITIAL position of a title surface, or lowercase across
   2+ INDEPENDENT title surfaces — recorded as `name_casing_source` +
   `name_casing_noninitial` with the surfaces quoted in evidence; otherwise the
   row goes to Human Review. Intra-word vendor casing (`mxHERO`, `LlamaCloud`,
   `0xArchive`) stays verbatim. Full procedure:
   `references/source-title-resolution.md` section 3b.
   A trailing `(<host>)` disambiguator is allowed when two rows of
   one product need it, and is dropped when they are merged.
8. Record both in Evidence: `resolved "Asana" (server.yaml about.title) —
   normalized to "Asana MCP" per name-format contract`.

- **Never use the wire `serverInfo.name`** for this row — wire identity is a
  traffic name (machine identifier), never a source for Name, never
  "confirmation" of one, and must never appear in Name evidence. Gateway fan-out
  proof: many gateway endpoints share one wire name but each Name comes from its
  own pack page. **SOLE EXCEPTION (trap 52, 2026-12-09):** on a utility/catalog
  gateway where each mount declares a DIFFERENT per-utility name and no public
  utility page exists, that declaration IS the vendor's utility title — probe
  it, strip harness clauses, use it. A shared gateway-wide wire identity stays
  forbidden; a mount declaring it is a gateway-root mount named by capability.
  Raw URL slugs are never names; identical utility titles on different mounts
  get slug qualifiers (`(md2-len)` vs `(md2-ok)`).
- **`&`/`and`:** match the vendor page verbatim; never fold one into the other.
- **`(Unofficial)` is a distribution signal, never part of the Name:** drop it
  from the Name; it declares the wrapper is not endorsed by the underlying
  vendor, which is exactly what `distribution: Community` records. State the
  unofficial status in the distribution evidence instead. "GunBroker
  (Unofficial)" → `GunBroker MCP` (register form with prefix: `Pipeworx
  GunBroker MCP`), distribution Community.
- **Place-name fidelity:** keep vendor place abbreviations verbatim ("St.
  Louis", never "St Louis").
- **Allowed special characters (user rule 2026-12-04; amended 2026-12-10 —
  apostrophes are stripped; clarified 2026-12-12):** NOTHING is default in a
  Name — it is the vendor page title verbatim (registry only as fallback), and
  the allowlist FILTERS the source title's characters without contributing any.
  The ONLY specials permitted in a Name are `_` `#` `*` `@` `:` `!` `+` `/` `(`
  `)` `&` `-`. Vendor branding using them is kept VERBATIM — "E-Data Now!" →
  `E-Data Now! MCP`, "EasyTrack: Oil & Gas" → `EasyTrack: Oil & Gas MCP`,
  `E*TRADE`, `C++`, `Yahoo!`, `focus@will`, `C#`, `TAS_MAP`, `N.GAGER*`. Space,
  period, comma pass ONLY because the source title carries them ("St. Louis",
  "Smith, Jones Analytics") — never defaults. Any character OUTSIDE this list
  (`'` `;` `$` `%` `^` `~` `` ` `` `|` `<` `>` `[` `]` `{` `}` `\`) is resolved
  out by the agent AT RESOLUTION TIME, before render. Worked examples: `$199
  Domains` -> `199 Domains`; `Drivers' Hours Calculator` -> `Drivers Hours
  Calculator`; `Martyn's Law Cost` -> `Martyns Law Cost`. `render_batch.py`
  NEVER rewrites a Name (user rule 2026-12-13): out-of-list characters
  HARD-FAIL the render with re-resolution guidance — no strip, no silent
  normalization. `self_audit.py` flags out-of-list characters before render.
- **ASCII folding (letters/dashes only):** accented LETTERS fold to their plain
  base letter (ã→a, ç→c, á→a, ó→o), typographic dashes to a plain hyphen — even
  when the vendor's app text uses them. Folding does NOT touch the allowed
  special characters above. Non-Latin scripts (Cyrillic/CJK) are replaced with
  the romanized brand name (Клод Кот → Klod Kot), never folded letter-by-letter;
  a parenthetical native name is dropped when the ASCII name is already present.

### English-language contract (user rule 2026-12-08 — BLOCKER)

The Name is **English**. Translate generic descriptive words and institutional
descriptors; keep proper nouns, product brands and acronyms verbatim.

**Language review is an AGENT judgment, not a keyword check (user rule
2026-12-08).** With 50k+ servers every name is different: the research agent
must READ EVERY resolved Name, decide what language it is in, and produce an
English rendering. A fixed foreign-word list is only a backstop for obvious
cases — a name passing the list is NOT proof that it is English. If any part of
the name is a non-English word (Spanish, Portuguese, French, German, Dutch,
Italian, Norwegian, etc.), translate it; if the whole name is non-English,
translate the whole name. Brands and acronyms stay verbatim.

**Word-for-word translation (user rule 2026-12-13).** The translation is an
exact one-to-one word mapping in the original word order — nothing reordered,
smoothed, added, dropped, or re-pluralized; only special characters and the
`MCP` suffix change. Translate institution names in full rather than
substituting their acronym. Confirmed case:
`MCP.ai Conselho Federal de Contabilidade: Cadastro de Profissionais e Empresas MCP`
→ `MCP.ai Federal Council of Accounting: Registry of Professionals and
Companies MCP`. `Processo` → `Process`, never "Process Lookup".

**Required evidence (2026-12-08).** Every live/gated row records
`name_source_title`, `name_source_language`, `name_english_rendering`, and
`name_brand_tokens` (list; `[]` when none). The final `name` must equal the
normalized English rendering. The deterministic scripts check evidence
completeness, ASCII/script, and that a non-English source title is not shipped
unchanged; they do NOT judge translation quality. The independent reviewer
returns a structured `name_language` / `name_translation_verdict` per row. Full
contract: `references/name-translation.md`.

- Examples: `Certidao Negativa de Feitos` → `Negative Certificate of
  Proceedings`; `Monitor de Precos` → `Price Monitor`; `Alerta de Baja y Stock`
  → `Drop and Stock Alerts`; `Monitor de Marcas` → `Trademark Monitor`;
  `Processos por Empregador` → `Cases by Employer`; `Mors dag present` →
  `Mother's Day Gift`; `Muziek maken met AI` → `Making Music with AI`.
- Keep-list (never translate): `MPT`, `MPF`, `MPA`, `MTE`, `INPI`, `ANAC`,
  `MIMIT`, `Mercado Livre`, `PesqBrasil`, `Amazonia Protege`, `mutify`, and all
  other brand/acronym tokens.
- Connectors translate too (`e`/`y` → `and`). This is translation, not the
  `&`/`and` folding rule.
- Record the source-language title, source language, English rendering, and
  brand tokens in the required `name_source_title` / `name_source_language` /
  `name_english_rendering` / `name_brand_tokens` evidence fields.

### Parenthetical policy (user rule 2026-12-08)

Parentheses remain allowed characters, but only for an **English**
disambiguator/qualifier that carries identity (`(ANAC)`, `(Official MIMIT Data)`
may stay when they are the vendor's own qualifier). A foreign-language
expansion of an acronym is **dropped**: `MCP.ai MPT (Ministerio Publico do
Trabalho) MCP` → `MCP.ai MPT MCP`. If the expansion is needed for clarity,
translate it into an English qualifier instead of keeping the native text.
Doubled vendor parentheticals are stripped (trap 39).

### Tool-count / pack-size strip (user rule 2026-12-08)

Strip `N-Tool Pack`, `(N Tools)`, `(N Tools incl. X)`, `(part N, N Tools …)` and
variants from the Name. The count describes the endpoint's tool selection, not
the product identity:

- `Apify News & Trends 2-Tool Pack MCP` → `Apify News & Trends MCP`
- `Apify Job Boards Data (part 2, 12 Tools incl. NoFluffJobs) MCP` →
  `Apify Job Boards Data MCP`

If two packs then share one Name on different endpoints, disambiguate with the
distinguishing tool/content descriptor (never the count) — e.g.
`Apify KR Data Health Recalls MCP`. Unresolved cases route to Human Review
(dup-name rule) — never drop a row.

### Description-clause strip (user rule 2026-12-08)

Remove harness/description clauses from the Name: `, number discarded`,
`, value discarded`, `, input discarded`, `, body discarded`,
`, bytes discarded`, sentence-like `count`. Example: `Nautical miles to
kilometers, number discarded MCP` → `Nautical miles to kilometers MCP`. A comma
is allowed only when the vendor name genuinely contains one.

### Registry / gateway prefix contract (user rule 2026-12-08 — supersedes 2026-12-05)

For a known multi-tenant gateway/registry host, the Name MUST be
`<Canonical Registry Brand> <Underlying Vendor/Product> MCP` — exactly one
prefix, matching the host family. This supersedes the earlier rule that
`usefulapi.io` / `cotlet.dev` wrappers never appear in the Name.

- Examples: `Pipeworx Cloudflare Observability MCP`, `MCP.ai MPT MCP`,
  `Apify News & Trends MCP`, `Cotlet MyFitnessPal MCP`,
  `UsefulAPI MyGymDesk MCP`.
- Canonical map: `gateway.pipeworx.io` → Pipeworx; `api.mcp.ai` → MCP.ai;
  `mcp.apify.com` / `*.apify.actor` → Apify; `cotlet.dev` → Cotlet;
  `*.usefulapi.io` → UsefulAPI; `api.universalmcp.app` → Universal MCP;
  `api.superglue.cloud` → superglue; `*.smithery.ai` → Smithery; waystation,
  agishub, olyport, doc2mcp → their brand; the
  `agent-observatory-sensor.nolimit-observatory.workers.dev` family →
  `Open Agent Utility Index` (the host's own root title, verified 2026-12-08).
- A listing/directory title is NOT automatically a registry prefix. Verify the
  host's real product title once, then apply it to **every** row from that host.
  Mixed prefixes on one host (`Open Agent Utility Index …` / `Agent Observatory
  …` / bare names) are a defect.
- Exception hosts (personal proxies only) keep the tool's own name.

## Category

Exactly ONE of these 4 values — never invent (anti-invention rule):

| Category | When |
|---|---|
| File and Document Management | primary function is file CRUD, document storage, content management |
| Developer and Coding Tools | code, repos, CI/CD, developer workflow |
| Data and Information Retrieval | search, analytics, data querying, monitoring |
| Productivity and Communication | messaging, project management, collaboration |

**INVENTED values are FORBIDDEN.** "Business and Finance", "Business & Finance",
"Finance and Payments", "Healthcare", "IoT Management", "E-Commerce", or any
other label outside the 4 above is an invented category and a defect — classify
by the tool's PRIMARY FUNCTION into the nearest of the 4 (a finance data API →
Data and Information Retrieval; a payments API → Data and Information Retrieval
or Productivity and Communication by function, never "Finance and Payments").

Choose by the server's PRIMARY tool function. Map registry `meta.category`
values (productivity, crm, payments, analytics, ai, devops, documentation,
communication…) onto the 4-value taxonomy by primary function, citing the
registry category in Evidence.

**NEVER blank / NA / "not determinable" (hard rule).** A category that ships
empty, `NA`, or "not determinable — …" is a defect. When registry/vendor
evidence is unavailable, CLASSIFY from the evidence you do have — the endpoint
hostname, the server's name, and the vendor homepage/docs (fetched live) — from
what the product actually does. The chosen value MUST be one of the 4 in-scope
values — never invent a category outside the taxonomy, and never leave the row
unclassified. (Exception: DEAD endpoints carry no attributes at all.)

## Endpoint URL

- Echo the input URL verbatim — the EXACT spelling the user supplied (including
  a trailing slash or its absence). A re-spelled URL (host-root slash
  added/dropped, path normalized) desyncs the batch order — keep the spelling
  identical to the input.
- **Legacy `/sse` → Streamable HTTP `/mcp` canonicalization (user rule
  2026-12-16).** The 2024-11-05 HTTP+SSE transport is deprecated. When an input
  URL ends in `/sse` AND the same server answers MCP initialize on the
  `/mcp` spelling of the same path (`…/x/sse` → `…/x/mcp`), the row ships the
  `/mcp` spelling — verbatim input yields to transport currency. Same-server
  proof: identical serverInfo, an identical challenge/response on both paths,
  or vendor documentation (a vendor `/.well-known/mcp/server.json` naming one
  path legacy is decisive — confirmed 2026-12-16: alalanet server.json states
  "MCP over streamable HTTP: …/mcp … legacy HTTP+SSE: …/sse"; antevo.ch/mcp/
  lists only `/mcp/…/mcp` connectors). Probe the `/mcp` sibling live before
  switching; if it 404s or fails initialize, keep the input `/sse` spelling
  (a legacy path is better than a broken one). Record the re-spelling in the
  review sheet: `canonicalized /sse -> /mcp (vendor-documented or
  same-server-verified)`.
- Multi-transport convention: `https://host/mcp (StreamableHttp),
  https://host/sse (SSE)` when both confirmed live.
- Deprecated-endpoint convention: `https://host/mcp (StreamableHttp, current per
  vendor docs), https://host/sse (SSE, legacy — 410 Gone)` when the input URL is
  a dead legacy path and the current path is documented.
- Same-server consolidation convention: `https://host/mcp (StreamableHttp,
  canonical), https://host/mcp/sse (SSE, legacy — same server per vendor
  server.json)` when the input contained both transport paths of one server —
  the legacy sibling's URL is recorded HERE, not as a separate batch row.
- Alternate-hostname convention: when this row's host is an alternate/
  undocumented hostname of a server whose canonical host is a different row, the
  evidence states the relationship: same product, different endpoint, not
  third-party, and whether alias-vs-deployment is verifiable (dead host →
  unverifiable).
- Placeholder/user-input URLs never appear here (dropped at Step 0).
- STDIO-only servers (no hosted endpoint, discovered from docs) → `N/A`.

## Distribution Type

- **Official** = the endpoint is vendor-operated on the vendor's own domain, OR
  the vendor's official docs describe the server, OR an official registry lists
  it under the vendor's identity. NO GitHub org audit — domain + registry + docs
  evidence only.
- **Community** = the server is a third-party build (vendor docs absent,
  endpoint on a non-vendor domain, community listing).
- Mutually exclusive — exactly one value.

### Remote-endpoint decision procedure (the ONLY test — do not infer)

The "vendor" is the underlying data/product provider named by the pack page (via
the name waterfall), NOT the host serving the bytes. Apply **in order, STOP at
first match**:
1. Is the endpoint hostname the underlying vendor's own domain (the provider
   named in the resolved Name)? → **Official**
2. Do the underlying vendor's official docs describe THIS server, or does an
   official registry list it under that vendor's identity? → **Official**
3. Otherwise — endpoint on a non-vendor domain, vendor docs absent, community
   listing → **Community**

### Platform-hosted endpoints — creator attribution (user rule 2026-12-08)

When the endpoint sits on a generic hosting platform (`*.vercel.app`,
`*.netlify.app`, `*.workers.dev`, `*.up.railway.app`, `*.onrender.com`,
`*.fly.dev`, `*.glitch.me`, `*.replit.dev`, `*.pages.dev`, `*.run.app`,
`*.azurewebsites.net`, `*.supabase.co`, …), research WHO created/deployed it
before naming or classifying:

1. If the platform app redirects to the vendor's own domain, or serves the
   vendor's identical `serverInfo`, it is the vendor's own deployment →
   **Official**, real product name (`Jiggicons MCP`). A platform host alone is
   NOT a Community signal.
2. If it is a third-party deployment not maintained by the vendor →
   **Community**, and the Name carries the creator/maintainer attribution:
   `<Product> by <Creator> MCP`. Find the creator from the app page, GitHub
   link, or docs.
   **If no creator is identifiable, use the HOSTING PROVIDER as the prefix —
   never invent an author and never use brackets:**
   `<Hosting Provider> <Product> MCP`, e.g. `Vercel Jiggicons MCP`,
   `Polsia JestSprout MCP`. This applies to EVERY Community row whose creator
   is unknown, not only on a name collision, so the final report itself shows
   who hosts the deployment. The Official row keeps the plain vendor name
   (`JestSprout MCP`).
3. Official rows always use the vendor's real product name; Community rows
   created by someone else must carry that person's/team's name.

### Gateway / registry fan-out (pipeworx, smithery, mcp.ai, olyport, apify.actor, waystation, agishub, doc2mcp, workers.dev proxies …)

When ONE gateway host serves many packs for MANY underlying vendors, decide
**PER PACK** against the pack's underlying vendor — never give the whole gateway
one blanket value:
- The gateway host being reachable / paid / operated by the gateway company does
  NOT make a pack Official. Official is about the pack's underlying vendor, not
  the gateway operator.
- "(Unofficial)" in the pack title is an explicit Community signal, but its
  ABSENCE is NOT an Official signal — a clean pack title still resolves to
  Community when the underlying vendor did not publish the server (rule 3).
- A gateway's OWN house packs (the gateway company IS the underlying vendor —
  pipeworx-catalog, pipeworx-faq; Apify's own actors on mcp.apify.com;
  ToolOracle/FeedOracle/Viridis/flashalpha own products; a vendor's own APIM) →
  **Official** (rule 1: gateway domain IS the vendor's own domain).
- Reference outcomes (2026-12-03 master correction): pipeworx 819 Community / 2
  Official (house tools only); smithery / mcp.ai / olyport / waystation /
  agishub / doc2mcp / workers.dev proxies / *.apify.actor → all Community;
  mcp.apify.com, tooloracle.io, feedoracle.io, api.lazy-mac.com,
  mcp.viridisconservation.com, lab.flashalpha.com, vendor-owned azure-api APIM →
  all Official.
- **Publisher-vs-vendor:** registry namespace/author ≠ the service vendor →
  Community unconditionally. "One app, many products" → check THIS endpoint's
  publisher, not whether the vendor is famous.

## Evidence standard (every attribute)

- Every value carries a source URL + an exact quote in the internal Evidence
  Ledger (never in chat).
- BLOCKED patterns: "probably", "typically", "industry standard", "safe
  default", copying from similar servers, inferring from server name.
- Live probe outranks registry/docs when they conflict — cite both, trust the
  probe.
- A gated server's source-derived value is honestly labeled `Connection Failed,
  marked based on source` in the ledger (the batch CSV carries the resolved
  value).

## Inactive rows, non-production hosts, and the self-audit (2026-12-07)

- The ACTIVE file holds only OPEN / OAUTH-GATED / KEY-GATED. WAF-BLOCKED /
  RATE-LIMITED / UNREACHABLE are INACTIVE (unconfirmed) and keep their attributes;
  DEAD / REMOVED are INACTIVE with no attributes and a readable reason.
- Non-production host labels (`sandbox`, `preprod`, `staging`, `stage`, `uat`,
  `demo`, `qa`) → REMOVED (non-production) unless the vendor page lists the host
  as a production endpoint.
- `NA` / `N/A` / `Unknown` / `TBD` / `-` / `not determinable` are never values.
- `scripts/self_audit.py` (Step 3.5) audits ALL rows, active and inactive, and
  blocks the render on MAJOR errors. It exists because the validator never sees
  an inactive row.
