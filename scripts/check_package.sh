#!/bin/sh
# Verify that the installed console script works from outside the repository.
set -uo pipefail
P="${ASH_PKG_VENV:-${TMPDIR:-/tmp}/ash-check-pkg}"
python3 -m venv "$P" || exit 1
"$P/bin/pip" install -q --no-deps . || exit 1
"$P/bin/pip" install -q "requests>=2.32,<3" "python-dotenv>=1.0,<2" || exit 1
VERSION="$(cd "$P" 2>/dev/null && "$P/bin/ash" version 2>&1 | head -1)"
echo "installed ash version: $VERSION"
[ -n "$VERSION" ] || exit 1
"$P/bin/python" -c "import ash_ui, core, automation, providers, payments; print('imports OK')" || exit 1
