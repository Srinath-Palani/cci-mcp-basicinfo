# QA judgment checks (Phase 4) — agent-run, evidence-cited

Mechanical checks live in `scripts/qa_check.py`. Everything here requires the
agent's judgment or the network, and every finding produced from this page is
labeled `kind=judgment` with the fetched source or probe output in
`evidence`.

## 1. Valid active endpoint (BLOCKER)

Re-probe per the validator's guardrails — the QA layer inherits them all:

- initialize POST (version retry, negotiate-latest-first), `GET /sse`,
  `POST /mcp`.
- A single timeout is never DEAD — retry once with a longer timeout and
  GET-vs-POST before any verdict. 404 + platform error page
  (Vercel `DEPLOYMENT_NOT_FOUND`) IS dead-endpoint evidence.
- **402 proves the endpoint exists** — a DEAD classification on a 402-everywhere
  endpoint is a BLOCKER finding; correct class is KEY-GATED (payment-gated).
- KEY-vs-OAUTH is decided by the `WWW-Authenticate` header (any spelling —
  watch `x-amzn-remoted-remapped` variants), never a bare status code.
- A 200 with a challenge/error body (`{"error":{"code":"challenge"}}`) is
  RATE-LIMITED/WAF, not OPEN.
- Decode gzip/br/zstd before trusting a body; a garbled body is no evidence.
- An endpoint in the ACTIVE file whose live probe returns an inactive class
  (DEAD / UNREACHABLE / TEMPORARILY DOWN / WAF-BLOCKED / RATE-LIMITED) is a
  critical finding — but a transient class never removes a row by itself;
  it is a LEAD, re-probed by hand before the finding becomes BLOCKER.
- Feed the probe results back via `qa_check.py --probe live.csv` so they land
  in the annotated CSV mechanically.

Coverage modes: full probe by default. `--sample N` re-probes BLOCKER-found
rows plus a random N; the sample is recorded in `qa_summary.json`
(`"sampled": true`, `"probed": N`) and every unprobed row's `qa_comment`
carries `; not live-probed (sampled)` — a sampled pass is never full coverage.

## 2. Correct name of the endpoint (BLOCKER)

Re-run the vendor-docs waterfall independently:
vendor docs → `/.well-known/mcp/server-card.json` title → registry
server.yaml `about.title`. Wire `serverInfo.name` is NEVER the name.
Special-character names require an endpoint-mapped registry recheck
(AgentAtlas/Glama/Docker). For Apify actors and utility-gateway mounts, follow
the researcher's `references/source-title-resolution.md` rules (packs,
functional qualifiers, slug qualifiers, per-mount declared titles).

A wrong name is a BLOCKER that fails the whole row even when every other
attribute passes.

## 3. Official vs public endpoint on duplicate products (MAJOR — flag, never auto-resolve)

When two rows resolve to the SAME product (evidence: identical non-empty
tools/list fingerprint, vendor `server.json` `remotes[]` listing both,
role-path sibling on one host, or same name — same name ALONE is not
evidence):

1. Surface BOTH endpoints in the finding — never silently drop one.
2. Prefer the more public endpoint (OPEN) over the official auth-gated one
   (OAUTH-GATED / KEY-GATED) ONLY when the official endpoint is not clearly
   the canonical published one (vendor docs no longer list it, custom domain
   vs `workers.dev` alias, test/staging label).
3. If the vendor's own docs publish the auth-gated endpoint as canonical,
   keep it and send the public third-party copy to review as a Community
   duplicate.
4. Record the decision trail in the finding: evidence that they are one
   product, which row stays, which goes to review, and why.

The canonical-row precedence when a group IS one product (first rule that
separates wins): live-active → Official vendor host → direct path over
connect/variant → production over test/staging → custom domain over
`workers.dev`/`fly.dev`/`vercel.app` → plain host over `-latest` alias →
lowest S.No.

## 4. English-only name quality (BLOCKER)

Read every name. Translate foreign descriptors; keep brands and acronyms
(`MPT`, `INPI`, `Mercado Livre`). A final name equal to a non-English source
title is a defect even when the vendor page uses it.

## 5. Active/inactive drift (MAJOR)

- Same endpoint_url present in both the active and inactive files.
- Inactive rows whose live probe now returns an active class (OPEN /
  OAUTH-GATED / KEY-GATED) — candidates for re-promotion, listed for review.
- REMOVED rows must carry a readable plain-English reason.

## Out-of-date trap detection

`qa_check.py` prints `enforced_traps` in `qa_summary.json`. Before finishing,
diff that set against the trap numbers in the researcher's
`skills/mcp-endpoint-identity/references/rules.md` and the validator's
`references/rules.md`. A trap enforced downstream but missing from the QA
layer must be reported in the chat: "QA layer does not enforce trap NN" —
an out-of-date auditor flags itself instead of quietly not checking.
