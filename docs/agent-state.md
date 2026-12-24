# ASH — Agent State (TITAN token & context optimization)
Source of truth for resumable development sessions. Update at meaningful milestones.
Do NOT rescan the whole repo; read only files relevant to the current task.

## Current project status
Branch: `milestone/0.3.4-security-reliability`.
Tree: uncommitted launch-hardening changes from 2026-12-18 (chat intelligence layer, agents roster, security fixes, docs). Nothing was committed this session (owner approval required). Last CI-green commit: `d8c6f14`.
Recent: `4649e10` + `f6fe667` fixed the remaining CI failures (portable backup shebang/self-call, token-aware UI smoke, guarded TMPDIR, py3.10 tomli, setup-android v4, android-37.0 platform, release gate frontend path and tag ancestry).
Independent production-readiness audit (`SAGE_035_AUDIT`) verdict: local-first release APPROVE WITH CONDITIONS; hosted/public deployment REJECT until hosted mode + operator identity are owner-decided.
ASH is a local-first, loopback-only Python PWA. Runtime deps: `requests` + `python-dotenv` only.
No commits/pushes/deploys without explicit approval.

## Active task
2026-12-22 design-intelligence session: reviewed Taste Skill, Hallmark, Impeccable,
Unslop and Superdesign; added `core/design_intel/` (offline HTML/CSS design lint,
17 attributed rules, scored report + CLI, bounded adversarial-input scanning) with
35 tests, five load-on-demand design skills in `shared/skills/skills_index.json`,
and `docs/DESIGN_INTELLIGENCE.md`. Hardened per SAGE conditional findings (final
verdict APPROVE, hashes recorded in `shared/policies/sage-review-status.md`).
Then added model-free skill discovery (`shared.skills.match_skills` + CLI) with
9 skills tests, and fixed a pre-existing approvals race in `tests/test_mcp_ui.py`.
Master-mission pass: fixed a P0 startup crash when the UI port is busy (ash.py now
exits 2 with a clear message; daemon bind errors become DaemonError), replaced a
wall-clock parallelism assertion with server-side concurrency counting, and added
Markdown tables/blockquotes to the safe chat renderer. `scripts/launch_check.sh`
PASS and `scripts/release_check.sh` PASS on the result.
Nothing committed (owner approval required). Earlier this day: live MCP verification
(20/22 servers, 582 tools, one real tool call), stdio stderr diagnostics and env
credential reporting in the MCP hub, provider streaming-capability truth, docs refreshed.
SAGE review status: APPROVE for the design-intelligence snapshot (final delta re-verified
2026-12-22 after the keyframe-budget fix); no commit or push is authorized.

## Hybrid-AI ecosystem audit (2026-12-22, read-only)- `docs/AI_INFRASTRUCTURE_AUDIT.md`: baseline, existing architecture, provider capability
  matrix (11 providers), component matrix, ranked gaps, routing/fallback/agent designs,
  local-intelligence limits on 6 GB, privacy/security assessment.
- `docs/FREE_AI_ECOSYSTEM.md`: 14-category candidate inventory with licenses, A-F
  classification and verification levels, ASH/Android compatibility, duplication report,
  ranked shortlist, cost estimate, integration architecture, SAGE package.
- No code changed and nothing installed. Highest-value next implementation: a pure
  task-aware `RouteDecision` scorer (no I/O) with tests, then SAGE review.

## Completed work
- Unified Liquid Glass UI redesign + live voice session + Owner Portal P0 (commit `ac45fd9`).
- Zero-paid survival engine + local-AI fallback + `/api/infra/status` + backup_restore.sh + Dockerfile/docs (commit `7c363ed`).
- Token-efficiency caching + compacted context prompts (commit `0eb07d6`).
- Hermetic tests, CI repair (Android SDK, pip-audit, Docker build), opt-in live provider tests (commit `cf82bf2`).
- 2026-12-19 (uncommitted): multi-conversation history (owner-approved, SAGE final verdict APPROVE after three review rounds). Working context stays 30 messages; the archive keeps up to 2000.
- 2026-12-18 (uncommitted): chat intelligence layer (safe markdown, code copy, per-message actions, regenerate/retry, stop, search, text attachments), infrastructure dashboard in Settings, agents roster via `/api/agents`, UI audit fixes, 10 security hardening findings resolved or partially resolved, 5 new docs.

## Remaining work
- Streaming replies (provider adapters are non-streaming), image attachments in chat, agent permissions/progress depth.
- Multi-conversation history is implemented (owner-approved 2026-12-19) in `core/conversation_store.py` + `/api/conversations*` + the History panel.
- Optional later: Android instrumentation tests, live-session runtime test, hosted-mode design (owner-gated).
- Owner gates: hosted mode + operator identity, legal review of privacy/terms, SAGE final sign-off, commit/push approval.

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
Full suite `python -m pytest -q`: **895 passed, 3 skipped** (opt-in live tests) on the 2026-12-22 working tree; includes 15 concurrent routing tests from another actor (880 without them).
`bash scripts/launch_check.sh`: PASS (compile, tests, ruff, packaging/import, loopback UI smoke).
Release-closure SAGE verdict: **APPROVE WITH CONDITIONS** (non-blocking). Conditions 2-4 fixed; real-device WebView validation remains blocked on browser authentication.
Targeted runs green: test_chat_ux, test_owner_portal, test_razorpay, test_payments, test_payment_ui, test_ash_ui, test_quota, test_hybrid_router, test_local_resources, test_backup_restore.
Baseline before this session: 609 passed, 3 skipped.

## Token-efficiency practices (active)
- Read only task-relevant files; never rescan whole repo.
- Batch independent reads/checks in parallel.
- Run targeted tests during dev; full suite at milestones only.
- Smaller/faster models for summaries/classification; stronger model for architecture/security/critical decisions.
- Maintain docs/agent-state.md; resume from it instead of repeating discovery.
