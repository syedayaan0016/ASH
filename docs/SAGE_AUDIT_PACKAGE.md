# SAGE Audit Package — ASH Shared Ecosystem Expansion

Prepared: 2026-12-21
Branch: `milestone/0.3.4-security-reliability` (HEAD: `d8c6f14`)
Status: **SAGE approval PENDING**. This package is evidence for an independent
reviewer; TITAN does not assign SAGE verdicts. Nothing is committed or pushed.

## 1. Executive summary

ASH's shared multi-agent ecosystem was expanded without modifying any tracked
file, without installing external repositories, without credentials, and without
paid services. The work is entirely additive, read-only, and test-covered:

- 20 specialists unified in one canonical registry (13 existing workforce +
  7 new shared: TITAN, SAGE, DATABASE, DEVOPS, RESEARCHER, OPTIMIZER, AUTOMATION).
- TITAN and SAGE are gate roles: read-only, never implement, SAGE un-bypassable.
- 4 client adapters (OpenCode, Codex, Claude Code, ASH) render from one source
  of truth; none write platform config.
- 7 reusable, load-on-demand skills.
- GitHub MCP server entry added to `config/mcp_servers.json`, **disabled by
  default**, auth exclusively via `GITHUB_PERSONAL_ACCESS_TOKEN` env var,
  read-only default. Not activated (no credential configured).
- context7 adopted as a read-only docs MCP server; connectivity + docs fetch
  verified end-to-end (no key).
- Serena evaluated and deferred (do-not-adopt): GPL-3.0-or-later, heavy,
  redundant with `core/repo_intel`, not verified on ARM64/Termux.
- Playwright-mcp and opencode-prerequisites/awesome-opencode: not adopted
  (redundant / patterns only).
- Full regression: **830 passed, 3 skipped** (skips need live provider keys; see the 2026-12-22 addendum).
- Ruff: clean on all new/changed Python files.
- Token benchmark: 76 requests, 7,031 tokens, 0 errors, $0.00; focused-prompt
  optimization measured at 41.18% saving (85→50 tokens).

**Independent SAGE review remains outstanding.** No SAGE verdict has been
assigned or simulated.

## 2. Repository baseline

- Tracked files: 171 (`git ls-files`)
- Tracked modifications (pre-existing, not from this session): 34 files
- Untracked new deliverables from this session: `adapters/`, `shared/`,
  `docs/EXTERNAL_MCP_RESEARCH.md`, `docs/TOKEN_EFFICIENCY_REPORT.md`,
  `tests/agent_compatibility/`, `tests/test_ash_adapter.py`,
  `tests/test_github_mcp_config.py`, `tests/test_mcp_catalog.py`
- Pre-existing untracked ASH modules/tests/docs: `config/`, `mcp_hub/`,
  `core/context_engine/`, `core/repo_intel/`, `core/token_optimizer/`, etc.
  (see `docs/SAGE_RELEASE_INVENTORY.md`)
- No commits, pushes, tags, or releases.

## 3. Release inclusion inventory reference

See `docs/SAGE_RELEASE_INVENTORY.md` for the per-file INCLUDE / EXCLUDE /
REVIEW recommendations. Summary:

| Category | Recommendation |
|----------|----------------|
| New deliverables (adapters, shared, new docs/tests) | INCLUDE |
| Pre-existing untracked ASH modules/tests/docs | INCLUDE / REVIEW |
| Generated/temporary (gitignored: `__pycache__`, `automation/state/`, `memory/`) | EXCLUDE |
| Tracked modifications (pre-existing, historical) | REVIEW |

No credentials or user data in new deliverables.

## 4. Architecture overview

```
shared/agents/specialist_registry.json   <- canonical roster (20 specialists)
shared/agents/<id>.json                  <- per-specialist definition
automation/workforce/definitions.json    <- canonical source for 13 workforce roles
shared/agents/__init__.py                <- SharedRegistry (unifies both, no drift)
adapters/{opencode,codex,claude,ash}/    <- client renderers (read-only)
shared/skills/skills_index.json          <- load-on-demand skill library
shared/policies/{permissions,sage-gate}.md <- least-privilege + approval gate
mcp_hub/                                 <- existing MCP hub (registry, router, orchestrator, permissions)
config/mcp_servers.json                  <- server entries (github-mcp-server disabled)
shared/scripts/token_report.py           <- token efficiency report
```

- Each agent id has exactly one canonical source (workforce registry or
  `shared/agents/`), preventing configuration drift.
- `SharedRegistry.load()` validates no duplicate capability signatures.
- Gate roles (titan/sage) render as `read` + `git-read` only, `edit: deny`,
  `bash: deny` in adapters.
- Adapters never write `~/.config/opencode`; callers decide output destination
  (gated config change).

## 5. Security findings

| ID | Severity | Finding | Evidence | Disposition |
|----|----------|---------|----------|-------------|
| SEC-01 | Info | GitHub MCP disabled by default; no token configured | `config/mcp_servers.json` `enabled: false`, header `${GITHUB_PERSONAL_ACCESS_TOKEN}`; `tests/test_github_mcp_config.py` (5 pass) | Correct per directive; activation gated |
| SEC-02 | Info | Credentials exclusively via env var, none in config/source | secret scan of new files clean; `test_mcp_catalog.py::test_entry_shapes_are_public_and_secret_free` | Clean |
| SEC-03 | Info | Disabled server reports unavailable, exposes no tools | `mcp_hub.registry.status('github-mcp-server') == 'disabled'`; router reports github capability unavailable (0 tools) | Verified |
| SEC-04 | Info | Write/publish/payment/destroy never auto-approved | `mcp_hub.permissions._NEVER_AUTO`; `PermissionPolicy(auto_approve_write=False)` blocks WRITE without approval | Verified |
| SEC-05 | Info | Handoff records use 0600 permissions; path traversal rejected | `adapters.ash.handoff_path`/`save_handoff` (0o600); `test_ash_adapter.py::test_handoff_path_rejects_traversal` (2 pass) | Verified |
| SEC-06 | Info | Gate roles render edit/bash deny in OpenCode adapter | `render_agent` for titan/sage includes `edit: deny`, `bash: deny` | Verified |
| SEC-07 | Info | Transport bounds redirects/timeouts | `mcp_hub.transport` `allow_redirects`/`timeout` | Verified |
| SEC-08 | High | SAGE automated review unavailable — no independent approval | `docs/shared/policies/sage-review-status.md`; no SAGE integration in repo | **Outstanding** — requires manual review |

No Critical findings. No real credentials, tokens, or secrets in any new file
(verified by scan + tests). No hardcoded GitHub PAT.

## 6. Permission-enforcement evidence

- `mcp_hub/permissions.py`: `PermissionLevel` (READ/WRITE/PUBLISH/PAYMENT/DESTROY);
  `_NEVER_AUTO` = {PUBLISH, PAYMENT, DESTROY}; `PermissionPolicy.check()` raises
  `ApprovalRequired` for WRITE without approval, returns `'auto'` for READ.
- `mcp_hub/orchestrator.py`: `WorkflowOrchestrator._run_step` classifies each
  tool via `classify_tool`, checks `self.policy.check(request, approvals)` before
  calling, enforces rate limits and upstream-risk gating.
- Adapters render gate roles with `edit: deny` / `bash: deny`; non-gate roles
  `bash: { "*": "allow", "rm -rf /*": "deny", ... }`.
- `tests/test_github_mcp_config.py` confirms disabled server + missing-credential
  `RegistryError` from `headers_for_request()`.

Enforcement path verified at execution time (orchestrator calls `policy.check`
before every tool invocation), not merely rendered in config.

## 7. Benchmark evidence

Generated by `shared/scripts/token_report.py` using ASH's existing
`core.token_optimizer` (actual quota-store data):

| Metric | Value | Type |
|--------|-------|------|
| Requests | 76 | actual (quota store) |
| Input tokens | 6,607 | actual (groq) |
| Output tokens | 424 | actual (groq) |
| Total tokens | 7,031 | actual |
| Errors | 0 | actual |
| Estimated USD | $0.00 | estimate (free/local providers) |
| Focused-prompt before | 85 tokens | synthetic (local text estimate) |
| Focused-prompt after | 50 tokens | synthetic (local text estimate) |
| Tokens saved | 35 (41.18%) | synthetic |

Measurement period: single local test run (no live provider calls, no credits
spent). Token-counting: `core.token_optimizer.estimator` (character-based,
conservative, rounds up) + actual provider `usage` where exposed.
Provider coverage: groq (actual), ollama/p2/p/custom (0 tokens, local).
Limitations: optimization comparison is a local-text estimate, not a live
provider A/B test; clearly labeled as such.

## 8. Test results

Command: `python3 -m pytest tests/ -q`
Result: **827 passed, 3 skipped** (skips = live-provider tests needing keys)
Command: `ruff check shared/ adapters/ mcp_hub/catalog.py tests/...`
Result: All checks passed (0 errors)
Command: `python3 -c "json.load(...)"` on 5 config/JSON files
Result: All valid

Newly introduced failures: none.
Existing failures: none (the one flaky timing test
`test_mcp_orchestrator.py::test_independent_steps_run_in_parallel` passes on
re-run; unrelated to this work).
Flaky tests: `test_independent_steps_run_in_parallel` (duration < 0.6s
assertion, system-load dependent).
Skipped tests: 3 (live provider contracts needing API keys).
Tests requiring live credentials: `tests/test_live_provider_contract.py`,
`tests/test_hybrid_providers.py`, `tests/test_providers.py` (need API keys).

## 9. Known limitations

- SAGE automated review unavailable (SEC-08) — manual independent review required.
- GitHub MCP connectivity not tested (no real `GITHUB_PERSONAL_ACCESS_TOKEN`);
  config entry is disabled by default.
- Serena not integrated — symbol-refactoring capability (rename, safe-delete,
  type hierarchy) remains in `core/repo_intel` only.
- Benchmark optimization comparison is a synthetic local-text estimate.

## 10. Open questions requiring independent judgment

1. Should `github-mcp-server` be activated? Requires a real
   `GITHUB_PERSONAL_ACCESS_TOKEN` + `enabled: true` + explicit approval for
   any write operation. Currently disabled.
2. Is the shared registry the right long-term home for specialist definitions,
   or should they remain in `automation/workforce/definitions.json` only?
3. Should adapter sample outputs (`adapters/*/output/`) be shipped or treated
   as developer-only renderings?

## 11. Files and components requiring special attention

- `config/mcp_servers.json` — contains disabled github-mcp-server entry gated on
  a credential; do not activate without a real token + approval.
- `mcp_hub/capabilities.json` + `mcp_hub/catalog.py` — shared layer; changes
  affect routing for all MCP servers.
- `shared/agents/titan.json`, `shared/agents/sage.json` — gate roles; verify
  read-only constraint in any edit.
- `shared/policies/permissions.md`, `shared/policies/sage-gate.md` — approval
  gate policy; do not weaken `_NEVER_AUTO` or `PermissionPolicy`.
- `adapters/ash/__init__.py` — handoff path containment + 0600 perms;
  `test_ash_adapter.py` guards traversal.

## SAGE review classification (to be completed by independent reviewer)

Each finding above must be independently classified as:
- VERIFIED — evidence-backed, tests pass, no open risks
- PARTIALLY VERIFIED — mostly sound; specific caveats noted
- UNVERIFIED — no test evidence yet
- FAILED — confirmed problem

TITAN must not assign these verdicts. SAGE approval remains pending until an
actual independent review occurs. This package is ready for review but does not
constitute approval.

---

## Addendum — 2026-12-22 closure session

Prepared by TITAN. SAGE verdict: **PENDING** (not assigned by TITAN).

### Repository state

- Branch `milestone/0.3.4-security-reliability`, HEAD `d8c6f14` (unchanged).
- 35 modified tracked files and 43 untracked entries, all pre-existing from
  earlier sessions except the five files below.
- Tags: `v1.0.0`, `v1.0.0-rc1`, `v1.0.1` (local); `v1.0.1` is an ancestor of HEAD.
- No commit, push, tag or release was made.

### Changed by this session

| File | Change |
|---|---|
| `mcp_hub/registry.py` | stdio `env` templates kept raw until the child starts; `env_for_process()`; `missing_credentials()` now reports missing env variables too; header/missing checks are per header. |
| `mcp_hub/client.py` | A failed stdio handshake appends the child's last 5 stderr lines, redacted with `security.redact_secrets`. |
| `providers/registry.py` | `streaming` capability set to true for the eight OpenAI-compatible providers; false kept for Gemini, Anthropic and Ollama. |
| `mcp_hub/orchestrator.py` | `_ClientPool.discard()`; a transport error drops the dead client before the retry reconnects. |
| `tests/test_mcp_orchestrator.py` | +1 test: the retry creates a second client and closes the dead one. |
| `tests/test_mcp_hub.py` | +2 tests: redacted stderr is surfaced; env template is reported missing and expanded at start. |
| `tests/test_provider_streaming.py` | +1 test: declared streaming capability equals adapter reality for every provider. |
| `docs/*`, `CHANGELOG.md` | MCP matrix, launch readiness, master plan, agent state refreshed. |

### Live MCP verification (this phone)

- `python -m mcp_hub.cli discover --json` → **20 of 22 servers available, 582 tools, 3.7 s**.
- `python -m mcp_hub.cli call theme_mcp theme_list` → task `completed`, real theme list.
- Unavailable: `android_automation_mcp` (Accessibility permission not granted; owner
  must enable it in AntiGem settings) and `rea` (the proot Ubuntu container has no
  `node`: `/usr/bin/env: 'node': No such file or directory`; fix is a REA reinstall).
- Disabled by config: `stitch` (no API key), `github-mcp-server` (no token).

### Validation evidence

- `python -m pytest -q` → **830 passed, 3 skipped** (104 s) before the reconnect fix;
  the MCP orchestrator and hub suites pass with it (47 passed; one timing test
  flaked under a parallel Gradle build and passes when run alone).
- `bash scripts/launch_check.sh` → **PASS** (830 tests, ruff critical checks clean,
  packaging/import OK, UI smoke 200 on `/`, `/js/app.js`, `/api/status`, `/api/trace`,
  `/api/payments/config`).
- `bash scripts/release_check.sh` → **PASS** (version 1.0.1 consistent; tag ancestor).
- Targeted: `test_mcp_hub.py` 34 passed; `test_provider_streaming.py` +
  `test_hybrid_providers.py` 52 passed; provider suites 109 passed; core
  context/conversation/token/chat suites 70 passed; UI/owner/security 90 passed.

### Security results

- No new P0/P1 finding. Permission policy unchanged and still never auto-approves
  publish/payment/destroy. The only credential-adjacent change emits redacted
  stderr text and never header or env values.
- Remaining P2/P3: hosted-mode auth model, session token embedded in the shell,
  CI action SHA pinning, Owner Portal token entropy (all documented in
  `docs/SECURITY_HARDENING.md`).

### Unverified / remaining risks

- Live provider streaming with a real key (no key configured; UI flag stays off).
- On-device Android APK build in this session (see the build log; CI covers it).
- On-device frame-rate profiling on the Snapdragon 732G.
- SAGE independent review of this addendum.

### Suggested SAGE checklist additions

| # | Check | Classification | Evidence |
|---|-------|----------------|----------|
| G1 | No false "available" status for a failing server | | discovery output; registry `status()` |
| G2 | stdio error text is redacted and bounded | | `client.connect`; `test_stdio_failure_reports_redacted_stderr` |
| G3 | No credential value in public status | | `registry.public_dict()`; `test_registry_never_exposes_header_values` |
| G4 | Streaming capability matches adapters | | `test_registry_streaming_capability_matches_adapters` |
| G5 | Unavailable servers enumerate with a real reason | | MCP matrix "Not available right now" |
