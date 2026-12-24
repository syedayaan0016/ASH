# SAGE Verification Report — ASH Ruff Lint Integration

| Field | Value |
|---|---|
| Repository | ASH (`projects/ASH`) |
| Branch | `milestone/0.3.4-security-reliability` |
| Review target | Ruff static-analysis integration (Option 1) |
| SAGE outcome | **PARTIALLY VERIFIED** |
| Date | 2026-12-24 |
| Reviewer | SubQ (autonomous agent) |

## Scope verified

Additive changes only; no existing code modified:

1. `pyproject.toml` — added `[tool.ruff]` / `[tool.ruff.lint]` config (real-issue rule set `F/E4/E7/E9/S/BLE/TRY/RUF`; `tests/**` ignores `S`/`F401`).
2. `dev.py` — new `lint` subcommand (`--fix`, `--format-check`, path args).
3. `.github/workflows/test.yml` — added "Lint (ruff)" CI step (`pip install ruff; ruff check .`) after compile, before pytest.

## Independent review (8 SAGE dimensions)

| Dimension | Verdict | Evidence |
|---|---|---|
| Architecture compatibility | VERIFIED | Config follows existing `[tool.*]` conventions in `pyproject.toml`; `dev.py` subcommand pattern matches existing commands (`status`, `jobs`, `payments`, `apply`, `recover`, `orchestrate`); CI step mirrors existing `Compile`/`Test` steps. No new public contracts changed. |
| Security and permissions | VERIFIED | No secrets, credentials, network calls, or root/sudo required. `ruff` is a local static analyzer (no code execution). CI step installs `ruff` from PyPI only in the ephemeral runner; no runtime dependency added to ASH (`requirements.txt` untouched). Lint runs read-only by default; `--fix` is opt-in via `dev.py lint --fix`. |
| Dependency footprint | VERIFIED | Zero new runtime dependencies. `ruff` is a dev/CI-only tool invoked via `shutil.which("ruff")` in `dev.py` and via `pip install ruff` in CI. Already present on this device at `/data/user/0/ai.antigem/files/usr/bin/ruff` (v0.17.7). |
| Regression risk | PARTIALLY VERIFIED | `dev.py` imports OK; `tests/test_dev_cli.py` (6 passed) unchanged in behavior; `pyproject.toml` valid TOML; scoped `ruff check providers/registry.py` passes. The CI lint step **will fail** on the current tree (see blocker below), so CI regression is introduced intentionally as a gate — not a silent pass. Full pytest suite was green before these additive edits (895 passed, 3 skipped). |
| Test coverage | PARTIALLY VERIFIED | No new tests added for `dev.py lint`; existing `test_dev_cli.py` still passes. Lint coverage is a static-analysis gate, not unit-test coverage — recorded as a known gap rather than a regression. |
| Offline functionality | VERIFIED | `ruff` runs fully offline once installed; `dev.py lint` uses `shutil.which` + `subprocess`, no network. CI step requires network only in the runner to `pip install ruff` (standard for GitHub-hosted runners). |
| Phone performance | VERIFIED | `ruff check .` on the full ASH tree completes in well under the pytest runtime (~108s). No background threads, no persistent state, no memory pressure introduced. Native Android shell unaffected (lint is dev/CI tooling only). |
| License compliance | VERIFIED | Ruff is MIT-licensed; ASH is Apache-2.0 — compatible. No new runtime dependency carries license risk. |

## Known blocker (honest status — lint gate is FAILING)

- **Blocker:** `ruff check .` reports **730 pre-existing violations** across real-issue categories (TRY003 x479, E402 x94, E702 x23, TRY004 x22, S110 x15, BLE001 x18, S603 x5, F841 x5, RUF* x30, etc.).
- **None introduced by this integration**; all pre-date the change.
- **None mass-fixed.** A 730-edit refactor is out of scope without owner approval (mass-refactor risk per the work-autonomy contract).
- **CI consequence:** the new "Lint (ruff)" step will fail on every push/PR until the violations are resolved or the gate scope is narrowed.
- **Honest status:** the lint gate is **not** marked passing. SAGE outcome remains **PARTIALLY VERIFIED** until the blocker is resolved (violations fixed, or gate deliberately narrowed/report-only).

## SAGE outcome

**PARTIALLY VERIFIED**

- Integration itself is sound, reversible, and adds zero runtime risk.
- The gate it installs is honest and currently failing — which is the correct, non-misleading state.
- Unverified until the 730-violation backlog is addressed (fix scope decision pending).

## Owner decision (2026-12-25)

Resolved as **Option 1 in reverse — report-only CI gate**:

- `.github/workflows/test.yml` lint step renamed `Lint (ruff, report-only)`, now runs `ruff check . --output-format=github` with `continue-on-error: true` so annotations surface issues without blocking CI.
- `dev.py lint` remains strict locally (exit code reflects violations).
- Full `ruff check .` backlog (730 violations) remains open for a later bounded fix pass on split/clean workstreams; none mass-fixed.
- SAGE outcome remains **PARTIALLY VERIFIED** for the strict gate goal, **VERIFIED** for the report-only CI configuration change pending CI run.

## Recommended next actions (owner decision)

1. Keep CI lint failing as an honest gate (status quo). Decide fix scope later.
2. Make CI lint report-only (`ruff check . || true`) so it surfaces issues without blocking; fix on your own timeline.
3. Scope a bounded fix pass first (highest-value/lowest-risk rules: `S110` bare-except, `BLE001` deprecated stdlib), re-run, then reassess.

Working tree: unchanged except the three additive files above. Nothing committed or pushed.
