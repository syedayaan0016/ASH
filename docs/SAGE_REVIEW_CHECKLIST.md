# Proposed SAGE Review Checklist — ASH Shared Ecosystem Expansion

Independent reviewer instructions: classify each item as
**VERIFIED** / **PARTIALLY VERIFIED** / **UNVERIFIED** / **FAILED**.
TITAN must not assign these verdicts. Record evidence (file:line, test output)
for every classification. SAGE approval is required before any gated action
(GitHub MCP activation, write operations, credential changes, external
publishing).

## A. Repository state (Phase 1)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| A1 | Working tree state captured (git status, branch, HEAD) | | `docs/SAGE_RELEASE_INVENTORY.md` |
| A2 | No commits/pushes/tags/releases made | | `git log` (HEAD d8c6f14, nothing ahead) |
| A3 | New files separated from pre-existing untracked | | `docs/SAGE_RELEASE_INVENTORY.md` |
| A4 | No tracked file modified by this session | | `git diff --name-only` (only pre-existing mods) |

## B. Release inclusion (Phase 2)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| B1 | `docs/SAGE_RELEASE_INVENTORY.md` complete and accurate | | file itself |
| B2 | No credentials/secrets/user data in new deliverables | | secret scan + `test_*_secret_free` |
| B3 | Generated/temporary artifacts excluded (`__pycache__`, `automation/state/`, `memory/`) | | `.gitignore`, inventory Category C |

## C. Security audit (Phase 3)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| C1 | GitHub MCP disabled by default (`enabled: false`) | | `config/mcp_servers.json` |
| C2 | GitHub auth exclusively via `GITHUB_PERSONAL_ACCESS_TOKEN` env var | | `config/mcp_servers.json` header; `test_github_mcp_config.py` |
| C3 | No hardcoded tokens in new files | | secret scan; `test_mcp_catalog.py::test_entry_shapes_are_public_and_secret_free` |
| C4 | Disabled server reports unavailable, exposes 0 tools | | `mcp_hub.registry.status()`; router match test |
| C5 | WRITE/PUBLISH/PAYMENT/DESTROY require explicit approval | | `mcp_hub.permissions._NEVER_AUTO`, `PermissionPolicy`; orchestrator `policy.check` before call |
| C6 | READ auto-approved; WRITE blocked without approval | | `PermissionPolicy.check` tests |
| C7 | Handoff records use 0600 permissions; traversal rejected | | `adapters.ash` (0o600); `test_ash_adapter.py` |
| C8 | Gate roles (titan/sage) read-only: edit/bash deny | | adapter `render_agent` output; `test_registry.py` gate roles |
| C9 | No SAGE bypass by TITAN | | `titan.json` constraints; `sage-gate.md` policy |
| C10 | Transport bounds redirects/timeouts | | `mcp_hub.transport` source |

## D. Architecture & integration (Phase 4)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| D1 | Single canonical source per agent id (no drift) | | `SharedRegistry.load()`, source attribution test |
| D2 | No duplicate capability signatures | | registry `validate()`; `test_no_duplicate_capability_signature` |
| D3 | Gate roles cannot implement; SAGE un-bypassable | | `titan.json`/`sage.json` constraints; policies |
| D4 | Adapters read-only; never write `~/.config/opencode` | | adapter source (no config write) |
| D5 | Context7 adopted & verified end-to-end | | connectivity + `resolve-library-id`/`query-docs` test |
| D6 | Serena deferred (do-not-adopt); not integrated | | `agent_skill_catalog.json`; `EXTERNAL_MCP_RESEARCH.md` |
| D7 | No duplicate capabilities with existing integrations | | capability overlap analysis in research doc |

## E. Benchmark reproducibility (Phase 5)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| E1 | 76 requests, 7,031 tokens, 0 errors, $0.00 | | `token_report.py` output (actual quota-store data) |
| E2 | Focused-prompt saving 41.18% (85→50 tokens) | | `token_report.py` (labeled synthetic local-text estimate) |
| E3 | Actual vs synthetic clearly distinguished | | `docs/TOKEN_EFFICIENCY_REPORT.md`, `token_report.py` notes |
| E4 | No live provider calls / no credits spent | | report notes ("no provider call") |

## F. Quality verification (Phase 6)

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| F1 | Full regression: 827 passed, 3 skipped | | `pytest tests/ -q` |
| F2 | Targeted new tests: 38 passed | | `pytest tests/test_github_mcp_config.py ...` |
| F3 | Ruff clean on changed Python files | | `ruff check shared/ adapters/ ...` |
| F4 | JSON/config valid (5 files) | | `json.load` validation |
| F5 | Adapters render correctly (OpenCode/Codex/Claude/ASH) | | render tests pass |
| F6 | No newly introduced failures | | regression comparison |

## G. SAGE verdict

| Item | Classification (VERIFIED / PARTIALLY VERIFIED / UNVERIFIED / FAILED) |
|------|----------------------------------------------------------------------|
| Overall code quality | |
| Security controls | |
| Permission enforcement | |
| Architecture soundness | |
| Benchmark accuracy | |
| Release readiness | |

**SAGE approval: [ ] GRANTED  [ ] DENIED  [ ] PENDING (findings to remediate)**

Reviewer: ____________________  Date: __________

Notes / required remediation before approval:

__________________________________________________
__________________________________________________
