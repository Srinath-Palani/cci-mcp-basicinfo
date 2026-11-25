# SDK → Protocol Version Mappings — mcp-basic-info (self-contained)

<!-- RULES_VERSION: 2.0.0 | No-GitHub edition: these tables INTERPRET version evidence that arrives from registry server.yaml or vendor docs. This skill never fetches lockfiles/package.json from GitHub itself. Covers up to 2026-07-28 (current spec as of 2026-09-09). If LATEST_SPEC fetched live is newer, apply the DRIFT RULE at the bottom. -->

## Language Identification Guard

Identify the SDK language FIRST. Read the EXACT pinned version from the **lockfile** (never version ranges from the manifest).

| File Found | Language | Lockfile to Read |
|-----------|----------|-----------------|
| `package.json` | TypeScript/JavaScript | `package-lock.json` / `yarn.lock` / `pnpm-lock.yaml` |
| `pyproject.toml` / `requirements.txt` | Python | `uv.lock` / `poetry.lock` / `requirements.txt` (pinned) |
| `go.mod` importing `modelcontextprotocol/go-sdk` | Go (official) | `go.sum` |
| `go.mod` importing `mark3labs/mcp-go` | Go (community, same boundaries) | `go.sum` |
| `go.mod` (other) | Go | `go.sum` |
| `pom.xml` / `build.gradle` | Java | `pom.xml` (exact) / `gradle.lockfile` |
| `Cargo.toml` | Rust | `Cargo.lock` |
| `*.csproj` / `Directory.Packages.props` | C# | `packages.lock.json` |
| `build.gradle.kts` with `kotlin-sdk` | Kotlin | `gradle.lockfile` |

RULE: Never use ranges (`^1.0.0`, `>=0.35`). Lockfile exact pins only.

## TypeScript SDK (`@modelcontextprotocol/sdk`)

| SDK Version | Protocol Version |
|---|---|
| `>=2.0.0` | 2026-07-28 |
| `>=1.24.0, <2.0.0` | 2025-11-25 |
| `>=1.13.0, <1.24.0` | 2025-06-18 |
| `>=1.11.0, <1.13.0` | 2025-03-26 |
| `<1.11.0` | 2024-11-05 |

STRICT — exact, no approximation. Common errors: `1.6.1` → 2024-11-05 (NOT 2025-03-26); `1.20.0` → 2025-06-18 (NOT 2025-11-25); `1.30.0` → 2025-11-25 (v1.x NEVER reaches 2026-07-28). Boundary tests: 1.11.0→2025-03-26, 1.13.0→2025-06-18, 1.23.9→2025-06-18, 1.24.0→2025-11-25, 2.0.0→2026-07-28. Log the comparison in evidence: `sdk==1.20.0: 1.13.0 <= 1.20.0 < 1.24.0 → 2025-06-18`.

## Python SDK (`mcp`)

| SDK Version | Protocol Version |
|---|---|
| `>=2.0.0` | 2026-07-28 |
| `>=1.23.0, <2.0.0` | 2025-11-25 |
| `>=1.10.0, <1.23.0` | 2025-06-18 |
| `>=1.9.0, <1.10.0` | 2025-03-26 |
| `<1.9.0` | 2024-11-05 |

Common errors: `1.10.0` → 2025-06-18 (NOT 2025-03-26); `1.5.0`/`1.6.0` → 2024-11-05; `1.30.0` → 2025-11-25 (v1.x NEVER 2026-07-28). Boundary tests: 1.9.0→2025-03-26, 1.10.0→2025-06-18, 1.22.9→2025-06-18, 1.23.0→2025-11-25, 2.0.0→2026-07-28. FATAL pattern: "mcp 1.5-1.14 → 2025-03-26" — no such range exists. Verify the package is `mcp` (Python) vs `@modelcontextprotocol/sdk` (TypeScript) — different tables.

## Go SDK (`github.com/modelcontextprotocol/go-sdk`; `mark3labs/mcp-go` shares boundaries)

| SDK Version | Protocol Version |
|---|---|
| `>=1.7.0` | 2026-07-28 |
| `>=1.4.0, <1.7.0` | 2025-11-25 |
| `>=1.0.0, <1.4.0` | 2025-06-18 |
| `<1.0.0` | 2024-11-05 |

NOTE: 2025-03-26 never existed for Go (jumped 2024-11-05 → 2025-06-18 at v1.0.0).

## Java SDK (`io.modelcontextprotocol:sdk`)

| SDK Version | Protocol Version |
|---|---|
| `>=0.18.0` | 2025-11-25 |
| `>=0.13.0, <0.18.0` | 2025-06-18 |
| `>=0.11.0, <0.13.0` | 2025-03-26 |
| `<0.11.0` | 2024-11-05 |

NOTE: NO 2026-07-28 support as of 2026-09-09 (latest v2.0.1 maxes at 2025-11-25). NEVER mark 2026-07-28=Yes for a Java server until a release ships it (then DRIFT RULE).

## Rust SDK (`rmcp`)

| SDK Version | Protocol Version |
|---|---|
| `>=1.5.0` | 2025-11-25 |
| `>=0.5.0, <1.5.0` | 2025-06-18 |
| `<0.5.0` | 2024-11-05 |

NOTE: NO 2026-07-28 support as of 2026-09-09 (latest v3.2.0; `ProtocolVersion::LATEST = V_2025_11_25`). NEVER mark 2026-07-28=Yes for a Rust server until a release ships it.

## FastMCP (Python wrapper — only when `fastmcp` is the sole MCP dependency and no lockfile reveals the pinned `mcp`)

| FastMCP Version | Bundled `mcp` | Protocol Version |
|---|---|---|
| `>=4.0.0` | `>=2.0.0` | 2026-07-28 |
| `>=3.0.0, <4.0.0` | `>=1.23.0, <2.0.0` | 2025-11-25 |
| `>=2.0.0, <3.0.0` | `>=1.10.0, <1.23.0` | 2025-06-18 |
| `>=0.4.0, <2.0.0` | `>=1.9.0, <1.10.0` | 2025-03-26 |
| `<0.4.0` | `<1.9.0` | 2024-11-05 |

CRITICAL: when BOTH `fastmcp` and `mcp` appear, read the lockfile pinned `mcp` and use the Python table. `fastmcp==3.2.0` + `mcp==1.27.0` → Python table → 2025-11-25.

## Framework Priority (multiple MCP dependencies)

1. FastMCP → 2. Framework (Express/Starlette + MCP adapter) → 3. Base SDK.
FastMCP + lockfile → resolve pinned `mcp`, use Python table. FastMCP without lockfile → FastMCP table.

## DRIFT RULE (LATEST_SPEC newer than these tables)

- Never assume the newest table row = latest spec. Always use the live-fetched LATEST_SPEC.
- Server version == LATEST_SPEC and LATEST_SPEC has no table row → add a dynamic protocol row keyed by LATEST_SPEC (all hardcoded rows = No).
- Warn: `Spec <LATEST_SPEC> newer than skill tables (max 2026-07-28) — SDK mappings may be incomplete.`
- Java/Rust tables gain 2026-07-28 rows only when a release actually ships that support.

## Reminder

These mappings are FALLBACK only. A live unauthenticated initialize `protocolVersion` (open servers) always wins.
