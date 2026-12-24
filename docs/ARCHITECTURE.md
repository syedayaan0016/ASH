# ASH architecture

ASH is a modular Python system layered by responsibility. The boundaries are
logical; there is no microservices deployment.

## Layers

| Layer | Modules | Responsibility |
|---|---|---|
| Interface | `core/assistant.py`, `core/voice.py`, `ash.py`, `ash_ui/`, `dev.py` | CLI chat, Termux voice, local Liquid Glass web UI, developer commands |
| Core intelligence | `core/context.py`, `core/conversation.py`, `core/relevance.py`, `core/compaction.py` | Dynamic context, follow-up detection, history ranking, token-budget compaction |
| Memory | `core/memory.py` | Opt-in profile, admission policy, provenance, promotion |
| Providers | `providers/llm.py`, `providers/registry.py`, `providers/quota.py`, `automation/llm_providers.py` | 11 adapters, metadata registry, capability/quota-aware routing, local fallback, cooldowns, quota accounting, typed failures |
| Planning | `automation/ai_planner.py`, `automation/agents.py`, `automation/orchestrator.py` | Structured plans, agent roles, bounded parallel drafting and review |
| Execution | `automation/task_manager.py`, `automation/background_dev.py` | Task state, worker lifecycle, recovery, shutdown |
| Safety | `automation/safety.py`, `automation/approval.py`, `automation/code_generator.py` | Path checks, approval state, proposal sandbox and apply |
| Observability | `dev.py state`, `automation/progress.py` | Machine-readable state and progress reports |

## Key design decisions

- **No heavy framework.** Only `requests` and `python-dotenv` at runtime.
- **File-backed state with locks.** Task/job files use `fcntl.flock` and atomic temp-file replacement.
- **Explicit worker identity.** A job carries `owner = {pid, proc_start, nonce}`. A stale PID alone is never treated as proof of death, and a reused PID is detected via `/proc/<pid>/stat` start time.
- **CAS orphan recovery.** `recover_orphaned_job()` writes a durable intent, reconciles the linked task only with exact `active_job_id`/`active_owner_nonce` linkage, then finalizes with a compare-and-swap on the recovery id.
- **Lifecycle truth.** A completion Event is not proof a thread exited; the reaper releases the thread reference only after a join confirms termination.
- **Fail-closed memory injection.** Internal evidence is stored but not placed in prompts until `promote_memory()` is called.
- **Desired vs actual.** Tasks and jobs carry `desired_status`; divergence reports are read-only and never auto-reconcile.

## State files

- `automation/state/tasks.json` — task records
- `automation/state/dev_jobs.json` — development jobs
- `automation/state/approvals.json` — proposal decisions
- `automation/state/llm_cooldowns.json` — provider cooldown expiry
- `automation/state/provider_quota.json` — per-provider usage and quota (override with `ASH_QUOTA_FILE`)
- `memory/profile.json` — user-controlled memory (gitignored)
- `memory/chat.json` — active conversation context used by the assistant (gitignored)
- `memory/conversations/<id>.json` — saved conversations; `active.json` points at the active one (gitignored, 0600 files in a 0700 directory)

All runtime state is gitignored. Tests isolate these paths per test and never
mutate the real files.

Conversation locking: the UI server, the assistant memory functions and
`core/conversation_store.py` share one in-process lock
(`core/state_lock.py`) around a chat turn and any conversation switch. This is
a thread lock, not a cross-process file lock: a CLI or voice session in another
process can still interleave with a UI turn (a known limitation; the archive
merge is designed to be non-destructive in that case). Two browser tabs share
the server's single active conversation, so the last action wins; the History
panel re-reads the server state.

## Extension points

- Add a provider in `providers/llm.py` by implementing `is_available()` and `chat()`, then add its metadata to `providers/registry.py` and its adapter to `_default_providers()`.
- Add a display/CLI command in `dev.py` with a subparser and a small handler.
- Add recovery rules in `automation/background_dev.py` only with ownership proof.
- Add memory policy gates in `core/memory.py`; keep injection fail-closed.
