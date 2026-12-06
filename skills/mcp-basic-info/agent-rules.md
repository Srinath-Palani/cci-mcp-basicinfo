<!-- RULES_VERSION: 2.8.0 | Updated: 2026-12-03 -->
# Agent Rules — mcp-basic-info Decision Rulebook (v2.8.0)

> Changelog: **v2.8.0 (2026-12-03, post-validation hardening):** new decision-procedure
> rulebook. Adds R1–R7 strict blocks (name waterfall, gateway prefix, distribution,
> status class, description, output shape, anti-invention) with common-error + boundary
> tests + evidence-logging; the `&`-rewrite ban is LIFTED (2026-12-03 user override —
> match the vendor page); gateway-prefix table + anti-invention rule added. Mirrors the
> mcp-researcher-skill `agent-rules.md` structure. Prior hard rules live in
> `references/rules.md` (fill/format contracts); this file is the DECISION rulebook.

> See SKILL.md for orchestration. **SKILL.md is the orchestrator — this file is the
> decision rulebook. Rules are never duplicated across files.**

## How to Use This File

- Loaded by the SKILL.md research workflow and by each research agent before researching a batch.
- One STRICT-ENFORCEMENT block per decision point. Each block: the rule, a **Common error**
  callout, a **Boundary test**, and a **"log the decision in evidence"** requirement.
- The frozen 13-column batch output contract is absolute (R6). This skill is **no-auth** —
  it never runs OAuth/DCR/PKCE and never captures tool/resource/capability schemas
  (that is mcp-tool's job).

---

## Before you write, confirm (one-pass self-check)

1. Name ends in exactly `" MCP"`, `&`/`and` matches the vendor page, no `(Unofficial)` / doubled vendor parenthetical.
2. Gateway host → Name carries the gateway prefix (R2); exception host → no prefix.
3. Distribution decided per-pack by the underlying vendor (R3), exactly one Yes.
4. endpoint_status from the probe + `WWW-Authenticate` + 403-body, retried before DEAD (R4).
5. Description = fixed 3-sentence template, name-base ≤3, no doubled word/prefix, no banned word (R5).
6. Output = exactly the 13 contracted columns, nothing added (R6).
7. Category/Hosting/Distribution/Pricing/TLS/Transport/Deployment all from their closed vocabularies — nothing invented (R7).

---

## R1 — Name waterfall (STRICT)

Resolve the Name from, **STOP at first confirmed match**:
1. Vendor docs page — the vendor's own name for their MCP server.
2. `/.well-known/mcp/server-card.json` `title` (also `/.well-known/mcp/server.json` `title`).
3. Public registry listing (docker/mcp-registry `server.yaml` `about.title`).

Then normalize: drop a standalone `"Server"`, append `" MCP"` if absent (one space,
uppercase, last token). Wire `serverInfo.name`/`title` is **never** name evidence — only a
mismatch alarm that triggers a re-check.

- **Common error:** using the wire `serverInfo.name` (e.g. Zoom's 14 servers all reporting
  `zoom/mrg`) as the Name. NEVER — vendor docs + URL path carry identity.
- **`&`/`and` (2026-12-03 user override):** match the vendor page verbatim. Vendor writes
  `&` (Domain & Company, Cassandra M&A, MotherDuck & DuckDB) → keep `&`. Vendor writes
  "and" (Infobip `applications and entities`) → keep "and". Never fold one into the other.
- **Strip:** `(Unofficial)` and doubled vendor parentheticals (`… (Pipeworx) MCP`) are
  distribution signals, not name tokens. Strip colons, possessives, parenthesized function
  names (`echos:chat`, `Falcon's`, `(get_definition)`). Allowed specials = hyphen + `&`.
- **Boundary test:** `MockMCP` (MCP embedded) and `Model Context Protocol` take NO appended
  suffix. `Asana MCP Server` → `Asana MCP`.
- **Log:** record the resolved Name + the source URL/tier in evidence.

## R2 — Gateway prefix (STRICT)

When the endpoint host is a **wrapper gateway serving many unrelated packs**,
`Name = <GatewayPrefix> <pack/tool> MCP`. Prefix evidence comes from the gateway's own
root page/JSON — never wire `serverInfo.name`.

Known-gateway prefix table (extensible — probe the root JSON/title of any NEW gateway and
add it before naming):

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

**Exception hosts (no prefix — pure registries / personal proxies):** `server.smithery.ai`,
`nexgendata-mcp-proxy.steve-corbeil.workers.dev`.

- **Brand-joined prefix stays verbatim:** the prefix rule is satisfied when the Name STARTS
  with the prefix token even if the vendor joins it to the next word (`ViridisOS MCP`).
  Never split a one-word brand to force a space.
- **Duplicate-Name guard:** two endpoints resolving to the same bare name must be
  disambiguated with the vendor page's per-endpoint descriptor (AgentReady Store Audit MCP
  vs AgentReady Docs Search MCP). Bare duplicates never ship.
- **Cross-gateway guard:** the Name's vendor token must match the URL host's vendor family.
  A FeedOracle product on `tooloracle.io` → `ToolOracle FeedOracle <Product> MCP` + a
  relationship note in the Endpoint URL evidence.
- **Boundary test:** `gateway.pipeworx.io/gunbroker/mcp` → `Pipeworx GunBroker MCP`;
  `server.smithery.ai/@blockscout/mcp-server/mcp` → `Blockscout MCP` (no prefix).
- **Log:** record the prefix + which table row / root-JSON field supplied it.

## R3 — Distribution Type (STRICT)

The "vendor" is the **underlying data/product provider** named by the pack page, NOT the
host serving the bytes. Apply **in order, STOP at first match**, exactly one Yes:
1. Is the endpoint hostname the underlying vendor's own domain (the provider named in the
   resolved Name)? → **Official**
2. Do the underlying vendor's official docs describe THIS server, or does an official
   registry list it under that vendor's identity? → **Official**
3. Otherwise — non-vendor domain, vendor docs absent, community listing → **Community**

**Gateway/registry fan-out** (pipeworx, smithery, mcp.ai, olyport, apify.actor, waystation,
agishub, doc2mcp, workers.dev proxies): decide **PER PACK** against the underlying vendor —
never one blanket value for the whole host. A reachable/paid/operated gateway does NOT make
a pack Official. `(Unofficial)` absent is NOT an Official signal. The gateway's OWN house
packs (the gateway company IS the underlying vendor — pipeworx-catalog, Apify's own actors
on mcp.apify.com, ToolOracle/FeedOracle/Viridis/flashalpha own products, a vendor's own
APIM) → **Official** (rule 1).

- **Publisher-vs-vendor:** registry namespace/author ≠ the service vendor → Community
  unconditionally (the cyanheads case). "One app, many products" → check THIS endpoint's
  publisher, not vendor fame.
- **Common error:** giving a whole gateway one blanket Official/Community. Reference outcome
  (2026-12-03 master): pipeworx 819 Community / 2 Official (house tools only).
- **Boundary test:** a Pipeworx-wrapped GBIF pack → Community; `pipeworx-catalog` (house) →
  Official; `mcp.apify.com` Apify's own actor → Official.
- **Log:** record which rule (1/2/3) fired + the underlying vendor named.

## R4 — endpoint_status class (STRICT)

Classify from the unauthenticated probe, the `WWW-Authenticate` header, and the 403 body:
- `200` → **OPEN**.
- `401/407` with `Bearer` / `resource_metadata` / `oauth` in `WWW-Authenticate` → **OAUTH-GATED**;
  bare 401 (no challenge) → **KEY-GATED**.
- `403`: auth-error body (`MissingAuthenticationTokenException`, `invalid_token`,
  `invalid api key`, …) → **KEY-GATED**; `Bearer`/`resource` challenge → **OAUTH-GATED**;
  otherwise (Cloudflare interstitial) → **WAF-BLOCKED**.
- `402` → **KEY-GATED** (payment-gated — never DEAD).
- `405` on POST initialize → route exists (GET-only SSE) — **never UNREACHABLE**; treat as alive.
- `429` → resolved by retry; a PERSISTENT 429 is reported as `WAF-BLOCKED (persistent 429 rate-limited)` (RATE-LIMITED is not an output class — closed vocabulary), never KEY-GATED.
- Gateway-alive 5xx (502/503/504/522/523/530/1042) → **TRANSIENT-DOWN** (≠ DEAD).
- **DEAD only after retry-once** (longer timeout + GET-vs-POST). A 404 + platform error page
  (Vercel `DEPLOYMENT_NOT_FOUND`) IS dead evidence.

- **Common error:** labeling a Bearer-challenge 401 as KEY-GATED (the 37-row miss), or a
  single timeout as DEAD.
- **Boundary test:** 401 + `WWW-Authenticate: Bearer resource_metadata="…"` → OAUTH-GATED;
  bare 401 → KEY-GATED; 402 → KEY-GATED; 405 → alive.
- **Log:** record the HTTP code + the `WWW-Authenticate` value seen.

## R5 — Description (STRICT)

Fixed 3-sentence template — the openings and tail are FIXED STRINGS, only the placeholders vary:
- **Line 1:** `{Base} MCP Server enables AI assistants to {primary function} programmatically through the {Vendor} platform.`
- **Line 2:** `It provides tools for {3–4 concrete gerund phrases from actual tool evidence}.`
- **Line 3:** `This hosted remote endpoint allows {personas}, and AI agents to integrate {capability} directly into conversational workspaces.`

Rules: sentence-1 slot is a real verb phrase (never a dataset blurb/noun list); sentence 2
names **≥2 concrete tools/features** (never generic "provides tools for managing data");
name-base appears **≤3×** (opener + the two template slots — sentences 2/3 use pronouns);
no doubled word or doubled vendor prefix; ≤450 chars, exactly 3 sentences.

- **Banned words (whole-word, lowercase-only):** specialized, amazing, powerful, super,
  great, excellent — replace with a functional term. Verb `helps` → `assists`. Proper nouns
  (Great Britain, Great Firewall) and brand phrases (Great Question, Streamline HQ) are
  exempt; noun `help desk`/`help center` is fine.
- **Common error:** "Pipeworx Pipeworx NESO …" (vendor prepended twice); "directly directly".
- **Boundary test:** "query Great Britain grid data" passes (proper noun); "query super grid
  data" fails (marketing).
- **Log:** the description is synced to the final Name whenever the Name changes.

## R6 — Output shape (STRICT — frozen 13-column contract)

Emit EXACTLY these 13 columns, in this order, nothing added/renamed/reordered:
`endpoint_status, input_name, endpoint_url, name, distribution, pricing_free, pricing_paid,
hosting, category, tls, transport, deployment, description`.

- Tool / resource / capability / authentication / scope / read-write-delete attributes are
  **OUT OF SCOPE** — they belong to mcp-tool, never this CSV. Do NOT add such columns.
- Filenames carry a **datetime stamp** (`basicinfo_YYYY-MM-DD_HHMMSS.csv`) so same-day runs
  never collide. The `combined_all_attributes` long format is **removed**.
- **Boundary test:** a CSV carrying a `tools`, `authentication`, or `scopes` column is a
  defect, not a deliverable.
- **Log:** the renderer blocks the write on a contract violation (error, not warning).

## R7 — No invented values (STRICT — anti-invention)

Every closed-vocabulary attribute is filled ONLY from its allowed set — never an invented,
synonym, or plural variant.
- **Category** — exactly one of: `File and Document Management`, `Developer and Coding
  Tools`, `Data and Information Retrieval`, `Productivity and Communication`. **"Business
  and Finance", "Business & Finance", "Finance and Payments", "Healthcare", "IoT
  Management" are INVENTED and FORBIDDEN** — classify by the tool's FUNCTION into the
  nearest of the 4.
- **Hosting** — only `SaaS Vendor` / `3rd Party SaaS` / repo-host values.
- **Distribution** (`Official`/`Community`), **Pricing** (`Free`/`Paid`), **TLS**,
  **Transport**, **Deployment** — same anti-invention rule.
- **Boundary test:** a finance data API → `Data and Information Retrieval`, NEVER
  "Business and Finance".
- **Log:** record which allowed value was chosen + why.
