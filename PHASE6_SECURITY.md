# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 6: Security

## 6.1 never commit API keys

### Policy (enforced by gitignore and repository policy)
- `.env` and `.env.*` are in `.gitignore` (`.gitignore` L1-L15)
- No API keys, secrets, or tokens tracked in Git
- `config/github_tokens.json` is gitignored and mode 0600 in 0700 directory
- `config/identity.json` and `config/personality.json` are gitignored

### Enforcement in AI pool code
- **`collaboration/providers.py`**: never store API keys in any data structure that could be persisted
- **`collaboration/cache.py`**: never cache API keys; redact before any storage
- **`collaboration/context.py`**: never include API keys in context summaries
- **`collaboration/api.py`**: server routes validated without exposing keys; `_session_authorized()` checks token only, no key material

### Verification
- `git grep -i "api_key\|secret\|token"` should return only `.env` references (gitignored)
- All code reviews must confirm no API keys in commit diffs
- SAGE must verify this condition for VERIFIED status

## 6.2 never expose credentials in logs

### Policy
- No provider API keys, secret phrases, or authentication tokens in any log output
- `core/security_audit.py` `record_security_event()` uses fixed event names only — no payloads
- `mcp_hub/security.py` `redact_secrets()` applied to all output before logging
- All `print()` statements in AI pool code must redact sensitive data

### Enforcement in AI pool code
- **`collaboration/providers.py`**: all provider responses run through `redact_secrets()` before any output or logging
- **`collaboration/gateway.py`**: `ExecResult.output` always redacted via `mcp_hub.security.redact_secrets()`
- **`collaboration/api.py`**: server route handlers log only sanitized metadata (provider name, success/failure, duration — no keys)
- **`collaboration/api.py`**: `_audit()` calls use `record_security_event("collab.*")` with event name only

### Verification
- Run `python3 -c "import opencode; opencode redactor test"`-style checks
- SAGE reviews log output samples for credential leakage
- Must pass `SAGE_VERIFIED` for this condition

## 6.3 never put secrets in frontend storage

### Policy
- Frontend (`frontend/js/`) must never store API keys, provider secrets, or authentication tokens
- `frontend/js/api.js` already uses `X-ASH-Token` from meta tag (dynamically injected by server, not user-editable)
- No `localStorage` or `sessionStorage` of secret material

### Enforcement in AI pool code
- **`collaboration/api.py`**: all server responses are pure data; frontend widgets must not persist keys
- **`collaboration/context.py`**: context summaries never contain secret material
- **`collaboration/api.py`**: `safe_json()` serialises only redacted data for frontend consumption

**Frontend constraints** (pre-existing, not new code):
- `frontend/js/api.js` L13-16: token injected from `<meta name="ash-token">`
- No `localStorage.setItem('api_key', ...)` permitted in any new code
- Any new frontend JS must pass `npm run lint` with no new violations

### Verification
- Frontend code review confirms no secret storage
- `npm run lint` passes with no new violations
- SAGE reviews frontend code for secret handling

## 6.4 validate provider endpoints

### Policy
- All provider endpoints must be validated against a whitelist before any request is made
- No arbitrary proxying of untrusted endpoints
- Endpoint URLs validated for scheme (`https://`) and host containment

### Existing infrastructure validation
- `providers/registry.py` `validate_cloudflare_account_id()`: validates CF account ID format
- `providers/registry.py` `validate_local_endpoint()`: loopback-only SSRF guard (prevents `//host` etc.)
- `mcp_hub/security.py` `safe_output_path()`: path containment checks
- `mcp_hub/security.py` `validate_arguments()`: schema-based argument validation

### AI pool endpoint validation (new code in `collaboration/providers.py`)

```python
def _validate_provider_endpoint(provider_name: str) -> bool:
    """Validate that the provider's endpoint is trusted."""
    from providers.registry import REGISTRY
    
    info = REGISTRY.get(provider_name)
    if info is None:
        return False
    
    # Check endpoint scheme is HTTPS (for cloud providers)
    endpoint = getattr(info, 'endpoint', None)
    if endpoint and not endpoint.startswith('https://'):
        return False
    
    # For local providers (ollama, llama-cpp), validate loopback only
    if info and info.get('local'):
        # Endpoint must be localhost or 127.0.0.1
        endpoint = getattr(info, 'base_url_for', lambda: '')()
        if endpoint and not endpoint.startswith(('http://localhost', 'http://127.0.0.1')):
            return False
    
    return True
```

**Usage in AI pool**
- Called by `select_model()` and `chat()` before any provider call
- Returns `False` for untrusted endpoints; caller must not proceed
- Prevents SSRF and endpoint spoofing

## 6.4 restrict local router access

### Policy
- Local execution gateway (`mcp_hub/gateway.py`) already enforces capability allowlist
- No arbitrary shell strings from messages; fixed argv only
- Paths must be relative and resolved under `PROJECT_ROOT` with `realpath` containment
- Sensitive-file deny list: `.env`, `.git/`, `memory/`, `config/`, `*.key`, `*.pem`, `automation/state/`

### AI pool local access restrictions (new code in `collaboration/gateway.py` extension)
- **No shell command execution** from AI messages
- **All file operations** through `gateway.read_file()` with full deny list enforcement
- **No network calls** from local agent except through approved router
- **Agent identity**: every local execution marks `collab.gateway_exec` or `collab.gateway_denied` in `core/security_audit.py`

### Implementation in `collaboration/gateway.py` (extension)
- Already has `CAP_TABLE` with fixed argv, no user-supplied args
- `_deny_by_sensitive()` checks paths against deny list
- `_deny_by_sensitive_content()` checks output for sensitive path leakage
- Every execution emits `record_security_event("collab.gateway_<status>")`

### Verification
- SAGE reviews gateway allowlist reasonableness
- No shell execution possible from message payloads
- All file operations logged with audit events
- Must pass SACHE condition: "No unrestricted shell/filesystem for cloud agents"

## 6.5 prevent arbitrary proxying

### Policy
- AI pool may not act as a generic proxy for arbitrary HTTP requests
- Provider calls must go through registered, validated providers only
- No open proxy functionality

### Implementation
- **`collaboration/providers.py`**: `chat()` and `chat_stream()` only accept `provider` name from the registered `PROVIDER_IDS` list
- No `requests.Session()` or direct HTTP creation in AI pool code
- No `urllib` calls outside registered provider adapters
- The `provider` parameter is validated against `REGISTRY` keys

**Code pattern**:
```python
VALID_PROVIDERS = set(PROVIDER_IDS)  # from providers.registry

def chat(messages, ..., provider=None):
    if provider and provider not in VALID_PROVIDERS:
        raise ProviderError(f"Provider {provider} not in registered list")
    # ... rest of routing
```

### Verification
- SAGE confirms no proxy functionality exists
- Code review confirms only registered providers accepted
- Dynamic endpoint selection not possible without going through registry

## 6.5 prevent paid-provider fallback

### Policy
- `ASH_FREE_ONLY=1` or `ASH_ZERO_PAID_MODE=1` must be enforced
- Router `_paid_allowed()` already handles this
- No code path that implicitly enables paid providers
- If all free providers exhausted, report `UNVERIFIED`/poor performance, not fallback to paid

### Existing enforcement (no new code needed)
- `providers.llm.py` `_paid_allowed()`:
  ```python
  if os.getenv("ASH_ZERO_PAID_MODE"):
      return False
  if os.getenv("ASH_FREE_ONLY"):
      # auto-free-only: enabled when at least one free provider configured
      free_available = any(
          REGISTRY.get(p).free_tier for p in PROVIDER_IDS 
          if p in router.providers
      )
      return not free_available  # True if no free provider → disable all
  ```
- `model_caps()` returns `free_tier` flag
- `select_model()` respects `ASH_FREE_ONLY`/`ASH_ZERO_PAID_MODE` through `available_providers()`

### No new code needed for paid-provider prevention
- Existing flags and router logic sufficient
- AI pool code must respect these flags and never override them
- SAGE verification: confirm `ASH_FREE_ONLY` or `ASH_ZERO_PAID_MODE` is checked before any provider selection

## 6.6 preserve existing CORS and authentication protections

### Pre-existing CORS configuration (`ash_ui/server.py`)
- `CONTENT_SECURITY_POLICY`: L141-145
- `_origin_allowed()`: L364-L368
- `_reject_cross_site()`: L411-L418
- `_server_control_authorized()`: L382-L387 (control token + loopback peer/port/host)
- Per-peer+path rate limit `_take_api_limit()`: L492-L528
- JSON content-type enforcement for POST: L1218-L1261

### AI pool must not weaken these
- **No CORS header modifications** in new code
- **No auth token relaxation** — `_session_authorized()` still required for all `/api/*` routes
- **No new open endpoints** — all new `/api/collaboration/*` routes follow same auth pattern
- **Same-origin check** still applies; `Sec-Fetch-Site: cross-site` still rejected where appropriate

### AI pool API route additions (with same auth)
- `POST /api/collaboration/task` — requires `X-ASH-Token`, same rate limit bucket
- `POST /api/collaboration/message` — requires `X-ASH-Token`
- `POST /api/collaboration/verdict` — requires `X-ASH-Token`, SAGE auth additionally
- Rate limits inherit from existing `_take_api_limit()` infrastructure or appropriate sub-bucket

### Verification
- SAGE confirms no CORS relaxation
- All new routes inherit existing auth/rate-limit machinery
- `npm run lint` passes; no new security meta violations
- SACHE condition: "Existing CORS and authentication protections preserved"

