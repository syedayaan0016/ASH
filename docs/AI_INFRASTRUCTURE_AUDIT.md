# ASH Hybrid AI Infrastructure Audit (read-only)

Date: 2026-12-22 · Branch `milestone/0.3.4-security-reliability` · HEAD `d8c6f14`
Scope: Missions 0-3 and 5-11 of the hybrid-AI mission, audited against the real
repository. This document changes no code. The provider/ecosystem inventory is in
`docs/FREE_AI_ECOSYSTEM.md`.

## 1. Baseline

| Item | Value |
|---|---|
| Working tree | 38 modified tracked files + 47 untracked paths, 0 staged, nothing committed |
| Test suite | `877 passed, 3 skipped` in the last launch gate (2026-12-22) |
| Launch gate | `scripts/launch_check.sh` **PASS** |
| Release gate | `scripts/release_check.sh` **PASS** (version 1.0.1) |
| Runtime deps | `requests`, `python-dotenv` only |
| Platform | Android/Termux, Snapdragon 732G, 6 GB RAM, Python 3.14.10 |

Installed dev tools: `ruff`, `node`, `npm`, `pnpm`, `gradle`, `java`, `ffmpeg`,
`git`, `gh`. Not installed: `ollama`, `llama-server`, `whisper`, `sqlite3` CLI,
`torch`, `transformers`, `mcp`, `langgraph`, `fastapi`, `flask`.

## 2. Existing architecture

| Layer | Implementation | Responsibility |
|---|---|---|
| Provider registry | `providers/registry.py` | Declarative metadata: endpoint, models, auth env var, capability flags, free/paid, known limits, privacy, health |
| Adapters + router | `providers/llm.py` (1889 lines) | Uniform `chat()`, native `stream()`, retries with backoff, cooldowns, failover, local fallback, cancellation, redacted errors |
| Quota manager | `providers/quota.py` | Persistent per-provider requests/tokens/day, 429s, cooldowns; locked atomic writes |
| Capability surface | `providers/capabilities.py` | Honest chat/image provider list for the UI |
| Images | `providers/images.py`, `image_history.py` | Hosted image generation, local history, signed URLs |
| Assistant | `core/assistant.py` | Chat flow, context assembly, provider use |
| Context | `core/context.py`, `relevance.py`, `compaction.py`, `context_engine/`, `token_optimizer/` | Working context, retrieval, compaction, token accounting |
| Memory | `core/memory.py`, `conversation_store.py` | User memory plus archived conversations |
| Agents | `automation/workforce/`, `automation/orchestrator.py`, `shared/agents/` | 19 specialists, approvals, progress, orchestration |
| Tools | `mcp_hub/` | MCP registry, permissions, validation, timeouts, audit, orchestration |
| Boundary | `ash_ui/server.py` | Loopback-only, per-server session token on `/api/*`, CSP, rate limits |

## 3. Existing vs required component matrix

| Mission requirement | Existing | Status |
|---|---|---|
| Provider registration | Declarative registry | **DONE** |
| Model discovery | Static model tuples per provider | **GAP** |
| Capability discovery | Static flags (`chat`, `json`, `streaming`, `system_prompt`, `local`) | **PARTIAL** (declared, not probed) |
| Authentication validation | Key presence + availability probe | **PARTIAL** (no live key validation call) |
| Request execution | `chat()` across 11 providers | **DONE** |
| Streaming | `chat_stream()` + SSE endpoint; Gemini/Ollama/Anthropic adapters single-chunk | **PARTIAL** |
| Tool/function calling | No `tools` capability or adapter path | **GAP** |
| Image/multimodal input | Image generation only; chat is text-only | **GAP** |
| Timeouts | Per-request timeouts | **DONE** |
| Retry policies | Bounded (3) with exponential backoff | **DONE** |
| Rate-limit handling | `Retry-After`, cooldowns | **DONE** |
| Quota tracking | Persistent quota store | **DONE** |
| Error normalization | `sanitize_error`, `ProviderError`, `StreamInterrupted` | **DONE** |
| Health checks | Availability probe + cached local probe | **PARTIAL** (no periodic health state) |
| Task-aware routing | Priority + eligibility + capability + privacy + latency | **PARTIAL** (no task categories, no per-decision explanation) |
| Circuit breaker | Cooldown timestamps | **PARTIAL** (no closed/open/half-open state machine) |
| Local intelligence | Ollama + llama.cpp adapters | **PARTIAL** (no hardware detection, model management or RAM-aware recommendations) |
| Agent orchestration | Workforce, approvals, progress, run records | **DONE** (budgets are per-run config; no per-agent model-call budget) |
| Memory separation | Memory vs conversation archive vs working context | **DONE** |
| MCP tool ecosystem | Registry, permissions, schema validation, timeouts, audit | **DONE** |
| Observability | Quota store, status payload, run progress | **PARTIAL** (no unified request/latency/fallback metrics) |
| Zero-spending default | Paid providers skipped while a free one works; `ASH_FREE_ONLY` | **DONE** |
| Deterministic mock tests | Extensive mocked provider/UI/MCP tests | **DONE** |

## 4. Provider capability matrix

Source: `providers/registry.py` as of this audit. "Free tier" is a provider-published allowance, not unlimited inference.

| Provider | Cost tier | Streaming | JSON | Tools | Image input | Local | Known limits in ASH |
|---|---|---|---|---|---|---|---|
| gemini | Free tier | no | no | no | no | no | unknown (429-driven) |
| groq | Free tier | yes | no | no | no | no | 30 rpm / 1000 day (estimate) |
| cloudflare-workers-ai | Free allowance | yes | no | no | no | no | unknown (Neuron budget not tracked) |
| openrouter | Free models | yes | no | no | no | no | 20 rpm / 50 day (estimate) |
| sambanova | Free tier | yes | no | no | no | no | 20 rpm |
| ollama | Local | no | no | no | no | yes | device RAM |
| llama-cpp | Local | yes | no | no | no | yes | device RAM |
| openai | Paid | yes | no | no | no | no | - |
| anthropic | Paid | no | no | no | no | no | - |
| perplexity | Paid | yes | no | no | no | no | - |
| deepseek | Unknown | yes | no | no | no | no | - |

Every provider currently declares `json: False`; no provider declares `tools`,
vision, audio or embeddings. Nine adapters exist (OpenAI-compatible base plus
Gemini, Anthropic, Ollama and llama.cpp specializations).

## 5. Capability gaps (ranked by value)

1. **Task-aware, explainable routing** - the router cannot say "coding task,
   chose A because of capability/quota/context, fallback B, paid disabled".
2. **Tool/function calling contract** - needed for MCP-native agent loops.
3. **Model/capability discovery** - model lists are static; a provider rename
   silently breaks a default.
4. **Unified observability** - quota data exists, but no per-request latency,
   fallback and failure-rate record.
5. **Hardware-aware local recommendations** - no RAM/CPU detection or model
   sizing for the 6 GB phone.
6. **Multimodal chat input** - image understanding is absent (generation is separate).
7. **Circuit-breaker state** - cooldowns work but state is not explicit.

## 6. Routing design (proposed, not implemented)

Keep the existing eligibility pipeline (auth, cooldown, quota, capabilities,
privacy, paid-safety, latency) and add a pure scoring layer in front of it:

```
route(task) -> RouteDecision
  task:      {category, required_capabilities, context_tokens, privacy, latency}
  candidates: eligible providers (existing filters, unchanged)
  score:      capability_match * 4 + free_tier * 2 + health * 2
              + quota_headroom * 2 - latency_penalty
  decision:   {selected, reasons[], fallbacks[], paid_fallback: "disabled"}
```

Categories map to required capabilities: conversation (chat), reasoning (chat +
large context), coding (chat), research (chat), summarization (chat + long
context), planning (chat), image understanding (vision - unavailable today),
audio (audio - unavailable), tool execution (tools - unavailable), offline
(local only). The decision object is returned to the caller and exposed in the
status payload; it never contains keys or prompt text. No paid model is ever
selected. This is an architecture-adjacent change and needs SAGE review before
implementation.

## 7. Fallback design

Existing behaviour already covers connection failures, downtime, 429s, quota,
bad credentials, context errors, unsupported capabilities, stream interruption
and malformed responses, with bounded retries, cooldowns, cancellation and
conversation preservation. Proposed increment: an explicit circuit breaker per
provider (`closed -> open(cooldown) -> half-open`) backed by the same quota file,
plus a fallback-event counter. Never retries indefinitely; never converts a free
request into a paid one. Implementation is small but touches provider state, so
it is SAGE-gated.

## 8. Agent orchestration design

Reuse the existing workforce instead of a new framework. Proposed additions:
explicit per-run budgets (`max_steps`, `max_model_calls`, `max_seconds`), a hard
delegation depth of 1 (no recursive spawning), and validated structured output
per agent. Existing approvals, progress records and cancellation remain. No new
framework (LangGraph, CrewAI, AutoGen) is justified: it would duplicate the
workforce.

## 9. Local intelligence assessment

- The device can realistically run 1-3B models at Q4 (≈0.7-2 GB) through
  llama.cpp; 7B Q4 (≈4.5 GB) leaves too little RAM for Android and ASH itself.
- Ollama and llama.cpp are already supported adapters; neither binary is
  installed here.
- Missing: RAM/CPU detection, model-size recommendation, model download
  verification and storage accounting. Downloading weights is an owner action.
- Image/video diffusion and Whisper-class models are not reliable on a
  Snapdragon 732G and are marked optional/unsuitable.

## 10. Memory and context

Existing separation is correct: durable memory (`core/memory.py`), conversation
archive (`core/conversation_store.py`), and a 30-message working context with
relevance/compaction. Retrieval sends only selected memory, not the database.
Remaining improvements are relevance tuning and retention controls, not
architecture. No change proposed in this audit.

## 11. Privacy and security assessment

Verified in the existing code/docs: backend-only keys with redaction; loopback
SSRF validation; account-id validation; `ASH_LOCAL_ONLY` removes all cloud
providers including fallback and explicit selection; local-only also blocks
cloud image generation; token-gated `/api/*`; MCP permissions and untrusted
arguments; chat Markdown rendered without HTML sinks (independently SAGE-reviewed
2026-12-22). Residual risks: free-tier providers receive prompts (public
privacy), no per-request privacy classification in the router, and hosted mode
is undecided. No new provider should be added without the same review.

## 12. Test evidence

Deterministic provider, quota, routing, streaming, MCP, memory, UI and security
tests run hermetically; live-provider tests are opt-in and skipped without keys.
Latest full run: `877 passed, 3 skipped`. This audit adds no tests because it
changes no code.

## 13. SAGE review package (for Phase C)

Scope for independent review: the routing scoring layer (§6), circuit breaker
(§7), per-run agent budgets (§8) and any dependency from
`docs/FREE_AI_ECOSYSTEM.md`. Hashes will be supplied with the implementation.
Classification requested: VERIFIED / PARTIALLY VERIFIED / UNVERIFIED / FAILED
per design, and an explicit privacy check for sending source or memory to any
new provider.

## 14. Blockers and next executable task

Blocked on owner decisions: live provider keys, hosted mode, operator identity,
per-agent execution architecture and spending, commit/push.

**Next executable task:** implement the pure, dependency-free `RouteDecision`
scoring layer with unit tests (no provider calls, no architecture rewrite), then
submit it to SAGE before wiring it into `LLMRouter`.
