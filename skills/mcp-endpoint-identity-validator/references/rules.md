# mcp-endpoint-identity-validator — per-attribute re-verification rules

> Scoped from mcp-basicinfo-validator `references/rules.md` to the four identity
> attributes. The BLOCKER (Name/Endpoint) guardrails, grounded-source rules,
> consistency checks, and the identity-relevant traps are carried over; the
> description/pricing/hosting/TLS/transport/deployment re-verification rows and
> their traps are OUT OF SCOPE (this report has no such columns).

## Phase 1 — Load & Parse

Confirm the report is the frozen 5-column batch CSV (with a leading `S.No` serial column numbered 1..N; a header without it is also accepted): `endpoint_status,
endpoint_url, name, distribution, category` (endpoint_status FIRST). Reject any
extra/renamed/reordered column — this schema has no per-server variant and no
legacy versions.

## Phase 2 — Schema & Rule Conformance (scripts/validate.py, deterministic)

Always run `scripts/validate.py` first. It checks, with no network:

- Header contract (exactly the 5 columns, order fixed)
- Name suffix normalization (`" MCP"`, documented exceptions exempt)
- Distribution ∈ {Official, Community}
- Category ∈ the 4-value taxonomy, never blank on a live/gated row
- DEAD rows carry no name/distribution/category
- Endpoint URL has no unresolved `{token}` placeholder
- Duplicate (name, endpoint) pairs; same normalized name on distinct endpoints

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
| Name | Waterfall quote must appear on the cited vendor/registry page; the resolved name (before suffix normalization) must match. A Name justified by the wire `serverInfo.name` = `✗ Wrong`. |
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
- Same normalized Name on distinct endpoint URLs → `✗ Wrong` (unless an
  intentional regional/product variant is annotated in the endpoint evidence)
- Batch row order ≠ input order (after Step-0 drops and same-server
  consolidations) → `✗ Wrong`

**False-positive exclusions (never report these as defects):**
- Honest `Connection Failed, marked based on source` labeling on gated servers
- WAF-blocked rows recorded as blocked (not hammered, not failed)
- An alternate-hostname row whose endpoint evidence explicitly states the
  same-product relationship and its verifiability (correct handling, not a dup)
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
4. **Wire identity (`serverInfo.name`) cited as Name evidence** → defect.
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
   transport pair = ONE row; same-product alternate hostname = separate row WITH
   the relationship stated. **Two detection layers:**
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
     `dup-name` is an ALERT, not a defect (2026-12-04 user rule): same-name
     different-endpoint rows are NEVER removed, the report still PASSes, and the
     case goes to the HUMAN REVIEW QUEUE — a human confirms distinct-product
     evidence or disambiguates the names.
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
18. **(trap 40) Same Name on distinct endpoints** → `✗ Wrong`: one normalized
    Name on two or more distinct endpoint URLs is a duplicate-name collision —
    disambiguate or annotate an intentional variant.
19. **(trap 41) Cross-gateway name mismatch** → `✗ Wrong`: a Name leading with
    gateway-vendor token A on a host of gateway-vendor family B is flagged.
20. **(trap 43) Invented category value** → `✗ Wrong`: category must be EXACTLY
    one of the 4-value taxonomy — any other value ("Business and Finance",
    "Finance and Payments", "Healthcare", "IoT Management") is INVENTED and
    forbidden; classify by tool function.
21. **(trap 32 amended 2026-12-04) Disallowed special character in a name** →
    `✗ Wrong` (`name-chars` check): the Name allows ONLY these specials — `_`
    `#` `*` `@` `:` `!` `+` `/` `(` `)` `&` `-` — matched to the vendor page
    (E-Data Now!, EasyTrack: Oil & Gas, E*TRADE, C++, Yahoo!, focus@will, C#,
    TAS_MAP, N.GAGER*). Any other special character (`;` `$` `%` `^` `~` `` ` ``
    `|` `<` `>` `[` `]` `{` `}` `\`) is a defect. Accented letters still fold to
    their base letter and typographic dashes to a plain hyphen — folding does not
    strip the allowed specials.

## Report delivery

The FULL validation report — overall verdict, blocker results, per-attribute
verdict table, Human Review Queue, notes — is rendered IN THE CHAT. No separate
.md file is written. Updates requested after review happen in the same session.

## Changelog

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
- Human Review alerts: `non-prod-host`, `name-case`, `host-uniform-distribution`.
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
