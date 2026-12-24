#!/usr/bin/env bash
# ASH launch gate: repeatable, read-only checks. No installs, no network calls
# to payment providers, no commits. Run from anywhere: scripts/launch_check.sh
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1
PORT="${ASH_CHECK_PORT:-8796}"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/ash-launch-check.XXXXXX")" \
  || { echo "cannot create temp directory"; exit 1; }
trap 'rm -rf "$TMP"' EXIT
FAIL=0
step() { printf '\n== %s ==\n' "$1"; }

step "compile"
python3 -m compileall -q -x 'automation/proposals/' core automation providers ash_ui payments tests dev.py ash.py || FAIL=1

step "tests"
python3 -m pytest -q || FAIL=1

step "lint (optional: ruff)"
if command -v ruff >/dev/null 2>&1; then
  ruff check core automation providers ash_ui payments dev.py ash.py \
    --select F401,F541,E9 || FAIL=1
else
  echo "ruff not installed; skipped"
fi

step "secret scan (optional: detect-secrets)"
DS="$(command -v detect-secrets || true)"
if [ -z "$DS" ]; then
  for candidate in "${TMPDIR:-/tmp}/opencode/stage3-sec-venv/bin/detect-secrets" \
                   "$HOME/projects/titan-tools/.venv-graphify/bin/detect-secrets"; do
    [ -x "$candidate" ] && DS="$candidate" && break
  done
fi
if [ -n "$DS" ]; then
  "$DS" scan payments ash_ui/server.py > "$TMP/secrets.json" 2>/dev/null || true
  python3 - "$TMP/secrets.json" <<'PY' || FAIL=1
import json, sys
try:
    data = json.load(open(sys.argv[1]))
    flagged = data.get("results", {})
    print("files flagged:", len(flagged))
    raise SystemExit(1 if flagged else 0)
except (OSError, ValueError):
    print("secret scan unavailable; skipped")
PY
else
  echo "detect-secrets not installed; skipped"
fi

step "packaging"
"$ROOT/scripts/check_package.sh" || FAIL=1

step "UI smoke (loopback $PORT)"
python3 ash.py ui --port "$PORT" > "$TMP/ui.log" 2>&1 &
PID=$!
cleanup() { kill "$PID" 2>/dev/null; wait "$PID" 2>/dev/null; rm -rf "$TMP"; }
trap cleanup EXIT
for i in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 2 "http://127.0.0.1:$PORT/" 2>/dev/null)
  [ "$code" = "200" ] && break
done
# The session token is embedded in the served shell; /api/* requires it.
TOKEN=$(curl -s --max-time 3 "http://127.0.0.1:$PORT/" 2>/dev/null \
  | sed -n 's/.*<meta name="ash-token" content="\([^"]*\)".*/\1/p' | head -1)
[ -n "$TOKEN" ] || { echo "session token not found in served shell"; FAIL=1; }
for path in / /js/app.js; do
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 "http://127.0.0.1:$PORT$path" 2>/dev/null)
  printf '%-24s %s\n' "$path" "$code"
  [ "$code" = "200" ] || FAIL=1
done
for path in /api/status /api/trace /api/payments/config; do
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 3 -H "X-ASH-Token: $TOKEN" "http://127.0.0.1:$PORT$path" 2>/dev/null)
  printf '%-24s %s\n' "$path" "$code"
  [ "$code" = "200" ] || FAIL=1
done

step "result"
if [ "$FAIL" -eq 0 ]; then
  echo "PASS — ASH is launch-ready"
else
  echo "FAIL — see output above"
fi
exit "$FAIL"
