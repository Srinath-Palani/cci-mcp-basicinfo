# mcp-basic-info

**No-authentication MCP basic-info researcher.** Input = list of MCP server endpoint URLs
(waves of ≤50). Output = one 5-column CSV per server (45 rows, 12 categories) plus a merged
batch CSV — sourced from vendor docs, vendor server cards, and public registries.
**No OAuth, no keys, no consents, no GitHub API data, no wire-identity (serverInfo) collection.**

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
- `skills/mcp-basic-info/scripts/intake.py` — deterministic Phase-0 input hygiene (dedupe, transport consolidation, regional/product tagging, head-count warning)
- `skills/mcp-basic-info/scripts/probe_sweep.py` — single initialize/TLS/transport probe
- `skills/mcp-basic-info/config.json` — user-maintained ceilings (run head-count, wave size)
- `skills/mcp-basic-info/references/` — rules.md, sdk-mappings.md
# cci-mcp-basicinfo
