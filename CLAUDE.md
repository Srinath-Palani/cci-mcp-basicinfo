# mcp-basic-info — repo guide

This repo packages TWO skill pairs — `mcp-basic-info` (the full 13-column
researcher) + `mcp-basicinfo-validator` (its independent no-auth fact-checker),
and `mcp-endpoint-identity` (the identity-only sibling: endpoint_url, name,
distribution, category — 5-column CSV) + `mcp-endpoint-identity-validator` — all
as a Claude Code plugin and as project-scope skills. All four are **no-auth**:
input = MCP server endpoint URLs (waves ≤50). No OAuth, no keys, no GitHub API
data — ever.

## Layout & discovery paths

```
skills/mcp-basic-info/                  ← full researcher (SKILL.md, references/, scripts/) — single source of truth
skills/mcp-basicinfo-validator/         ← full validator (SKILL.md, references/, scripts/)
skills/mcp-endpoint-identity/           ← identity-only researcher (SKILL.md, agent-rules.md, references/)
skills/mcp-endpoint-identity-validator/ ← identity-only validator (SKILL.md, references/, scripts/validate.py)
.claude/skills/                         ← SYMLINKS → ../../skills/<name> (project-scope invocation)
.claude-plugin/                         ← plugin.json + marketplace.json (distribution)
```

- Edit skill content ONLY in `skills/<name>/`. The `.claude/skills/` entries are
  symlinks and must stay symlinks — never copy files there (copies drift).
- Invocations available in this repo: `/mcp-basic-info`, `/mcp-basicinfo-validator`,
  `/mcp-endpoint-identity`, `/mcp-endpoint-identity-validator` (project scope).
  Installed plugins are SNAPSHOTS — after editing a skill, reinstall/update the
  plugin to pick up changes.

## Release rules

- Bump `version` in BOTH `.claude-plugin/plugin.json` AND the marketplace plugin entry —
  they must move together.
- Keep `SKILL.md` frontmatter `description` in sync with README.md claims; it drives
  auto-triggering.
- Output CSVs and any local scratch stay untracked (see .gitignore). The repo ships
  distribution content only.
