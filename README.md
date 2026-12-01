# mcp-basic-info

**No-authentication MCP basic-info researcher.** Input = list of MCP server endpoint URLs
(waves of ≤50). Output = one 5-column CSV per server (24 rows, 7 categories) plus a merged
batch CSV (13 columns, endpoint_status first) — sourced from vendor docs, vendor server cards, and public registries.
**No OAuth, no keys, no consents, no GitHub API data.** Only attributes provable without
authentication are researched: name, description, category, endpoint, distribution,
pricing, hosting, TLS, transport (incl. FastAPI), deployment, endpoint status.
Capabilities, tools operations and authentication detail are /mcp-researcher-skill's
tier (GitHub + authenticated handshake) — never fetched here.

## Install (as a plugin from this repo)

```bash
claude plugin marketplace add srinathp/mcp-basic-info
claude plugin install mcp-basic-info@mcp-basic-info
```

Then invoke with `/mcp-basic-info`.

## Use in this repo (project scope)

`.claude/skills/mcp-basic-info` is a symlink to `skills/mcp-basic-info/`, so
`/mcp-basic-info` is invokable while working in this repo — no install needed.

## Use as a plain project skill (other repos)

Copy `skills/mcp-basic-info/` into your repo at `.claude/skills/mcp-basic-info/`
(or symlink it) — same effect, any project.

## Files

- `skills/mcp-basic-info/SKILL.md` — the skill
- `skills/mcp-basic-info/scripts/intake.py` — deterministic Phase-0 input hygiene (dedupe, transport consolidation at any path depth, placeholder/{token} URL drop with USER-INPUT-REQUIRED logging, regional/product tagging, head-count warning)
- `skills/mcp-basic-info/scripts/probe_sweep.py` — single initialize/TLS/transport probe
- `skills/mcp-basic-info/scripts/render_batch.py` — deterministic batch renderer (12-col merged batch + wide/long reports; validates per-server CSVs, tucks them into per_server/)
- `skills/mcp-basic-info/config.json` — user-maintained ceilings (run head-count, wave size)
- `skills/mcp-basic-info/references/` — rules.md
# cci-mcp-basicinfo

## Validator skill (bundled)

`skills/mcp-basicinfo-validator/` is the independent no-auth fact-checker for this
researcher's output: it re-probes every endpoint live and re-fetches every cited
source (never trusts the report's own evidence text), gives per-attribute verdicts
(Verified / Wrong / Unverifiable / Human Review), and enforces the frozen formats —
24-row per-server schema, 13-column batch with endpoint_status first, no auth-gated
columns (capabilities / tools_operations / authentication_detail are rejected).
Name and Endpoint URL are blocker attributes. Read-only — never edits researched CSVs.

- `skills/mcp-basicinfo-validator/SKILL.md` — the validator skill
- `skills/mcp-basicinfo-validator/scripts/validate.py` — deterministic schema/batch checker (run `validate.py --version`)
- `skills/mcp-basicinfo-validator/references/rules.md` — validation phases, traps, changelog
