# Defects / Incomplete Functionality (evidence-based)

## A. AI Collaboration Bridge — missing implementation (blocking)

1. **No collaboration package/modules.** Expected by architecture: `collaboration/{protocol,store,registry,providers,gateway,sage,engine,api}.py`. Actual: no `collaboration/` directory.
2. **No collaboration persistence.** `memory/collaboration.db` absent; no collaboration schema/migrations/state machine storage.
3. **No collaboration API/UI.** No `/api/collaboration/*` routes in `ash_ui/server.py` or frontend; no collaboration panel/timeline.
4. **No agent-to-agent bridge execution path.** No task assignment/report/verdict exchange implementation; no local execution gateway for cloud-originated messages.
5. **No SAGE verification gateway code.** SAGE exists as policy/registry role only (`shared/agents/sage.json`, `shared/policies/sage-gate.md`); no automated independent verdict engine.
6. **No bridge tests.** No `tests/test_collaboration*.py` or equivalent; architecture acceptance criteria are untested.

**Impact:** The bridge cannot be inspected as an implementation because it is not implemented. Status is UNVERIFIED/FAILED for implementation claims.

## B. Dirty worktree / audit-scope risks (non-bridge but real)

7. **Large unrelated dirty tree** (104 changed/untracked entries at freeze) mixes milestone workstreams; not a clean reviewable bridge slice.
8. **SAGE boundary-audit verdict (separate milestone): PARTIALLY VERIFIED** with blocking findings to fix before calling hardening "resolved":
   - `core/repo_intel/repo_manager.py` accepts/strips trailing whitespace/control repo names but persists original lowercased key (`owner/repo\n` case), causing lookup/cleanup divergence.
   - `mcp_hub/registry.py` server-name regex uses `re.match` + `$` (accepts trailing newline/control in probed case); should use `fullmatch` or stricter check.
   - `mcp_hub/registry.py` header/env validation weaker than stated (header names allow spaces; header/env values allow some control chars except CR/LF/NUL subset as coded).
9. **Ruff baseline failing:** `ruff check .` reports 759 errors (report-only CI decision recorded; no mass fix applied).
10. **Untracked operational files:** `scripts/regression_check.sh` and many docs/workstream files are untracked/unowned by a commit plan decision.

## C. Verification limits

11. **Live provider integration not executed.** `tests/test_live_provider_contract.py` is opt-in (`ASH_LIVE_TESTS=1`) and was skipped by default (no credentials used).
12. **No runtime bridge demo possible** because bridge code/routes/DB do not exist.

## D. Safety notes

- No credentials exposed by this package. `.env` and token files were excluded from the hash manifest.
- No authentication weakened. No destructive cleanup performed.
