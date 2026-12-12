# ASH 0.3 — Development Roadmap

**Status:** Draft for Sage review (read-only audit; no source modified)
**Branch:** milestone/0.2.1-unified-ai (HEAD efa6509)
**Created by:** Titan (repository developer)

---

## 1. Current Architecture Snapshot

```
core/          assistant.py, context.py, conversation.py, memory.py,
               relevance.py, voice.py  (no __init__.py)
automation/    ai_planner.py, approval.py, autopilot.py, background_dev.py,
               code_generator.py, coordinator.py, llm_providers.py, progress.py,
               safety.py, task_manager.py, test_engine.py  (no __init__.py)
docs/          IMPORT_NOTES.md, PROJECT_ASH_MEMORY.md
tests/         test_ash_0_2_1.py (33 mocked tests)
```

- Assistant: Groq-direct → (0.2.1) unified onto `automation.llm_providers` router.
- Memory: `memory/profile.json` (user-controlled, categories, validation).
- History: relevance-scored selection + follow-up detection.
- Voice: termux TTS/STT loop.
- Automation: task → plan → codegen → proposal → syntax test → approval.
- Providers: 8 adapters, priority/fallback/cooldown, persisted cooldowns.

---

## 2. Audit Findings

### 2.1 Bugs
- **B1. CWD-dependent paths** in `core/` (`MEMORY`, `IDENTITY_FILE`, `PROFILE_FILE`, `os.makedirs("memory")`). Running from any directory other than project root breaks I/O.
- **B2. No `__init__.py`** in `core/` / `automation/` → implicit namespace packages; fragile packaging/tooling.
- **B3. `core.assistant` layering inversion:** imports `automation.llm_providers` (dev layer depends on... reversed). Transitional.
- **B4. `ai_planner.ask_groq` forced Groq** (fixed in 0.2.1 via `ask_llm` + alias).
- **B5. Autopilot `run_cycle` uses `draft_code` (Groq-only historically) and broad `except Exception`** that blocks tasks silently.
- **B6. `normalize_code` escaping logic** (`"\\n" in content`) is convoluted and may mishandle already-correct output.
- **B7. `automation/state` JSON concurrency:** `task_manager` load/save has no locking (unlike jobs).
- **B8. `GeminiProvider` URL** interpolates model name into path without encoding.

### 2.2 Reliability Weaknesses
- **R1. No retry/backoff distinction** beyond HTTP 429/5xx; connection errors sleep but router-level fallback handles.
- **R2. `OllamaProvider.is_available()`** makes a blocking 3s HTTP call on every availability check.
- **R3. Cooldown persistence** uses a global file; tests polluted it (fixed by isolation in 0.2.1).
- **R4. No timeout on `load_memory`/`save_memory`** file I/O (minor).
- **R5. `core.assistant` constants `API_KEY/MODEL/URL`** captured at import; stale if `.env` changes.
- **R6. No graceful degradation** when `.env` missing (assistant returns "API key isn't configured").

### 2.3 Duplicated Logic
- **D1. Two LLM paths:** `core.assistant` (legacy requests) vs `automation.llm_providers` (router). Unified in 0.2.1 for assistant, but `core.assistant` still imports `requests` (unused).
- **D2. Sanitization logic** duplicated between `core.assistant._sanitize` and `automation.llm_providers.sanitize_error` (0.2.1 aliased them).
- **D3. Backup files** (`core/*.backup`, `*.save`, `automation/*.bak`, `backups/`) duplicate source.
- **D4. `voice.py.backup`, `backup2`** duplicate voice module.

### 2.4 Missing Tests
- **T1. No tests for `core.memory`** (validation, CRUD, profile corruption).
- **T2. No tests for `core.relevance`** (scoring, follow-up detection).
- **T3. No tests for `core.conversation`**.
- **T4. No tests for `automation.safety` / `approval`** (traversal, symlinks, extensions).
- **T5. No tests for `automation.task_manager`** (status transitions, not-found).
- **T6. No tests for `automation.code_generator`** (overwrite, escape).
- **T7. No tests for `automation.llm_providers`** routing beyond new mocked ones.
- **T8. No integration/E2E tests** for background_dev/autopilot.
- **T9. No voice tests** (platform-dependent).
- **T10. No CI** (no GitHub Actions, no test runner config).

### 2.5 Contextual Understanding vs. Product Vision
- **C1. Context is prompt-injected, not structured:** `conversation_context_instruction()` is a static string; no dynamic topic tracking or decision memory.
- **C2. `is_likely_follow_up`** uses regex reference patterns; misses semantic follow-ups ("tell me more about that" without pronouns).
- **C3. Relevance scoring** is keyword-overlap based; no semantic/embedding similarity.
- **C4. No "already implemented" awareness:** system prompt says "never recommend implementing something that already exists" but assistant has no registry of implemented features.
- **C5. Memory is flat:** items have category/content only; no tags, no expiry, no confidence.

### 2.6 Memory Behaviour vs. Product Vision
- **M1. Personal memory off by default** (`enabled=False`) — good for privacy.
- **M2. No memory update command** exposed in `handle_memory_command` (update_memory exists but unused).
- **M3. No memory export/import** for portability.
- **M4. No per-item provenance** (when/why saved).
- **M5. Memory injected as text** into system prompt → prompt-injection risk (mitigated by instruction but not structurally).

---

## 3. Top 10 Improvements (Prioritized)

| # | Improvement | Impact | Effort |
|---|---|---|---|
| 1 | Anchor all `core/` paths to `PROJECT_ROOT` (fix B1) | High (reliability) | Low |
| 2 | Add `__init__.py` + `pyproject.toml` (fix B2) | Medium (packaging) | Low |
| 3 | Extract shared `providers/` package (fix B3, D1) | High (architecture) | Medium |
| 4 | Structured topic/decision tracking in context (C1, C4) | High (vision) | Medium |
| 5 | Expose `update_memory` + memory export (M2, M3) | Medium (UX) | Low |
| 6 | Add unit tests for core.memory, safety, approval, task_manager (T1, T4, T5) | High (quality) | Medium |
| 7 | File locking for task state (B7) | Medium (reliability) | Low |
| 8 | Semantic follow-up detection (C2) — heuristic upgrade | Medium (vision) | Medium |
| 9 | Remove clutter (backups, .bak, junk files) (D3, D4) | Low (hygiene) | Low |
| 10 | CI pipeline (GitHub Actions: pytest + compile) (T10) | Medium (quality) | Low |

---

## 4. Milestones

### Milestone 0.3.1 — Path Anchoring & Packaging (small)
- **Files:** `core/assistant.py`, `core/memory.py`, `core/voice.py`, new `core/__init__.py`, `automation/__init__.py`, new `pyproject.toml`.
- **Purpose:** Make all modules runnable from any CWD; proper package.
- **Risks:** Import path changes could break existing scripts; mitigated by keeping sys.path bootstrap.
- **Tests:** import-from-other-cwd tests for every module; `python -m core.assistant` from `/tmp`.

### Milestone 0.3.2 — Shared Provider Layer (medium)
- **Files:** move `automation/llm_providers.py` → `providers/llm.py` (or `core/llm.py`); update imports in `core/assistant.py`, `automation/ai_planner.py`, `automation/background_dev.py`, `dev.py`.
- **Purpose:** Eliminate layering inversion.
- **Risks:** Import churn; mitigated by re-export shim in old location.
- **Tests:** all existing tests still pass; no circular imports.

### Milestone 0.3.3 — Contextual Intelligence Upgrade (medium)
- **Files:** `core/context.py`, `core/conversation.py`, `core/relevance.py`, `core/assistant.py`.
- **Purpose:** Dynamic topic tracking, decision memory, semantic follow-up detection.
- **Risks:** Prompt bloat; memory injection growth. Mitigate with token budget.
- **Tests:** follow-up detection cases; relevance ranking; "already implemented" guard.

### Milestone 0.3.4 — Memory Enhancements (small)
- **Files:** `core/memory.py`, `core/assistant.py` (`handle_memory_command`).
- **Purpose:** Expose `update_memory`, add export/import, per-item provenance, tags.
- **Risks:** Profile schema change (version bump + migration).
- **Tests:** update/export/import round-trips; validation.

### Milestone 0.3.5 — Reliability & Concurrency (small)
- **Files:** `automation/task_manager.py`, `automation/llm_providers.py` (Ollama availability caching).
- **Purpose:** File locking; cached availability checks.
- **Risks:** Lock contention on Windows (N/A on Termux).
- **Tests:** concurrent task updates; availability cache expiry.

### Milestone 0.3.6 — Test Foundation (medium)
- **Files:** new `tests/test_memory.py`, `tests/test_safety.py`, `tests/test_approval.py`, `tests/test_task_manager.py`, `tests/test_relevance.py`, `tests/test_context.py`, `tests/conftest.py`.
- **Purpose:** Cover currently untested core/automation.
- **Risks:** None (additive).
- **Tests:** as listed.

### Milestone 0.3.7 — Hygiene & CI (small)
- **Files:** remove `*.bak`, `*.backup`, `*.save`, `-not`, `tatus --short --branch`, `backups/` (archive first); add `.github/workflows/test.yml`.
- **Purpose:** Clean repository; automated testing.
- **Risks:** Data loss if not archived. Mitigation: create `archive/` tarball before deletion (user approval required — destructive).
- **Tests:** CI runs `pytest` + `compileall`.

---

## 5. What Should NOT Be Changed Yet

- **Protected core modules' public contracts** (`chat`, `load_memory`, `save_memory`, etc.) — preserve signatures.
- **Personal memory schema** without a version bump + migration.
- **Provider priority order** (user-configurable via env).
- **Proposal safety rules** (no direct core modification; traversal checks).
- **Existing user data** (`memory/`, `config/identity.json`, `.env`).
- **Git history** (no rebase/squash of published commits).
- **Android/Kotlin interface** (exploratory; not verified).
- **ASH Pro features** (roadmap only).
- **Destructive cleanup** (backups/junk) until archived and user-approved.
- **Dependency changes** without approval.

---

## 6. Open Questions for Sage

1. Should the shared provider layer be `providers/` (top-level) or `core/llm.py`?
2. Is semantic (embedding-based) follow-up detection in scope for 0.3, or deferred to 0.4?
3. Should memory gain a version bump for provenance/tags, or keep schema stable?
4. Is CI (GitHub Actions) desired given the repo has no remote yet?
5. Should clutter cleanup happen in 0.3 or deferred to a dedicated hygiene milestone?

---

*End of ASH_0.3_ROADMAP.md — awaiting Sage review.*