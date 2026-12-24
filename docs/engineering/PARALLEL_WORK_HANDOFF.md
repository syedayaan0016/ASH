# PARALLEL WORK HANDOFF — Grok Build alongside TITAN (ASH)

Date: 2026-12-22
Branch: `milestone/0.3.4-security-reliability`
Owner: TITAN (primary ASH implementation engineer). Grok Build is an
independent engineering worker; this handoff defines the boundaries.

## 1. Current baseline

- ASH version: `1.0.1` (`pyproject.toml`, `[project] version`).
- Commit SHA: `d8c6f143899e8c86a5925fcef8296d688b8fa6ee`.
- Branch: `milestone/0.3.4-security-reliability`.
- Git state: dirty — 38 modified tracked files + 53 untracked paths,
  0 staged, nothing committed.
  Untracked (pre-existing, 50): design/audit docs under `docs/`,
  new capability modules (`core/context_engine/`, `core/design_intel/`,
  `core/repo_intel/`, `core/token_optimizer/`, `core/state_lock.py`,
  `core/conversation_store.py`, `adapters/`, `config/`, `mcp_hub/`,
  `shared/`, `tests/` additions, etc.
  Untracked (this mission, 3): `providers/routing.py`,
  `tests/test_route_decision.py`,
  `docs/engineering/PARALLEL_WORK_HANDOFF.md`.
- Remotes: `origin` (`syedayaan0016/ASH`),
  `github-canonical` (`TheBatman16/Project-ash`).
- Environment: Linux (aarch64 Android kernel), bash 5.3, Proot 5.1.107 /
  proot-distro 5.10.3, Python 3.14.10, git 2.56.1, Node v26.13.1,
  no adb device attached.

## 2. Active implementation tasks (TITAN = primary)

1. **RouteDecision routing scorer** — implemented in
   `providers/routing.py` (pure, I/O-free) with unit tests in
   `tests/test_route_decision.py` (15 tests). Status: implemented,
   untracked; SAGE submission required before any wiring.
2. **Wire the scorer into `LLMRouter`** — blocked on SAGE (audit
   `docs/AI_INFRASTRUCTURE_AUDIT.md` §14: submit the scorer to SAGE
   before wiring it into `LLMRouter`).
3. **Circuit breaker + fallback metrics** — design only (audit §7),
   SAGE-gated.
4. **Per-run agent budgets** — design only (audit §8), SAGE-gated.
5. **Owner-gated, no action without owner decisions**: hosted mode +
   operator identity; provider API keys (Gemini, Groq,
   Cloudflare Workers AI, OpenRouter, SambaNova); sherpa-onnx offline
   STT/TTS; small Qwen2.5-Coder 1.5B GGUF weights; Razorpay full card
   payment (needs a user browser tap).

## 3. Files reserved for TITAN

- `providers/routing.py` (new)
- `tests/test_route_decision.py` (new)
- `docs/engineering/PARALLEL_WORK_HANDOFF.md` (this file)

## 4. Files/modules Grok must NOT modify

All pre-existing tracked files:

- Source: `providers/` (except `providers/routing.py`, which is TITAN's),
  `core/`, `ash_ui/`, `automation/`, `payments/`, `owner_portal/`,
  `mcp_hub/`, `shared/`, `adapters/`, `config/`, `voice/`, etc.
- Tests: existing `tests/test_*.py` files.
- Tooling/config: `pyproject.toml`, `requirements*.txt`, `scripts/*`,
  `.github/workflows/*`, `Dockerfile`, `android/` build files.

Grok may only create new standalone doc files (e.g. a verification
log); it must not edit existing files.

## 5. Independent workstreams Grok can safely own

(a) **Verification log**: run `bash scripts/launch_check.sh` and
   `bash scripts/release_check.sh`; record outputs in a new doc
   (e.g. `docs/ENGINEERING_VERIFICATION_LOG.md`). Read-mostly with
   respect to the repo; no source changes.
(b) **Read-only free-tier quota research** (network only, no repo
   changes).
(c) Phone compatibility matrix — blocked (no adb device attached).

Recommended workstream (PHASE 3): **(a) verification log**.

## 6. Dependencies and interfaces

- TITAN scorer: Python stdlib only (`dataclasses`,
  `collections.abc`); pytest for tests; no third-party dependencies
  (by design).
- Scorer interface: `route(task, candidates, facts)` where
  - `task` is a mapping, e.g. `{"category": "conversation"}`;
    `task_requirements(task)` derives required capabilities
    (explicit `required_capabilities` overrides);
  - `candidates` is an iterable of provider ids (already eligible);
  - `facts` maps provider id -> `ProviderFact` with fields
    `capabilities`, `free_tier`, `health`, `latency_seconds`,
    `quota_headroom`.
- Grok workstream (a): `bash`, `python3`, `pytest` (via
  `tests/conftest.py`), `node` (some tests skip when absent).

## 7. Required tests and acceptance criteria

- Scorer: `python3 -m pytest tests/test_route_decision.py` → 15
  passed; full suite → 894 passed, 3 skipped; `ruff check` clean on
  the new files.
- Grok workstream (a): `bash scripts/launch_check.sh` → PASS;
  `bash scripts/release_check.sh` → PASS (version 1.0.1).

## 8. Known blockers

- No adb device attached (Phase B phone compatibility matrix blocked).
- SAGE approval pending for: the RouteDecision scorer submission/wiring
  (audit §14), circuit breaker design (§7), per-run agent budgets
  (§8), any new model provider, any native voice module, any
  dependency addition.
- Owner decisions pending: hosted mode + operator identity; provider
  API keys; sherpa-onnx offline STT/TTS; Qwen 1.5B GGUF weights;
  Razorpay full card payment (needs a user browser tap).
- Build video text is untranscribed (only relevant if a build is
  requested).

## 9. SAGE approval requirements

- Submit `providers/routing.py` + `tests/test_route_decision.py` to
  SAGE before wiring into `LLMRouter` (audit §14).
- SAGE review package also covers: circuit breaker design (audit §7),
  per-run agent budgets (audit §8), any new model provider, any
  native voice module, any dependency addition.
- Privacy check for any candidate that would receive source code,
  prompts or memory.
