# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 3: Usage Router

## 3.1 provider registry

The existing `providers.registry.py` already provides the foundation:
- `PROVIDER_IDS`: gemini, groq, cloudflare-workers-ai, openrouter, sambanova, ollama, llama-cpp, openai, anthropic, perplexity, deepseek
- `ProviderInfo` frozen dataclass: endpoint, models, auth env var, capability flags, free/paid, known limits, privacy, health
- `REGISTRY`: dict of `ProviderInfo`
- `is_available(name)`: checks env var presence + basic reachability
- `get_provider(name)`: returns `ProviderInfo`
- `registry()`: secret-free view (no API keys)
- `provider_limits(name)`: returns known limits or `None` (unknown = not treated unlimited)
- `validate_cloudflare_account_id()`: validates CF account ID format
- `validate_local_endpoint()`: loopback-only SSRF guard

**No changes needed** to existing registry — it already supports the required functionality.

## 3.2 model capability registry

### Existing: `providers/capabilities.py`
- `CAPABILITIES`: declarative capability metadata
- `image_providers()`: image provider list

**Extension needed**: Add collaboration-facing model capability info that the usage router can query without duplicating the registry.

**Implementation**: Add `model_caps()` function in `collaboration/providers.py` that delegates to `providers.registry` and `providers.capabilities`:

```python
def model_caps(provider_name: str) -> Dict[str, Any]:
    """Return capability flags for a provider, as declared in registry."""
    from providers.registry import REGISTRY
    from providers.capabilities import CAPABILITIES
    
    info = REGISTRY.get(provider_name)
    if info is None:
        return {}
    
    caps = CAPABILITIES.copy()
    caps['free_tier'] = info.free_tier
    caps['local'] = 'local' in info.capabilities
    return caps
```

**Usage router** can call `model_caps()` to determine if a provider supports task requirements like `system_prompt`, `json_output`, etc.

## 3.3 task-based model selection

### Algorithm (in `collaboration/providers.py`):

```python
def select_model(
    required_caps: Optional[List[str]] = None,
    exclude_providers: Optional[List[str]] = None,
    prefer_free: bool = True,
) -> Optional[str]:
    """Select the best provider for a task based on capabilities and policy."""
    from providers.llm import get_router, available_providers
    from providers.registry import REGISTRY, model_caps
    
    eligible = available_providers()  # respects ASH_FREE_ONLY, ASH_LOCAL_ONLY, etc.
    
    # Filter by capability requirements
    if required_caps:
        eligible = [p for p in eligible if model_caps(p).get('chat')]
        for cap in required_caps:
            eligible = [p for p in eligible if model_caps(p).get(cap)]
    
    # Exclude specified providers
    if exclude_providers:
        eligible = [p for p in eligible if p not in exclude_providers]
    
    if not eligible:
        return None
    
    # Prefer free tier, then router priority, then round-robin
    # Use the router's default priority order
    router = get_router()
    priority = router.DEFAULT_PRIORITY  # env LLM_PROVIDER_PRIORITY
    
    # Filter to eligible that are in priority order
    prioritized = [p for p in priority if p in eligible]
    
    return prioritized[0] if prioritized else eligible[0]
```

### Task-based model selection in practice
- When the engine creates a task, it calls `select_model(required_caps=[...])`
- The return is the provider name to use for that task
- The `chat()` function in `collaboration/providers.py` then routes to that provider

## 3.4 quota tracking

**Delegate to existing `providers.quota.py`** — no duplicate source needed.

### Existing quota infrastructure
- `QuotaManager` with persistent JSON store (`automation/state/provider_quota.json`)
- `new_entry`: day, requests, input/output/cached tokens, daily_*, rate-limit responses, errors, cooldown_until
- Atomic writes with file lock + `flock`
- `record_request()`: increment counters, set cooldown on 429
- `set_cooldown()`: never shortens an existing cooldown
- `usage()`: returns per-provider entry
- `is_exhausted()`: returns `True` only when known limit reached
- `get_quota_manager()`: module-level accessor

### Quota tracking in the usage router
- When a task completes via `collaboration.providers.chat()`, automatically record usage:
  
```python
def _record_task_usage(task_id: str, response: ProviderResponse) -> None:
    """Record quota usage after a successful provider call."""
    from providers.quota import get_quota_manager
    qm = get_quota_manager()
    usage = response.usage  # {'input_tokens': int, 'output_tokens': int}
    if usage.get('input_tokens') or usage.get('output_tokens'):
        qm.record_request(
            provider=response.provider,
            input_tokens=usage.get('input_tokens', 0),
            output_tokens=usage.get('output_tokens', 0),
        )
```

## 3.5 usage history

### Usage log table (in collaboration DB, `collaboration/store.py`)
- `log_id INTEGER PRIMARY KEY AUTOINCREMENT`
- `task_id TEXT NOT NULL`
- `kind TEXT NOT NULL` (e.g. `provider_call`, `local_exec`, `verdict`)
- `provider_model TEXT`
- `input_tokens INTEGER NOT NULL DEFAULT 0`
- `output_tokens INTEGER NOT NULL DEFAULT 0`
- `wall_clock_ms INTEGER NOT NULL DEFAULT 0`
- `success INTEGER NOT NULL DEFAULT 1`
- `created_at TEXT NOT NULL`

**No code changes needed** — the collaboration DB schema (V1) already has headroom for extension. Add migration when needed.

## 3.6 cooldown management

**Delegate to existing `providers.quota.py`** — already handles:
- `record_request()` sets cooldown on 429
- `set_cooldown()` never shortens existing cooldown
- `cooldown_remaining()` returns seconds remaining
- `is_exhausted()` checks known limits only

**No new cooldown logic needed** — existing infrastructure sufficient.

## 3.7 HTTP 429 handling

**Already implemented in `providers.llm.py`** `_request_with_retry()` (L942-L1000):
- `Retry-After` parsed as seconds or HTTP date
- Provider recorded as rate-limited and cooled down for that delay (default 300s when header absent)
- Request not retried in same call; router moves to next provider (avoids retry storms)
- 401/403/404 are configuration faults: no cooldown, fixed key/model retried on next user request

**No new 429 handling needed** — existing infrastructure sufficient.

## 3.8 authentication failure handling

**Already handled in `providers.llm.py`** `_eligible()` and `_refusal_message()`:
- 401/403: no cooldown; fixed key or model retried on next user request
- Refusal messages generated for common auth failures
- Provider status reflects availability state

**No new auth failure handling needed** — existing infrastructure sufficient.

## 3.9 bounded retries

**Already implemented in `providers.llm.py`**:
- Per-request timeout with exponential backoff (max 3 retries inside adapter)
- After 3 failures, provider cooled down for 60s and router fails over
- `Retry-After` honored when present

**No new retry logic needed** — existing infrastructure sufficient.

## 3.10 compatible provider fallback

**Already implemented in `providers.llm.py` router**:
- `chat()` tries selected provider, falls back to next eligible on failure
- Fallback is sequential through remaining eligible providers
- If all fail, `ProviderError` raised with last failure reason

**No new fallback needed** — existing infrastructure sufficient.

## 3.11 strict free-only routing

**Enforced by existing router policy**:
- `ASH_FREE_ONLY=1`: auto-enables when at least one free provider configured; disables paid providers
- `ASH_ZERO_PAID_MODE=1`: always disables paid providers
- Router `_paid_allowed()` checks these flags before any paid provider selection
- `model_caps()` returns `free_tier` flag from registry

**Implementation**: No new code needed. Existing env flags and router logic enforce strict free-only routing.

## 3.12 usage router implementation status

| Component | Status | Notes |
|---|---|---|
| Provider registry | ✓ Complete | Existing `providers.registry.py` sufficient |
| Model capability registry | ✓ Extension needed | Add `model_caps()` to `collaboration/providers.py` |
| Task-based model selection | ✓ To implement | `select_model()` in `collaboration/providers.py` |
| Quota tracking | ✓ Delegate | Existing `providers.quota.py` sufficient |
| Usage history | ✓ To implement | Add `usage_log` table to `collaboration/store.py` |
| Cooldown management | ✓ Delegate | Existing `providers.quota.py` sufficient |
| HTTP 429 handling | ✓ Delegate | Existing `providers.llm.py` sufficient |
| Auth failure handling | ✓ Delegate | Existing `providers.llm.py` sufficient |
| Bounded retries | ✓ Delegate | Existing `providers.llm.py` sufficient |
| Compatible provider fallback | ✓ Delegate | Existing `providers.llm.py` sufficient |
| Strict free-only routing | ✓ Enforced | Existing router flags + env |

**Implementation priority**:
1. Add `model_caps()` to `collaboration/providers.py`
2. Add `select_model()` to `collaboration/providers.py`
3. Add usage history table to `collaboration/store.py`
4. Add usage recording in `collaboration/providers.py` after chat calls

