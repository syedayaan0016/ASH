# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 0 Audit

**Mission**: Implement an integrated AI Usage Pool for ASH using existing AntiGem/OpenCode infrastructure.
**Baseline**: `milestone/0.3.4-security-reliability` at HEAD `d8c6f14`
**SAGE review**: Pending (this mission's independent review)
**Working tree**: 109 modified files, 0 staged, 1 untracked (`AI_COLLABORATION_BRIDGE_AUDIT_PACKAGE/`)

## 0.1 repository audit

- **Branch**: `milestone/0.3.4-security-reliability`
- **HEAD**: `d8c6f14` (`Update agent-state: CI green on f6fe667`)
- **Modifications**: 109 files modified (core source, docs, frontend, tests, configs)
- **Uncommitted work**: Preserved (no reset/clean/git push performed)
- **Test baseline**: `python3 -m pytest -q` → `898 passed, 3 skipped` in ~115s

## 0.2 existing AI provider abstractions (verified)

### Provider registry (`providers/registry.py`)
- `PROVIDER_IDS`: gemini, groq, cloudflare-workers-ai, openrouter, sambanova, ollama, llama-cpp, openai, anthropic, perplexity, deepseek
- `free_tier` flags: gemini=True, groq=True, cloudflare-workers-ai=True, openrouter=True, sambanova=True, ollama=True, llama-cpp=True
- `free_tier=False`: openai, anthropic, perplexity, deepseek
- `free_tier=None`: (unset/unknown)
- Capabilities per provider: chat, json, streaming, system_prompt, local

### LLM router (`providers/llm.py`)
- `LLMRouter` with `_eligible()` check: cooldown, quota, `ASH_LOCAL_ONLY`, `ASH_FREE_ONLY`, `ASH_ZERO_PAID_MODE`, capabilities, paid-allowed
- 11 adapters: OpenAICompatible base + Gemini, Anthropic, Ollama and llama.cpp specializations
- `DEFAULT_PRIORITY` env `LLM_PROVIDER_PRIORITY`: `gemini, groq, cloudflare-workers-ai, openrouter, sambanova, ollama, llama-cpp, openai, anthropic, perplexity, deepseek`
- `_paid_allowed()`: `ASH_ZERO_PAID_MODE`, `ASH_FREE_ONLY` auto-free-only when free provider configured
- Router honors 429 `Retry-After`, cooldowns, quota accounting
- `__OpenAICompatible.chat()` and `_OpenAICompatible.chat_stream()` implement uniform interface

### Quota manager (`providers/quota.py`)
- `QuotaManager` with persistent JSON store (`automation/state/provider_quota.json`)
- `new_entry`: day, requests, input/output/cached tokens, daily_*, rate-limit responses, errors, cooldown_until
- Atomic writes with file lock + `flock`
- `is_exhausted()`: known limits → check; unknown → `False` (not treated unlimited)
- `record_request()`: increment counters, set cooldown on 429
- `_quota_store_last_error()`: tracks last error per provider

### Provider capabilities (`providers/capabilities.py`)
- `CAPABILITIES`: declarative chat/image provider list
- `image_providers`: helper

### Existing routing (`providers/routing.py`)
- Pure scorer exists but **intentionally unwired** from `LLMRouter` (docstring L7-9: "Wiring the scorer into `LLMRouter` is a separate, SAGE-gated step … never wired")
- `CATEGORY_REQUIREMENTS`, `task_requirements`, `ProviderFact`, `RouteDecision` (paid_fallback: "disabled")

## 0.3 OpenCode / AntiGem integration state

- **OpenCode**: present at `~/.opencode/` with bin utilities
- **AntiGem**: present as the chat application
- **No OpenCode/AntiGem bridge code** in ASH source beyond shared patterns referenced in `EXTERNAL_MCP_RESEARCH.md`
- **MCP hub** (`mcp_hub/`) provides local execution gateway over MCP tools with:
  - Permission classification (`mcp_hub/permissions.py`)
  - Security screening (`mcp_hub/security.py` — `redact_mapping`, `redact_secrets`, `safe_output_path`, `ensure_private_file`)
  - Orchestrator with approval gating (`mcp_hub/orchestrator.py`)
  - Tool catalog and discovery (`mcp_hub/catalog.py`, `mcp_hub/discovery.py`)

## 0.4 existing model routing & context management

- **Router priority** (`LLM_PROVIDER_PRIORITY` env): ordered list of provider names
- **Eligibility check** (`_eligible`): availability, cooldown, `ASH_LOCAL_ONLY`, paid gate, capabilities, quota
- **Quota tracking** (`provider_quota.json`): per-provider requests/tokens/day, rate-limit, cooldown
- **Context management** (`core/context.py`, `core/compaction.py`, `core/relevance.py`): dynamic context, retrieval, compaction, token accounting
- **Conversation store** (`core/conversation_store.py`): multi-conversation JSON persistence, active.json mirror, atomic writes
- **Memory** (`core/memory.py`): profile.json with categories, promotion/deligation, 0600 files in 0700 directory

## 0.5 existing tests and known blockers

### Test suite
- `898 passed, 3 skipped` (live-provider tests needing keys)
- Skipped: `tests/test_hybrid_providers.py`, `tests/test_live_provider_contract.py`, `tests/test_owner_portal.py` (opt-in `ASH_LIVE_TESTS=1`)

### Known blockers / gaps
1. **`routing.py` scorer unwired** — SAGE-gated, never integrated into `LLMRouter`
2. **No AI Usage Pool** — no integrated quota/provider pool for task-based model selection
3. **No usage router** — no task-based provider selection/infrastructure
4. **No usage history** — no persistent per-task usage logging
5. **No cooldown management** beyond existing `llm_cooldowns.json`
6. **No context efficiency** layer for AI pool (compact summaries, selective retrieval)
7. **No Android-specific constraints** documented for AI usage
8. **No security audit** of AI pool infrastructure
9. **No SAGE verification** of AI pool infrastructure

## 0.6 implementation plan (preliminary)

| Phase | Target | Key Deliverables |
|---|---|---|
| **Phase 1 — Providers** | Verify & integrate eligible zero-cost providers | Provider capability verification, authentication checks, tool calling tests, context limit verification, usage restrictions recorded, model capabilities recorded |
| **Phase 2 — Agents** | Configure TITAN/SAGE/RESEARCHER/OPTIMIZER | Agent configuration using shared provider infrastructure, duplicate task prevention, SAGE independence from TITAN approval |
| **Phase 3 — Usage Router** | Implement provider registry, model capability registry, task-based model selection, quota tracking, usage history, cooldown management, HTTP 429 handling, auth failure handling, bounded retries, compatible provider fallback, strict free-only routing |
| **Phase 4 — Context Efficiency** | Compact project summaries, selective file retrieval, incremental context, safe caching, agent handoff summaries, context compaction, duplicate request prevention, token usage reporting |
| **Phase 5 — Android Compatibility** | Target AntiGem Android environment: ARM64, 6 GB RAM, no root, locked bootloader, no separate Termux dep, no unnecessary daemons, avoid heavy local model inference, preserve existing loopback infrastructure |
| **Phase 6 — Security** | Never commit API keys, never expose credentials in logs, never put secrets in frontend storage, validate provider endpoints, restrict local router access, prevent arbitrary proxying, prevent paid-provider fallback, preserve existing CORS and authentication protections |
| **Phase 7 — Testing** | Test provider authentication, model availability, tool calling, quota exhaustion, rate-limit fallback, invalid credentials, network failure, context overflow, app restart persistence, free-only enforcement, credential leakage, existing ASH regression tests |

### Deliverables (final)
- Provider inventory
- Verified model inventory
- Agent configuration
- Usage router
- Quota tracking
- Automatic fallback
- Security audit
- Test report
- Git commit references
- Remaining blockers

**Success condition**: ASH can intelligently use its available legitimate free AI capacity, switch between compatible providers when necessary, preserve coding context and continue working without unnecessary interruptions.

**SAGE must independently report** VERIFIED, PARTIALLY VERIFIED, UNVERIFIED or FAILED for each milestone.

## 0.7 preserved user work

- All 109 modified files preserved (no git reset, clean, or force-push)
- All existing tests passing (898/898)
- No commits, pushes, or destructive operations performed
- `AI_COLLABORATION_BRIDGE_AUDIT_PACKAGE/` documented and preserved

AUDIT COMPLETE. Ready for Phase 1 — Providers.
