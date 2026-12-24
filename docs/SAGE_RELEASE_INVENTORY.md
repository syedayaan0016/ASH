# SAGE Release Inventory — ASH Shared Ecosystem Expansion

Prepared: 2026-12-21
Branch: `milestone/0.3.4-security-reliability` (HEAD: `d8c6f14`)
Status: untracked working-tree content — nothing staged, committed, or pushed.

This inventory lists every relevant untracked file/directory and the tracked
modifications present in the working tree, with a release recommendation of
INCLUDE / EXCLUDE / REVIEW for each. It is an evidence record for independent
SAGE review, not a release manifest: no Git tracking was changed.

## Working-tree summary

- Tracked files: 171 (`git ls-files`)
- Tracked modifications (pre-existing, NOT from this session): 34 files
  (`git diff --stat`, 4118 insertions / 205 deletions). These are historical
  working-tree changes present before this session; they are listed for
  transparency only.
- Untracked directories: `adapters/`, `config/`, `core/context_engine/`,
  `core/repo_intel/`, `core/token_optimizer/`, `mcp_hub/`, `shared/`,
  `tests/agent_compatibility/` plus many pre-existing untracked test/docs files.
- Generated/temporary (gitignored, not part of source): `__pycache__/`,
  `.pytest_cache/`, `automation/state/`, `automation/logs/`, `memory/`,
  `config/identity.json`, `config/personality.json`.

## Category A — New files/directories introduced by this session

These are the deliverables of the shared-ecosystem expansion work.

### A1. `adapters/` — client configuration adapters (NEW)

| Path | Purpose | Related tests | Runtime deps | Release rec |
|------|---------|---------------|--------------|-------------|
| `adapters/__init__.py` | Package marker | `tests/test_ash_adapter.py`, `tests/agent_compatibility/test_adapters.py` | `shared.agents` | INCLUDE |
| `adapters/opencode/__init__.py` | Renders specialists to OpenCode agent Markdown (frontmatter + permission blocks) | `test_adapters.py::test_opencode_render_*` | `shared.agents`, pathlib | INCLUDE |
| `adapters/opencode/output/*.md` | Rendered OpenCode agent samples (18 non-gate agents) | `test_adapters.py` | none (sample output) | INCLUDE |
| `adapters/codex/__init__.py` | Renders specialists to Codex AGENTS.md | `test_adapters.py::test_codex_render` | `shared.agents` | INCLUDE |
| `adapters/codex/output/AGENTS.md` | Rendered Codex AGENTS.md sample | `test_adapters.py` | none (sample output) | INCLUDE |
| `adapters/claude/__init__.py` | Renders specialists to Claude Code CLAUDE.md | `test_adapters.py::test_claude_render` | `shared.agents` | INCLUDE |
| `adapters/claude/output/CLAUDE.md` | Rendered Claude Code CLAUDE.md sample | `test_adapters.py` | none (sample output) | INCLUDE |
| `adapters/ash/__init__.py` | ASH runtime adapter: unified registry + `HandoffRecord` structured handoffs with 0600 perms | `test_ash_adapter.py`, `test_handoffs.py` | `shared.agents` | INCLUDE |

- Runtime dependencies: none beyond ASH source (`shared.agents`, stdlib).
- Contains credentials/secrets: NO. Verified by secret scan + `test_*_secret_free` tests.
- Contains generated/local state: sample outputs are repo-local rendered docs, not runtime state.
- Notes: Adapters are read-only renderers — they never write `~/.config/opencode` or install anything. Callers decide where (if anywhere) to write rendered output, which is a gated configuration change.

### A2. `shared/` — shared agent/skill infrastructure (NEW)

| Path | Purpose | Related tests | Runtime deps | Release rec |
|------|---------|---------------|--------------|-------------|
| `shared/agents/__init__.py` | `SharedRegistry`: unifies ASH workforce registry + 7 new shared specialists; validates no duplicate capability signatures | `test_registry.py` | `automation.workforce.registry` | INCLUDE |
| `shared/agents/specialist_registry.json` | Canonical roster: 20 specialists, gate roles titan/sage | `test_registry.py` | none (data) | INCLUDE |
| `shared/agents/titan.json` | TITAN principal implementation orchestrator (gate role, read-only) | `test_registry.py` | none (data) | INCLUDE |
| `shared/agents/sage.json` | SAGE independent auditor/approval gate (gate role, read-only) | `test_registry.py` | none (data) | INCLUDE |
| `shared/agents/{database,devops,researcher,optimizer,automation}.json` | 5 new shared specialist definitions | `test_registry.py` | none (data) | INCLUDE |
| `shared/skills/__init__.py` | `load_index()`: load-on-demand skill library, secret-free | `test_skills.py` | none (data) | INCLUDE |
| `shared/skills/skills_index.json` | 7 reusable skills with client compatibility + native-format hints | `test_skills.py` | none (data) | INCLUDE |
| `shared/prompts/titan.system.md` | TITAN system prompt | none direct | none | INCLUDE |
| `shared/prompts/sage.system.md` | SAGE system prompt | none direct | none | INCLUDE |
| `shared/prompts/shared-prompt-format.md` | Shared prompt format for Codex/Claude/ASH | none direct | none | INCLUDE |
| `shared/policies/permissions.md` | Least-privilege permission policy matrix | none direct | none | INCLUDE |
| `shared/policies/sage-gate.md` | SAGE approval-gate policy | none direct | none | INCLUDE |
| `shared/policies/sage-review-status.md` | Documents SAGE review unavailable (limitation, not approval) | none direct | none | INCLUDE |
| `shared/scripts/token_report.py` | Token efficiency benchmark/report generator | none direct | `core.token_optimizer` | INCLUDE |

- Runtime dependencies: `automation.workforce.registry` (existing), `core.token_optimizer` (existing for the report script), stdlib only otherwise.
- Contains credentials/secrets: NO.
- Notes: Each agent id has exactly one canonical source (workforce registry or `shared/agents/`), preventing configuration drift. Gate roles (titan/sage) are read-only — never implement, never bypass.

### A3. `docs/EXTERNAL_MCP_RESEARCH.md` (NEW)

- Purpose: evidence-based compatibility matrix for 6 researched repositories (serena, context7, playwright-mcp, github-mcp-server, opencode-prerequisites, awesome-opencode) plus SomtoUgeh/dotfiles.
- Runtime deps: none (documentation).
- Release rec: INCLUDE (reference for SAGE; records do-not-adopt decisions with evidence).

### A4. `docs/TOKEN_EFFICIENCY_REPORT.md` (NEW)

- Purpose: token-efficiency report (76 requests, 7,031 tokens, 0 errors, 41.18% focused-prompt saving measured).
- Runtime deps: none (documentation; references `shared/scripts/token_report.py`).
- Release rec: INCLUDE.

### A5. `tests/test_ash_adapter.py` (NEW)

- Purpose: handoff path-containment (traversal rejection) + roundtrip.
- Runtime deps: `adapters.ash`, pytest.
- Release rec: INCLUDE (security-relevant: path traversal protection).

### A6. `tests/test_github_mcp_config.py` (NEW)

- Purpose: GitHub MCP config — disabled by default, env-var auth, missing-credential error, no duplicate entry.
- Runtime deps: `mcp_hub.registry`, pytest.
- Release rec: INCLUDE (security-relevant).

### A7. `tests/test_mcp_catalog.py` (NEW)

- Purpose: shared catalog loader validation, secret-free public view, adoption grouping.
- Runtime deps: `mcp_hub.catalog`, pytest.
- Release rec: INCLUDE.

### A8. `tests/agent_compatibility/` (NEW, 4 test modules)

- `test_registry.py`, `test_adapters.py`, `test_handoffs.py`, `test_skills.py` — 22 tests.
- Release rec: INCLUDE.

## Category B — Pre-existing untracked (present before this session)

These were untracked before this session. Listed for transparency; none were created or modified by this session except where noted.

| Path | Purpose | Related tests | Release rec |
|------|---------|---------------|-------------|
| `config/` (dir) | Runtime config: `mcp_servers.json` (modified by this session: added github-mcp-server entry), `identity.json`, `personality.json` | `test_mcp_hub.py`, `test_github_mcp_config.py` | REVIEW — `mcp_servers.json` contains a disabled github-mcp-server entry gated on a credential |
| `mcp_hub/` (dir) | ASH MCP hub: registry, router, orchestrator, permissions, discovery, service, security, studios, client, transport (catalog.py, capabilities.json, agent_skill_catalog.json modified by this session) | `test_mcp_hub.py`, `test_mcp_orchestrator.py`, `test_mcp_catalog.py` | REVIEW — core shared layer; modified files are additive |
| `core/context_engine/`, `core/repo_intel/` | Existing ASH context + code-intelligence modules | `test_context_engine.py`, `test_repo_intel.py` | INCLUDE (pre-existing ASH modules) |
| `core/conversation_store.py`, `core/state_lock.py` | Existing ASH conversation + state-lock modules | `test_conversation_store.py` | INCLUDE (pre-existing ASH modules) |
| `core/token_optimizer/` | Existing ASH token optimizer (tracker, reporter, estimator, cache, benchmark) | `test_token_optimizer.py` | INCLUDE (pre-existing ASH module; used by token_report.py) |
| `docs/FREE_INFRASTRUCTURE_INVENTORY.md`, `docs/LAUNCH_READINESS.md`, `docs/MASTER_EXECUTION_PLAN.md`, `docs/MCP_CAPABILITY_MATRIX.md`, `docs/MCP_DEMO.md`, `docs/MCP_INSTALLATION.md`, `docs/MCP_INTEGRATION.md`, `docs/SAGE_AUDIT_PACKAGE.md` (pre-existing, stale), `docs/SECURITY_HARDENING.md`, `docs/STREAMING_DESIGN.md`, `docs/UI_UX_AUDIT.md` | Pre-existing ASH documentation | various | REVIEW — some predate this session; `SAGE_AUDIT_PACKAGE.md` is superseded by this inventory + new package |
| `tests/mock_stdio_mcp.py`, `tests/support_mcp.py` | MCP test support | `test_mcp_hub.py` | INCLUDE (test support) |
| `tests/test_chat_stream_server.py`, `test_chat_ux.py`, `test_context_engine.py`, `test_conversation_store.py`, `test_mcp_hub.py`, `test_mcp_orchestrator.py`, `test_mcp_ui.py`, `test_provider_streaming.py`, `test_repo_intel.py`, `test_repo_intel_server.py`, `test_streaming_assistant.py`, `test_streaming_frontend.py`, `test_streaming_router.py`, `test_token_optimizer.py` | Pre-existing ASH tests | themselves | INCLUDE (pre-existing ASH tests) |

## Category C — Generated/temporary artifacts (gitignored, NOT release source)

| Path | Purpose | Release rec |
|------|---------|-------------|
| `__pycache__/` (multiple dirs) | Python bytecode | EXCLUDE (gitignored) |
| `.pytest_cache/` | pytest cache | EXCLUDE (gitignored) |
| `automation/state/`, `automation/logs/` | ASH runtime state/logs | EXCLUDE (gitignored, user runtime data) |
| `memory/` | ASH conversation memory | EXCLUDE (gitignored, user data) |
| `config/identity.json`, `config/personality.json` | User identity/personality | EXCLUDE (gitignored, user data) |

## Category D — Tracked modifications (pre-existing, NOT from this session)

34 tracked files modified before this session (see `git diff --stat`), including
`ash_ui/server.py`, `core/assistant.py`, `frontend/js/app.js`, `providers/llm.py`,
`payments/razorpay.py`, `tests/test_providers.py`, etc. These are historical
working-tree changes present before this session. Listed for transparency only;
this session did not modify any tracked file.

## Summary recommendations

| Category | Count | Recommendation |
|----------|-------|----------------|
| A — New deliverables (adapters, shared, docs, tests) | ~45 files | INCLUDE |
| B — Pre-existing untracked ASH modules/tests/docs | ~25 files/dirs | INCLUDE / REVIEW |
| C — Generated/temporary (gitignored) | — | EXCLUDE |
| D — Tracked modifications (pre-existing) | 34 files | REVIEW (historical, not from this session) |

**No credentials, secrets, or user data appear in Category A.** All new files are
read-only renderers, data definitions, or tests. Nothing was staged, committed,
or pushed.
