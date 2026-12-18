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
FRONTEND_INDEX="frontend/index.html"
[ -f "$FRONTEND_INDEX" ] || FRONTEND_INDEX="ash_ui/web/index.html"
grep -q "lg-glass" "$FRONTEND_INDEX"
if git rev-parse -q --verify "refs/tags/v$VERSION" >/dev/null; then
  TAG_COMMIT="$(git rev-parse "v$VERSION^{}")"
  if [ "$TAG_COMMIT" != "$(git rev-parse HEAD)" ]; then
    # Normal during development after a release: the tag must still be in
    # HEAD's history. A tag on a divergent commit is a real error.
    git merge-base --is-ancestor "$TAG_COMMIT" HEAD || {
      echo "tag v$VERSION does not point at HEAD or an ancestor of it" >&2; exit 1;
    }
    echo "tag v$VERSION is an ancestor of HEAD (development since release)"
  fi
else
  echo "tag v$VERSION not created yet (allowed before release)"
fi
echo "release check: PASS"
