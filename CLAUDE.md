# mcp-basic-info — repo guide

This repo packages ONE skill — `mcp-basic-info` — both as a Claude Code plugin and as a
project-scope skill. The skill itself is the **no-auth MCP basic-info researcher**:
input = MCP server endpoint URLs (waves ≤50), output = 24-row / 7-category CSV per
server + merged 13-column batch CSV (endpoint_status first; includes FastAPI
transport + Deployment Approach). No OAuth, no keys, no GitHub API data — ever.

## Layout & discovery paths

```
skills/mcp-basic-info/        ← single source of truth (SKILL.md, references/, scripts/)
.claude/skills/mcp-basic-info ← SYMLINK → ../../skills/mcp-basic-info (project-scope invocation)
.claude-plugin/               ← plugin.json + marketplace.json (distribution)
```

- Edit skill content ONLY in `skills/mcp-basic-info/`. The `.claude/skills/` entry is a
  symlink and must stay a symlink — never copy files there (copies drift).
- Invocations available in this repo: `/mcp-basic-info` (project scope, live) and
  `mcp-basic-info:mcp-basic-info` (plugin-qualified, if the plugin is installed).
  Installed plugins are SNAPSHOTS — after editing the skill, reinstall/update the plugin
  to pick up changes.

## Release rules

- Bump `version` in BOTH `.claude-plugin/plugin.json` AND the marketplace plugin entry —
  they must move together.
- Keep `SKILL.md` frontmatter `description` in sync with README.md claims; it drives
  auto-triggering.
- Output CSVs and any local scratch stay untracked (see .gitignore). The repo ships
  distribution content only.
