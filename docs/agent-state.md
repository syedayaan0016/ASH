# ASH — Agent State (TITAN token & context optimization)
Source of truth for resumable development sessions. Update at meaningful milestones.
Do NOT rescan the whole repo; read only files relevant to the current task.

## Current project status
Branch: `milestone/0.3.4-security-reliability`.
Tree: clean. CI green on `f6fe667` (run 50295046665: tests 3.10/3.12/3.14, launch gate, docker, Android APK).
Recent: `4649e10` + `f6fe667` fixed the remaining CI failures (portable backup shebang/self-call, token-aware UI smoke, guarded TMPDIR, py3.10 tomli, setup-android v4, android-37.0 platform, release gate frontend path and tag ancestry).
Independent production-readiness audit (`SAGE_035_AUDIT`) verdict: local-first release APPROVE WITH CONDITIONS; hosted/public deployment REJECT until hosted mode + operator identity are owner-decided.
ASH is a local-first, loopback-only Python PWA. Runtime deps: `requests` + `python-dotenv` only.
No commits/pushes/deploys without explicit approval.

## Active task
None. Token & Context Optimization is implemented (context caching, compacted prompts, state file, measurement baseline).

## Completed work
- Unified Liquid Glass UI redesign + live voice session + Owner Portal P0 (commit `ac45fd9`).
- Zero-paid survival engine + local-AI fallback + `/api/infra/status` + backup_restore.sh + Dockerfile/docs (commit `7c363ed`).
- Token-efficiency caching + compacted context prompts (commit `0eb07d6`).
- Hermetic tests, CI repair (Android SDK, pip-audit, Docker build), opt-in live provider tests (commit `cf82bf2`).

## Remaining work
- Optional later: Android instrumentation tests, live-session runtime test, hosted-mode design (owner-gated).
- Owner gates: hosted mode + operator identity, legal review of privacy/terms, SAGE final review.

## Important file paths
Runtime:
- ash.py — CLI entry (chat/demo/status/ui/memory)
- core/assistant.py — chat flow, LAST_CONTEXT diagnostics
- core/{memory,context,conversation,relevance,compaction,personality,content_policy,security_audit,voice}.py
- providers/{llm,quota,registry,capabilities,images,image_history}.py — provider router + quota + image adapters
- ash_ui/server.py — loopback HTTP UI server, token-gated /api/* routes
- ash_ui/daemon.py — server lifecycle/control
- dev.py — state/progress reports used by server
- automation/{llm_providers,task_manager,orchestrator,background_dev,approval,safety,code_generator}.py
- owner_portal/server.py — separate read-only owner portal (P0)
- frontend/{index.html,js/app.js,js/api.js,js/chat.js,css/theme.css,css/glass.css,css/responsive.css,css/components.css,manifest.json,sw.js}
Tests: tests/*.py (45 files)
Docs: docs/ (ARCHITECTURE.md, DESIGN.md, HYBRID_AI_PLAN.md, HOSTING.md, SECURITY.md, DEPLOYMENT.md, OWNER_PORTAL.md, OPERATOR_SETUP.md, BASELINE_SECURITY_COMPLIANCE_READINESS.md, ui-architecture.md)
Config: pyproject.toml, requirements.txt, requirements-dev.txt, .env.example

## Known blockers
None for this task. (External gates that exist but are not blocking here: architecture/state-contract change, legal/operator identity, SAGE review, commit/push approval.)

## Last verified test results
Full suite `python -m pytest -q`: **609 passed, 3 skipped** (opt-in live tests) after commit `cf82bf2`; verified again from a clean HEAD export without `.env` or runtime state.
Targeted runs green: test_quota, test_hybrid_router, test_local_resources, test_backup_restore, test_ash_ui, test_ash_0_2_1, test_assistant_cli.
Baseline before this task: 571 passed.

## Token-efficiency practices (active)
- Read only task-relevant files; never rescan whole repo.
- Batch independent reads/checks in parallel.
- Run targeted tests during dev; full suite at milestones only.
- Smaller/faster models for summaries/classification; stronger model for architecture/security/critical decisions.
- Maintain docs/agent-state.md; resume from it instead of repeating discovery.
