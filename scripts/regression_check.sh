#!/usr/bin/env bash
# ASH regression detection: captures test + lint metrics and compares against
# a committed baseline. Exits 0 when no metric has regressed, 1 otherwise.
#
# A metric regresses when:
#   - tests_failed increases
#   - tests_passed decreases
#   - ruff_violations increases
#
# Usage: scripts/regression_check.sh [baseline.json]
#   baseline defaults to scripts/regression_baseline.json
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

BASELINE="${1:-scripts/regression_baseline.json}"
TMP_RESULTS="$(mktemp "${TMPDIR:-/tmp}/ash-regression.XXXXXX.json")" \
  || { echo "cannot create temp file"; exit 1; }
trap 'rm -f "$TMP_RESULTS"' EXIT

# --- collect test metrics ---------------------------------------------------
TEST_OUT="$(python3 -m pytest -q 2>&1)" || true
PASSED="$(printf '%s\n' "$TEST_OUT" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+' || echo 0)"
FAILED="$(printf '%s\n' "$TEST_OUT" | grep -oE '[0-9]+ failed' | grep -oE '[0-9]+' || echo 0)"
SKIPPED="$(printf '%s\n' "$TEST_OUT" | grep -oE '[0-9]+ skipped' | grep -oE '[0-9]+' || echo 0)"
[ -n "$PASSED" ] || PASSED=0
[ -n "$FAILED" ] || FAILED=0
[ -n "$SKIPPED" ] || SKIPPED=0

# --- collect ruff metrics ---------------------------------------------------
RUFF_COUNT=0
if command -v ruff >/dev/null 2>&1; then
  RUFF_OUT="$(ruff check . --output-format json 2>/dev/null)" || true
  RUFF_COUNT="$(printf '%s\n' "$RUFF_OUT" | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))' 2>/dev/null || echo 0)"
fi

# --- write current results --------------------------------------------------
cat > "$TMP_RESULTS" <<EOF
{"tests_passed":$PASSED,"tests_failed":$FAILED,"tests_skipped":$SKIPPED,"ruff_violations":$RUFF_COUNT}
EOF

echo "Current:  tests_passed=$PASSED tests_failed=$FAILED tests_skipped=$SKIPPED ruff_violations=$RUFF_COUNT"

# --- no baseline: write current as baseline, exit 0 ------------------------
if [ ! -f "$BASELINE" ]; then
  echo "No baseline at $BASELINE; writing current results as the initial baseline."
  cp "$TMP_RESULTS" "$BASELINE"
  exit 0
fi

# --- compare against baseline ----------------------------------------------
python3 - "$BASELINE" "$TMP_RESULTS" <<'PY'
import json, sys
baseline_path, current_path = sys.argv[1], sys.argv[2]
baseline = json.load(open(baseline_path))
current = json.load(open(current_path))
regressed = False
for key, label in (("tests_failed", "test failures"),
                   ("tests_passed", "passing tests"),
                   ("ruff_violations", "ruff violations")):
    b = baseline.get(key, 0)
    c = current.get(key, 0)
    if key == "tests_passed":
        if c < b:
            print(f"REGRESSION: {label} {b} -> {c}")
            regressed = True
    else:
        if c > b:
            print(f"REGRESSION: {label} {b} -> {c}")
            regressed = True
if regressed:
    print("FAIL — regression detected vs baseline")
    sys.exit(1)
print(f"PASS — no regression vs baseline ({baseline_path})")
PY
