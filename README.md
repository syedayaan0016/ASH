# ASH — Autonomous Smart Helper

A privacy-conscious, Android-oriented personal AI assistant built in Python.
Current release: **v0.9.0 — Liquid Glass** — a local, zero-dependency web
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
- **Providers:** `providers/llm.py` — 8 adapters (OpenAI, Anthropic, Gemini, Perplexity, DeepSeek, Groq, OpenRouter, Ollama), priority routing, fallback, retry/backoff, cooldowns, typed failure classification and a forced-local mode.
- **Voice:** `core/voice.py` — Termux TTS/STT loop with markdown cleaning.
- **Tasks:** `automation/task_manager.py` — file-locked state, atomic claim, heartbeat, stale-task recovery, desired-vs-actual status reporting.
- **Workers:** `automation/background_dev.py` — explicit lifecycle states, owner nonce + `/proc` start-time identity, CAS orphan recovery with exact task/job linkage, shutdown budgets and reaper-confirmed thread release.
- **Proposals:** generated code is written only under `automation/proposals/`, syntax-checked, approved explicitly, and applied with a timestamped `.bak` before atomic replace.
- **Interface:** `python ash.py ui` serves a local Liquid Glass **beta** PWA with Thought Trace, Memory Garden and Provider Pulse; install it via Add to Home Screen (loopback only, no external assets).
- **Developer CLI:** `dev.py run|status|jobs|providers|state|apply|recover|demo`.
- **Tests:** `python -m pytest -q` — 215 passing, 1 known warning.

## Quick start

```sh
pip install -r requirements.txt
python ash.py help                # friendly command list
python ash.py chat                # chat with ASH
python ash.py demo                # offline scripted capability demo
python ash.py status              # provider and state summary
python ash.py ui                  # local Liquid Glass web interface
python dev.py state --json        # machine-readable ASH state
python -m pytest -q               # full test suite
```

## Architecture overview

```
core/           assistant, context, conversation, memory, relevance, voice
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

- **v0.4.0** — foundation and reliability (current)
- **v0.5.0** — intelligence and context (compaction, better retrieval)
- **v0.6.0** — automation (orchestration, recovery receipts, observability)
- **v0.7.0** — voice
- **v0.8.0–0.9.0** — Android integration and Liquid Glass UI
- **v1.0.0** — integrated personal assistant

## Known limitations

- Offline LLM operation requires a local Ollama-compatible server; no model is bundled.
- Voice depends on Termux API commands, not native Android speech APIs.
- No native Android UI yet.
- Structured context compaction and full multi-agent orchestration are not implemented.
- This repository has no license file; treat it as personal/private until one is added.
