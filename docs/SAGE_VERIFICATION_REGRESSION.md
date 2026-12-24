# SAGE Verification Report — ASH Regression Detection

| Field | Value |
|---|---|
| Repository | ASH (`projects/ASH`) |
| Branch | `milestone/0.3.4-security-reliability` (HEAD `d8c6f14`) |
| Review target | Regression detection script (mission priority #3) |
| SAGE outcome | **PARTIALLY VERIFIED** |
| Date | 2026-12-25 |
| Reviewer | SubQ (autonomous agent) |

## Scope

Additive only; no existing code modified:

1. `scripts/regression_check.sh` — captures `tests_passed` / `tests_failed` / `tests_skipped` (pytest) and `ruff_violations` (ruff JSON count), compares against a committed baseline, exits `1` on regression, `0` on pass.
2. `scripts/regression_baseline.json` — baseline snapshot (local working tree: 898 passed, 3 skipped, 872 ruff violations).

A regression is defined as: `tests_failed` increases, `tests_passed` decreases, or `ruff_violations` increases.

## Independent review (8 SAGE dimensions)

| Dimension | Verdict | Evidence |
|---|---|---|
| Architecture compatibility | VERIFIED | New script lives in `scripts/` alongside existing `launch_check.sh` / `release_check.sh`; uses the same `ROOT`-anchoring pattern and `mktemp`+`trap` cleanup. No existing gate replaced. |
| Security and permissions | VERIFIED | Read-only: runs pytest + ruff, writes only to a `mktemp` file (cleaned by `trap`). No network, no installs, no secrets, no root. `--fix` not used. |
| Dependency footprint | VERIFIED | Zero new dependencies — uses only `bash`, `python3`, `ruff` (already integrated), all already present. |
| Regression risk | PARTIALLY VERIFIED | Script logic verified both ways: **PASS** (baseline==current → `PASS — no regression`, exit 0) and **FAIL** (759→872 → `FAIL — regression detected`, exit 1). CI wiring deferred (see blocker) to avoid destabilizing CI. |
| Test coverage | PARTIALLY VERIFIED | No unit tests for the shell script itself; verified by direct execution of both branches. |
| Offline functionality | VERIFIED | Fully offline; pytest and ruff are local. |
| Phone performance | VERIFIED | One pytest run (~110s) + one ruff scan; no background threads, no persistent state. |
| License compliance | VERIFIED | New files are original ASH code under Apache-2.0; no third-party code added. |

## Known blockers (honest status — CI wiring DEFERRED)

1. **Concurrent untracked work destabilizes the baseline.** The working tree contains extensive untracked files not created by this task and actively changing during the session: `collaboration/` (9 files, ~113 ruff violations, mtimes 02:18–02:35), `AI_COLLABORATION_*`, `adapters/`, `core/token_optimizer/`, `core/repo_intel/`, `core/context_engine/`, plus many new test/doc files.
2. **Baseline does not match the committed tree.** HEAD (`d8c6f14`) tracks **45** test files; the working tree has **64** (19 untracked). `collaboration/` has **0** tracked files. Wiring the regression check into CI with the current local baseline would compare CI's committed tree against a baseline built from extra untracked files → **false `tests_passed` regression → CI fails spuriously.**
3. **No commit made.** The baseline and script are not committed (commit requires owner approval per the autonomy contract).

**Consequence:** the regression check is verified and usable locally, but the CI gate is **not** enabled. Status remains **PARTIALLY VERIFIED** until:
- the working tree is committed/stabilized, and
- the baseline is regenerated against that committed tree, and
- the CI step is added and observed to pass on a clean run.

## SAGE outcome

**PARTIALLY VERIFIED**

- Script is correct, reversible, zero-dependency, and both PASS/FAIL branches are proven.
- CI integration deliberately deferred to avoid a false-positive gate (per "do not destabilize the working tree" and "do not weaken or bypass CI").

## Recommended next actions

1. Regenerate `scripts/regression_baseline.json` from a stable, committed tree (after the owner commits the pending working-tree changes).
2. Then add the CI step: `bash scripts/regression_check.sh` in the `checks` job of `.github/workflows/test.yml`.
3. Observe one clean CI run before treating the gate as active.

Working tree: additive changes only (`scripts/regression_check.sh`, `scripts/regression_baseline.json`, this doc). Nothing committed or pushed.
