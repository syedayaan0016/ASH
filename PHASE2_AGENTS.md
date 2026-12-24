# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 2: Agents

## 2.1 agent configuration using shared provider infrastructure

### TITAN (implementation orchestrator)
- **Role**: Splits goals into bounded tasks, delegates to specialist agents, owns task handoffs and integration sequencing
- **Never implements code itself** and never bypasses the SAGE approval gate
- **Specialization**: coordination
- **Capabilities**: orchestration, delegation, task-splitting, handoff-management, integration-sequencing
- **Harnesses**: ash, opencode, codex, antigem
- **Required providers**: reasoning
- **Tools**: read, write, test, shell, git-read
- **Context scope**: project_instructions, architecture_docs, task, agent_results, approved_decisions, git_state
- **Gate role**: True (requires SAGE approval for gated actions)
- **Constraints**:
  - TITAN delegates implementation to non-gate specialists only
  - TITAN may not approve its own work; SAGE approval is required for spending, destructive changes, credential changes and external publishing
  - TITAN owns task ownership and handoff records; it never merges without a passing verification step

### SAGE (independent auditor and approval gate)
- **Role**: Reviews plans, code, permissions and security findings; issues VERIFIED/PARTIALLY VERIFIED/UNVERIFIED/FAILED classifications
- **Never implements code**, never modifies runtime state, and cannot be bypassed by TITAN or any specialist
- **Specialization**: governance
- **Capabilities**: audit, approval-gate, security-review, classification, permission-enforcement
- **Harnesses**: ash, opencode, codex, antigem
- **Required providers**: review
- **Tools**: read, git-read
- **Context scope**: project_instructions, architecture_docs, task, agent_results, approved_decisions, git_state
- **Gate role**: True
- **Constraints**:
  - SAGE is read-only: it audits and classifies; never writes or executes
  - SAGE classification is final for gated actions: spending, destructive changes, credential changes, external publishing
  - TITAN must not bypass SAGE; any bypass attempt is a FAILED finding

### RESEARCHER (repository and dependency research)
- **Role**: Researches AI provider availability, model catalogs, dependency management
- **Specialization**: research
- **Capabilities**: research, fetching, analysis, dependency tracking
- **Harnesses**: ash, opencode, codex, antigem
- **Required providers**: research (can use web search, model catalog lookup)
- **Tools**: read, network (fetch)
- **Context scope**: project_instructions, architecture_docs, task
- **Gate role**: False (non-gate specialist)

### OPTIMIZER (performance and efficiency)
- **Role**: Model routing optimization, quota management, efficiency analysis
- **Specialization**: optimization
- **Capabilities**: performance tuning, efficiency analysis, quota optimization, fallback strategy
- **Harnesses**: ash, opencode
- **Required providers**: optimization (can use provider status, quota tracking)
- **Tools**: read, compute
- **Context scope**: project_instructions, architecture_docs, task
- **Gate role**: False (non-gate specialist)

## 2.2 shared provider infrastructure

All four agents share access to:
- **Provider registry** (`providers/registry.py`): 11 providers with declarative metadata
- **LLMRouter** (`providers/llm.py`): unified `chat()` adapters, capability/availability filters, cooldown, failover, local fallback, cancellation, redacted errors
- **Quota manager** (`providers/quota.py`): persistent per-provider requests/tokens/day, 429s, cooldowns, locked atomic writes
- **MCP hub** (`mcp_hub/`): local execution gateway, permissions, validation, timeouts, audit, orchestration
- **Agent registry** (`shared/agents/__init__.py` + `shared/agents/*.json`): 20 canonical specialists unified via `SharedRegistry.load()`

**No duplicate quota source** — all agents delegate to the existing `providers.llm.get_router()` and `providers.quota.get_quota_manager()`.

## 2.3 preventing duplicate tasks and unnecessary parallel execution

### Task ownership model
- Each task has `owner_agent_id` set at creation
- Task status transitions tracked in collaboration DB (`collaboration/store.py`)
- `retry_count` and `max_retries` (default 3) prevent infinite retries
- `FAILED → QUEUED` only if `retry_count < max_retries`; otherwise `FAILED → BLOCKED`

### SAGE independence from TITAN approval
- SAGE verdicts require `reviewer != author` (enforced via DB CHECK constraint and `sage.py` `issue_verdict()`)
- SAGE may never self-approve or approve TITAN's unconfirmed claims
- Gated actions always require explicit owner authorization recorded in `automation/state/approvals.json`
- Engine orchestrator calls `sage.issue_verdict()` independently; TITAN may not override

### Agent coordination flow
1. TITAN creates a task via `collaboration.api.handle_create_task()`
2. Task enters `REVIEW_REQUIRED` state
3. SAGE independently verifies via `sage.issue_verdict()` 
4. verdict persists; engine transitions task to terminal status
5. No direct TITAN → SAGE approval bypass possible

