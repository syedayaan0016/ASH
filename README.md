# ASH — Autonomous Smart Helper

A privacy-conscious, Android-oriented personal AI assistant built in Python.
Current release: **v1.0.1 — Liquid Glass** — a local, zero-dependency web
interface on top of the v0.4.0 reliability foundation.

> This repository is Python-first. It is not yet a native Android application.
> Voice and device integration currently go through Termux commands.

## Vision

ASH should understand context, remember what the user approves, reason about
goals, use suitable models online or offline, run approved automation, and
remain controllable by its user. See `docs/PROJECT_ASH_MEMORY.md` for the
original long-term vision and `ASH_0.3_ROADMAP.md` for the 0.3 milestone plan.

## What works today (verified)

- **Conversation:** `python -m core.assistant` — multi-turn CLI with relevance-scored history, follow-up detection, dynamic topic/decision context and typed provider-error messages.
- **Memory:** user-controlled, off by default. `/memory on|off|add|list|update|delete|promote`. Internal/derived memories are **not injected** into prompts until explicitly promoted.
- **Providers:** `providers/llm.py` — 11 adapters (Gemini, Groq, Cloudflare Workers AI, OpenRouter, SambaNova, Ollama, llama.cpp, OpenAI, Anthropic, Perplexity, DeepSeek), capability/quota-aware priority routing, automatic fallback, bounded retries, `Retry-After` cooldowns, typed failure classification, local-only privacy mode and persistent quota accounting. See [`docs/PROVIDER_REGISTRY.md`](docs/PROVIDER_REGISTRY.md).
- **Voice:** `core/voice.py` — Termux TTS/STT loop with markdown cleaning.
- **Tasks:** `automation/task_manager.py` — file-locked state, atomic claim, heartbeat, stale-task recovery, desired-vs-actual status reporting.
- **Workers:** `automation/background_dev.py` — explicit lifecycle states, owner nonce + `/proc` start-time identity, CAS orphan recovery with exact task/job linkage, shutdown budgets and reaper-confirmed thread release.
- **Proposals:** generated code is written only under `automation/proposals/`, syntax-checked, approved explicitly, and applied with a timestamped `.bak` before atomic replace.
- **Interface:** `python ash.py ui` serves a local Liquid Glass **beta** PWA with state-driven assistant orb, voice input/output when browser APIs are available, saved multi-conversation history (open/new/rename/delete), markdown replies with code copy, regenerate/retry/stop, in-conversation search, bounded text-file attachments, memory controls/search, live agent/task/job views, a workforce roster, and proposal review. API data is never cached; the app shell is available offline. A native Android shell (`android/`) adds system speech recognition and text-to-speech.
- **Developer CLI:** `dev.py run|orchestrate|status|jobs|providers|state|apply|recover|payments|demo`.
- **Payments (optional):** `payments/` — hosted Stripe/Razorpay checkout (no card data ever touches ASH), HMAC-verified webhooks, idempotent privacy-minimal ledger, loopback-only receiver, test keys enforced until `ASH_PAYMENTS_LIVE=1`. See `docs/PAYMENTS.md`.
- **Orchestration:** `automation/orchestrator.py` plans a task, drafts steps in parallel (bounded workers), optionally reviews each proposal and queues everything for human approval.
- **MCP integrations:** `mcp_hub/` discovers Model Context Protocol servers over HTTP/SSE and stdio, routes natural-language requests to really discovered tools, plans dependency-aware workflows, gates writes/publishing/payments/deletion on explicit approval, screens untrusted output for prompt injection, and records verifiable results. Four studios (Development, Creative, Social, Automation) show the connected AntiGem plugins. See [`docs/MCP_INTEGRATION.md`](docs/MCP_INTEGRATION.md).
- **Tests:** `python -m pytest -q` — 748 passing, 3 skipped (mocked providers; no live provider calls unless ASH_LIVE_TESTS=1).

## Quick start

```sh
pip install -r requirements.txt
python ash.py help                # friendly command list
python ash.py chat                # chat with ASH
python ash.py demo                # offline scripted capability demo
python ash.py status              # provider and state summary
python ash.py ui                  # local Liquid Glass web interface
python -m mcp_hub.cli status       # MCP servers, studios and discovered tools
python dev.py state --json        # machine-readable ASH state
python -m pytest -q               # full test suite
```

The web interface is local-only and has no login boundary: any local application
on the device can reach loopback. Do not bind it to a LAN address. See
[`docs/API.md`](docs/API.md), [`docs/SECURITY.md`](docs/SECURITY.md), and
[`docs/RECOVERY.md`](docs/RECOVERY.md) before using automation or restoring state.

## Architecture overview

```
core/           assistant, context, conversation, conversation_store, memory, relevance, voice
providers/      llm routing, provider adapters, failure contracts
automation/     planner, task manager, worker lifecycle, approval, safety,
                proposal codegen, test engine, recovery
tests/          isolated unit and lifecycle tests
docs/           architecture, security, demo, saved project memory
dev.py          developer CLI
```

Details: `docs/ARCHITECTURE.md`.

## Safety and privacy

- No root requirement; no system-level device access.
- Memory is opt-in and user-controlled; secrets are never written to source or logs.
- Generated code is never executed directly; proposal application requires explicit approval and makes a backup.
- Orphan recovery proves ownership before mutating task state; live owners are never recovered.
- See `docs/SECURITY.md`.

## Roadmap

- **v0.4.0** — foundation and reliability ✅
- **v0.5.0** — intelligence and context (compaction, better retrieval) ✅
- **v0.6.0** — automation (orchestration, recovery receipts, observability) ✅
- **v0.7.0** — voice ✅ (Termux + native Android bridge)
- **v0.8.0–0.9.0** — Android integration and Liquid Glass UI ✅
- **v1.0.0** — stable integrated personal assistant (current release)

## Known limitations

- Offline LLM operation requires a local Ollama or llama.cpp server with a model already downloaded; no model is bundled and ASH never downloads one automatically. Without one, ASH reports an explicit offline error instead of a fake reply.
- CLI voice depends on Termux API commands; the Android shell uses system speech APIs.
- The Android shell is a WebView around the local web UI, not a fully native UI.
- Autonomous multi-agent loops beyond the bounded orchestrator are not implemented.
- Licensed under Apache-2.0 (see `LICENSE`).
