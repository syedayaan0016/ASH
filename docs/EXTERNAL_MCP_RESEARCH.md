# External MCP / agent / skill research

Evidence-based review of six public repositories for the ASH multi-agent
ecosystem expansion. Verified by shallow-cloning each repo and reading its
README, server manifest, licence, package manifest and source layout on
2026-12-20 (Android, Termux/proot, Python 3.14). Nothing was installed,
nothing was wired into a running config, no credentials were used and no
network calls were made beyond the read-only git clones.

Source of truth for each repo: its cloned tree under
`$TMPDIR/opencode/research/<repo>`.

## Compatibility matrix

| # | Repository | What it is | Licence | Runtime / requirements | Transport | Best for |
|---|------------|------------|---------|------------------------|-----------|----------|
| 1 | [oraios/serena](https://github.com/oraios/serena) | Semantic code IDE for agents: symbol-level retrieval, edit, refactor, debug | GPL-3.0-or-later (SolidLSP MIT) | Python 3.13+, `uvx`, language servers (jedi/pyright/ruff/…) | stdio (`serena-agent` PyPI, `start-mcp-server`) | Symbol-aware code navigation & refactoring |
| 2 | [upstash/context7](https://github.com/upstash/context7) | Up-to-date library docs for AI agents | MIT | Node 22.13+ (CLI); optional free API key | stdio (`@upstash/context7-mcp`) + streamable-https (`mcp.context7.com/mcp`) | Docs on demand, less hallucination, lower context |
| 3 | [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | Browser automation via Playwright accessibility tree | Apache-2.0 | Node 20+, Playwright browser binaries | stdio (`@playwright/mcp`) | Persistent browser sessions for agents |
| 4 | [github/github-mcp-server](https://github.com/github/github-mcp-server) | GitHub platform: repos, issues, PRs, workflows | MIT | Go 1.27.4 (Docker/OCI image) or remote | stdio (Docker) + streamable-https (`api.githubcopilot.com/mcp`) | GitHub context & PR/issue automation |
| 5 | [Sunderrrr/opencode-prerequisites](https://github.com/Sunderrrr/opencode-prerequisites) | OpenCode starter kit: 31 agents, 18 skills, 16 commands, 11 MCP entries | MIT | Node 18+, shell; `install.sh` writes `~/.config/opencode` | OpenCode agent/skill/MCP config | OpenCode multi-agent delegation patterns |
| 6 | [techbuzzz/awesome-opencode](https://github.com/techbuzzz/awesome-opencode) | Curated OpenCode skills, agents, MCP servers, configs | MIT | Reference only (markdown/JSON) | n/a | Reusable skill & agent definitions |

## Per-repo findings

### 1. oraios/serena
**Evidence.** `server.json` declares stdio transport, PyPI package `serena-agent` 2.1.0, runtime hint `uvx -p 3.13`, entry `start-mcp-server --project-from-cwd --context <agent|claude-code|codex|copilot-cli|desktop-app|ide|...>`. The `--context` values include `agent`, `claude-code` and `codex`, i.e. the server is explicitly packaged for those clients. `AGENTS.md`/tools are agent-first (symbols, references, cross-file renames). Licence: GPL-3.0-or-later for the Serena application; SolidLSP (the LSP client library it depends on) is MIT.

**Capabilities (from source).** Symbol-level read tools: `GetSymbolsOverview`, `FindSymbol`, `FindReferencingSymbols`, `FindImplementations`, `FindTypeHierarchy`, `FindDeclaration`, `GetDiagnosticsForFile/Symbol`. Symbol-level edit tools: `ReplaceSymbolBody`, `InsertAfter/BeforeSymbol`, `RenameSymbol`, `SafeDeleteSymbol`. Requires an active project and language servers (jedi/pyright/ruff).

**Comparison against ASH's existing code navigation.**
- ASH `core/repo_intel` (`indexer`, `retriever`, `search`, `symbols`, `summarizer`, `github_client`) already provides semantic code search, symbol retrieval and repository indexing — Apache-2.0, already integrated, tested.
- ASH `mcp_hub/rea` is assigned to the code-analysis capability in the Development Studio (currently unavailable because its stdio server did not start, but it is the designated integration point).
- Serena adds symbol *refactoring* (rename, safe-delete, insert around symbol) and type hierarchy that `repo_intel` does not, but at the cost of a heavy runtime.

**Compatibility.**
- AntiGem / ASH: connecting to a Serena stdio server is technically possible, but ASH must not incorporate Serena code (GPL-3.0-or-later vs ASH Apache-2.0). Reference only; do not incorporate code.
- OpenCode: stdio MCP server; `agent`/`desktop-app` context (no dedicated `opencode` context).
- Codex / Claude Code: `--context codex` / `--context claude-code`.
- Android ARM64 / Termux-proot: Python runs on Termux but uv is not installed; each language server adds weight (pyright needs Node). Not verified on ARM64/Termux. Heavy for a 6 GB Snapdragon 732G device.

**Verdict.** Do not adopt. GPL-3.0-or-later, heavy runtime (uvx + Python 3.13 + multiple language servers), redundant with `core/repo_intel`, and not verified on this device. Serena's symbol-refactoring features are noted as a future option only if a lightweight, licence-compatible path emerges.

### 2. upstash/context7
**Evidence.** `server.json` declares stdio (`@upstash/context7-mcp` 4.0.3, optional `CONTEXT7_API_KEY`) and a remote streamable-https endpoint `https://mcp.context7.com/mcp`. `packages/mcp/src/index.ts` exposes `resolve-library-id` and `query-docs`. `skills/context7-mcp/SKILL.md` documents the resolve → select → fetch flow. `plugins/opencode` exists and `opencode-prerequisites` wires context7 as a remote OpenCode MCP server. Licence: MIT.

**Compatibility.**
- AntiGem / ASH: can be added to `config/mcp_servers.json` as an http server (remote) with an optional `CONTEXT7_API_KEY` header. ASH's `mcp_hub` already redacts secrets and screens untrusted output. No code to incorporate; pure configuration.
- OpenCode: native support via `plugins/opencode`; `opencode-prerequisites` includes it as the default docs server.
- Codex / Claude Code: works over MCP stdio or remote HTTP.
- Android ARM64 / Termux-proot: the remote endpoint needs only network; the stdio CLI needs Node 22.13+ (installable in Termux via `pkg install nodejs`, not verified). Works on ARM64.

**Verdict.** Candidate for adoption as a *read-only docs server*, gated on (a) adding an http entry to `config/mcp_servers.json` and (b) the user optionally setting `CONTEXT7_API_KEY`. No key = lower rate limits, still functional. Does not spend money.

### 3. microsoft/playwright-mcp
**Evidence.** `package.json`: `@playwright/mcp` 0.0.88, engines `node >= 20`, deps `playwright`/`playwright-core` 1.67.0-alpha-2026-12-17, stdio transport. `cli.js` exposes Playwright tools over MCP. `README.md` explicitly contrasts CLI+SKILLS vs MCP: "CLI invocations are more token-efficient: they avoid loading large tool schemas and verbose accessibility trees into the model context... MCP remains relevant for ... long-running autonomous workflows where maintaining continuous browser context outweighs token cost concerns." Licence: Apache-2.0.

**Compatibility.**
- AntiGem / ASH: ASH already has `browser_mcp` (in-app browser, 18 tools, connected and available per the verified matrix) plus `custom_plugin_developer_mcp` and `mini_app_developer_mcp`. Playwright-mcp would duplicate browser automation and add heavy browser binaries. Redundant with existing integration.
- OpenCode: `opencode-prerequisites` wires `playwright` as a local OpenCode MCP server (launcher `~/.local/bin/oc-playwright-mcp`, falls back to Playwright's Chromium).
- Codex / Claude Code: works over MCP stdio.
- Android ARM64 / Termux-proot: Playwright needs Chromium + system deps; not Termux-friendly and heavy for the device. Not verified.

**Verdict.** Do not adopt. ASH already reuses its in-app browser integration; the README itself prefers CLI+SKILLS for token-efficient coding agents.

### 4. github/github-mcp-server
**Evidence.** `server.json` declares stdio via Docker/OCI image `ghcr.io/github/github-mcp-server` (OAuth callback port 127.0.0.1:8085, optional `GITHUB_PERSONAL_ACCESS_TOKEN`) and remote `https://api.githubcopilot.com/mcp/` (Authorization header, PAT or App token). `go.mod`: Go 1.27.4, `google/go-github/v92`, MCP Go SDK. `pkg/scopes`, `pkg/github`, `internal/oauth`. Licence: MIT.

**Compatibility.**
- AntiGem / ASH: ASH has no GitHub server configured today. Adding it needs a GitHub PAT or OAuth (credential → gate) and network to GitHub API (external service → gate). `jarvis_mcp` already exposes `jarvis_github_*` (clone/create repo/list/status) — a smaller, already-integrated GitHub surface.
- OpenCode / Codex / Claude Code: works over MCP stdio or remote HTTP with a PAT.
- Android ARM64 / Termux-proot: Go cross-compiles to ARM64, but the stdio mode is Docker-based and Docker is unavailable in Termux/proot; remote mode needs network + PAT. Not verified.

**Verdict.** Gated: adding a GitHub MCP server requires a credential (PAT/OAuth) and an external service call. Preserve as reference; do not wire without approval. Reuse the existing `jarvis_mcp` GitHub subset instead.

### 5. Sunderrrr/opencode-prerequisites
**Evidence.** `VERSION` 1.1.0. `profiles/packs.tsv` is the single source of truth: `core` (ceo, architect, rust, backend, frontend, qa, security, debugger, researcher, review, verify-app, integrator + skills anti-ia-detection, code-mode, git-commit, grill-me, handoff, project-onboarding, safe-refactor, tdd, web-research), plus design/devops/floci packs and an `addons/android` module. `config/opencode.jsonc` shows the permission model: heavy tool classes denied globally (`rea_*`, `mobile_*`, `semgrep_*`, `chrome-devtools_*`) and granted per agent only when needed; `task: "*"` allow; `default_agent: ceo`; `subagent_depth: 1`; compaction buffer 10%. `install.sh` backs up then writes `~/.config/opencode` — it overwrites user config. Licence: MIT.

**Compatibility.**
- AntiGem / ASH: OpenCode-native; ASH is not OpenCode. Patterns (CEO delegation, per-agent permission scoping, compaction) are reusable as design references, not as installable code. Do not run `install.sh` (would overwrite `~/.config/opencode`).
- OpenCode: designed for it, fully compatible.
- Codex / Claude Code: not applicable (OpenCode-specific config).
- Android ARM64 / Termux-proot: installer targets desktop Linux distros; the android addon needs Podman/WSL2. Not Termux.

**Verdict.** Reuse patterns only (delegation, deny-by-default permissions, compaction). Do not install; do not overwrite `~/.config/opencode`.

### 6. techbuzzz/awesome-opencode
**Evidence.** `agents/` (AGENTS-astro.md, AGENTS-dotnet.md, AGENTS-go.md), `skills/` (code-review, dotnet-expert, git-flow, go-expert, nextjs-dev, nuxt-dev, security-audit, tailwind-ui, tdd, typescript-astro), `configs/` (opencode-astro/dotnet/go/starter.jsonc), `docs/` (mcp-quick-reference, skills-quick-reference). Each skill has `name`, `description`, `license`, `compatibility: opencode` frontmatter. Licence: MIT.

**Compatibility.** OpenCode-native reference collection. Same caveat as #5: patterns reusable, nothing to install into ASH.

**Verdict.** Reuse skill/agent definitions as reference (e.g. code-review, security-audit, tdd) when authoring ASH guidance. Do not install.

## Cross-cutting assessment

| Objective | Assessment |
|-----------|------------|
| Compatibility with AntiGem/OpenCode/Codex/Claude Code | context7 and github-mcp-server work via MCP http/stdio with all four. serena names codex/claude-code contexts. opencode-prerequisites/awesome-opencode are OpenCode-specific. AntiGem/ASH consumes MCP servers through its own `mcp_hub`, not as an OpenCode client. |
| Specialist agents / reusable skills / MCP tools | Serena (symbol refactor), context7 (docs), playwright-mcp (browser), github-mcp-server (GitHub), opencode-prerequisites (31 agents/18 skills), awesome-opencode (9 skills). |
| Reuse existing Android, browser, terminal, REA, GitHub integrations | ASH already integrates `extension_android-dev`, `browser_mcp`, `terminal_mcp`, `rea` and `jarvis_mcp` (GitHub subset) — all in the verified matrix. No new integration needed. |
| Shared agent/skill architecture | ASH's `mcp_hub` (registry/router/orchestrator/permissions/discovery/studios) is already the shared layer. Researched repos are mostly client-side OpenCode configs, not servers to merge into ASH. |
| Reduce context / duplicate tool definitions | context7 (fetch docs instead of pasting them) and opencode-prerequisites' deny-by-default permission model are the applicable patterns. |
| Intelligent model routing / task delegation | ASH already has `providers/llm.py` (priority/fallback/cooldown/quota router) and `automation/agents.py` (planner/coder/reviewer/tester roles). opencode-prerequisites' CEO→specialist delegation is a usable pattern. |
| SAGE as independent approval gate | Unchanged. ASH's `PermissionPolicy` (reads auto; write/publish/payment/destroy approval-gated, never auto-approved) is the local equivalent; none of the researched repos bypass it. |
| Android ARM64 / Termux-proot | context7 (remote endpoint) and lightweight stdio servers are most suitable; playwright-mcp (browser binaries) and serena (language servers) are heavy; opencode-prerequisites targets desktop. None verified on this device beyond git clone. |
| Licensing | ASH is Apache-2.0. serena is GPL-3.0-or-later → do not incorporate its code. All others MIT → compatible. |
| Security / maintenance | All MCP servers treat input as untrusted; credentials via env only (never in config). ASH redacts secrets and screens output. Maintenance: serena and context7 are actively versioned; playwright-mcp and github-mcp-server are vendor-backed; opencode-prerequisites and awesome-opencode are community kits. |

## Recommendation

1. **Adopted (read-only, non-gated):** shared agent/skill/MCP catalog added (`mcp_hub/catalog.py` + `agent_skill_catalog.json`) recording the researched servers, agents and skills with licence, compatibility and adoption status.
2. **Adopted:** `context7` wired as an http MCP server in `config/mcp_servers.json` (2026-12-21). Read-only docs server; works without a key (free tier), optional `CONTEXT7_API_KEY` header for higher rate limits. Connectivity + `resolve-library-id`/`query-docs` verified end-to-end. No credentials stored in config.
3. **Wired, gated:** `github-mcp-server` config entry added to `config/mcp_servers.json` (2026-12-21), disabled by default, auth exclusively via `GITHUB_PERSONAL_ACCESS_TOKEN` env var, read-only default. To activate: set the token and flip `enabled: true`. Connectivity cannot be tested without a real token. Reuse `jarvis_mcp` GitHub subset (`jarvis_github_clone/create_repo/list_repos/status`) in the meantime.
4. **Do not adopt:** serena (GPL-3.0-or-later + heavy uvx/language-server runtime + redundant with `core/repo_intel`, not verified on ARM64/Termux), playwright-mcp (redundant with `browser_mcp` + heavy binaries), opencode-prerequisites/awesome-opencode (install would overwrite OpenCode config; patterns only).

## Remaining gated decision

Activating `github-mcp-server` remains gated (requires a real `GITHUB_PERSONAL_ACCESS_TOKEN` + `enabled: true` + network to GitHub). Nothing further changed until you select.
