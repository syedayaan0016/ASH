#!/bin/sh
# Release gate: version identity and tag must match the release commit.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VERSION="$(python3 -c 'from core import __version__; print(__version__)')"
echo "version: $VERSION"
python3 -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])" | grep -qx "$VERSION"
python3 -c "from ash_ui.server import status_payload; print(status_payload()['version'])" | grep -qx "$VERSION"
grep -q "Current release: \*\*v$VERSION" README.md
grep -q "lg-glass" ash_ui/web/index.html
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; then
  TAG_COMMIT="$(git rev-parse "v$VERSION^{}")"
  [ "$TAG_COMMIT" = "$(git rev-parse HEAD)" ] || {
    echo "tag v$VERSION does not point at HEAD" >&2; exit 1;
  }
else
  echo "tag v$VERSION not created yet (allowed before release)"
fi
echo "release check: PASS"
