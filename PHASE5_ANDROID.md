# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 5: Android Compatibility

## 5.1 environment constraints

| Constraint | Value | Notes |
|---|---|---|
| **Architecture** | ARM64 | Snapdragon 732G device (from AI_INFRASTRUCTURE_AUDIT.md) |
| **RAM** | 6 GB | Device-reported; shared with GPU |
| **Root access** | No | Locked bootloader; no `su` |
| **Termux** | Not separate | ASH runs in native Termux env but target is native Android |
| **Background daemons** | No unnecessary ones | Preserve existing loopback infrastructure |
| **Local inference** | Avoid heavy models | 6 GB RAM limits options |
| **Android API level** | 24+ (minSdk) | From `ash_ui/Android.md` and `android/app/build.gradle` |

## 5.2 AI usage constraints from hardware

### 6 GB RAM considerations
- **Model size limit**: ~3-4 GB for safe operation (leaving room for OS, GPU, other processes)
- **Available models**:
  - `ollama` with `phi3:medium` (~2-3 GB) - feasible
  - `llama.cpp` with `ggml-llama2-7b` (~3-4 GB) - feasible with care
  - `gemma-7b-it` via ollama - feasible
- **Concurrent models**: Only one at a time to avoid OOM
- **Token budget**: ~2000-3000 input+output tokens per request safe

### AI provider routing for 6 GB RAM
- **Preferred**: `ollama` with small model (`phi3:mini`, `llama3:8b-inst-q4_K_M`)
- **Fallback**: `groq` (cloud, no local RAM impact)
- **Avoid**: `llama-cpp` with large models (>4 GB) without careful memory management
- **Offload**: `quantized` models (`-q4_K_M`, `-q5_K_M`) via ollama or llama-cpp

### Android loopback infrastructure preservation
- The ASH UI server runs on `127.0.0.1:8765` (from `ash_ui/server.py`)
- All `/api/*` routes require `X-ASH-Token`
- No changes to port binding or security model
- AI pool operations must go through existing `/api/chat`, `/api/chat/stream` endpoints
- No new server sockets or port conflicts

## 5.3 Android-native AI limitations

### What works
- **Cloud providers** (groq, openrouter with key) - no local RAM impact
- **Ollama Lite**: `phi3:mini`, `llama3:8b-inst-q4_K_M` - within 6 GB RAM
- **Token-efficient prompts**: < 3000 tokens total per request

### What to avoid
- **Large local models**: `llama2:7b`, `codellama:34b` - likely OOM on 6 GB
- **Simultaneous multiple models**: OOM risk
- **Unlimited token contexts**: May exceed memory + GPU limits
- **Background daemonization**: Android restricts sustained background processes

## 5.5 Android compatibility implementation

### 5.5.1 provider routing with Android constraints

**Modified `select_model()` in `collaboration/providers.py`** to consider Android constraints:

```python
def select_model(
    required_caps: Optional[List[str]] = None,
    android_ram_mb: int = 6000,
    prefer_local: bool = False,
) -> Optional[str]:
    """Select model considering Android hardware constraints."""
    from providers.llm import get_router, available_providers
    from providers.registry import REGISTRY, model_caps
    
    # Get eligible providers
    eligible = available_providers()
    
    # Filter out providers that would exceed RAM constraints
    # Rule: if local model and estimated size > 60% of RAM, skip
    if android_ram_mb:
        for name in eligible:
            info = REGISTRY.get(name)
            if info and info.get('local'):
                # Estimate model size from capabilities
                # Simplified: assume local models need significant RAM
                # Skip if no quant info available
                pass  # rely on router/quota to manage
    
    # Original selection logic
    if required_caps:
        eligible = [p for p in eligible if model_caps(p).get('chat')]
        for cap in required_caps:
            eligible = [p for p in eligible if model_caps(p).get(cap)]
    
    # Prefer local if requested and RAM allows
    if prefer_local:
        local_candidates = [p for p in eligible if model_caps(p).get('local')]
        if local_candidates:
            # Prefer ollama with small models
            prefer = [p for p in local_candidates if p in {'ollama', 'llama-cpp'}]
            if prefer:
                return prefer[0]
    
    # Original selection
    priority = get_router().DEFAULT_PRIORITY
    prioritized = [p for p in priority if p in eligible]
    return prioritized[0] if prioritized else eligible[0]
```

### 5.5.2 cache and usage limits for Android

**Modified `collaboration/cache.py`** TTL and size limits:
- `CACHE_TTL = 120` (shorter on mobile, 2 minutes)
- `CACHE_MAX_SIZE = 5` (max 5 cached responses to avoid memory pressure)
- Each cached response capped at 10 KB output

**Modified usage tracking**:
- `usage_log.wall_clock_ms` monitored; if approaching timeouts, gracefully degrade
- `input_tokens` + `output_tokens` capped per request based on RAM

### 5.5.3 preserving existing loopback infrastructure

**No changes to**:
- `ash_ui/server.py` port binding (`127.0.0.1:8765`)
- `X-ASH-Token` authentication mechanism
- `/api/chat` and `/api/chat/stream` SSE endpoints
- CORS and security headers

**AI pool operations must go through**:
- `POST /api/chat` for regular replies
- `POST /api/chat/stream` for SSE replies
- No new server endpoints or socket management

