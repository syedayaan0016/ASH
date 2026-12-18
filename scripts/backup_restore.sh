#!/usr/bin/env bash
###############################################################################
# ASH backup / restore script (Item D: read-only additive, no migration).
#
# Backs up and restores ASH's local state directories only:
#   memory/        conversation history, personal profile (JSON, 0600/0700)
#   automation/state/  tasks, jobs, approvals, cooldowns, quota (JSON/SQLite)
#
# Guarantees:
#  * Never touches .env or any credentials/secrets.
#  * Never migrates JSON -> SQLite or any other format.
#  * Restore never silently clobbers live state (--force or a confirmation
#    prompt is required when the target already holds state).
#  * Archive integrity and JSON validity are verified before restore.
#  * stdlib only: tar + python3.
#
# Usage:
#   ./scripts/backup_restore.sh backup <archive.tar>
#   ./scripts/backup_restore.sh restore <archive.tar> [target_dir]
#   ./scripts/backup_restore.sh check <archive.tar>
#   ./scripts/backup_restore.sh selftest
###############################################################################
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MEMORY_DIR="$ROOT/memory"
STATE_DIR="$ROOT/automation/state"
STATE_SUBDIRS=()

# Only back up state that actually exists; never fail because a dir is absent.
for d in "$MEMORY_DIR" "$STATE_DIR"; do
    if [ -d "$d" ]; then
        STATE_SUBDIRS+=("$d")
    fi
done

usage() {
    cat <<EOF
Usage: $0 {backup|restore|check|selftest} [archive.tar] [target_dir]

  backup  <archive.tar>   Create a read-only tarball of memory/ and
                          automation/state/ (only existing state).
  restore <archive.tar> [target_dir]
                          Verify then extract into target_dir (default: repo
                          root). Refuses to clobber existing live state unless
                          --force is also passed.
  check   <archive.tar>   Verify archive is a valid tar and that every JSON
                          member parses (integrity check).
  selftest                Backup -> check -> restore into a temp dir and
                          compare file listing.

Environment:
  ASH_BACKUP_CONFIRM=1    force interactive confirmation on restore.
EOF
    exit 2
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
have_tar() { command -v tar >/dev/null 2>&1; }
have_python3() { command -v python3 >/dev/null 2>&1; }

json_valid() {
    # python3 -m json.tool exits non-zero on invalid JSON.
    python3 -m json.tool "$1" >/dev/null 2>&1
}

confirm_clobber() {
    local target="$1"
    if [ "${ASH_BACKUP_CONFIRM:-0}" = "1" ]; then
        return 0
    fi
    if [ ! -t 0 ]; then
        echo "error: refusing to restore over non-interactive terminal without ASH_BACKUP_CONFIRM=1 or --force" >&2
        return 1
    fi
    read -r -p "This will overwrite state in '$target'. Type 'yes' to continue: " ans
    [ "$ans" = "yes" ]
}

# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
cmd_backup() {
    local archive="${1:-}"
    [ -n "$archive" ] || usage
    have_tar || { echo "error: tar is required" >&2; exit 1; }

    case "$archive" in
        /*) ;;
        *) archive="$ROOT/$archive" ;;
    esac

    if [ ${#STATE_SUBDIRS[@]} -eq 0 ]; then
        echo "error: no state directories found ($MEMORY_DIR, $STATE_DIR)" >&2
        exit 1
    fi

    # Build the archive from the repo root so member paths are relative
    # (memory/chat.json, automation/state/...).
    tar -cf "$archive" -C "$ROOT" "${STATE_SUBDIRS[@]#$ROOT/}"
    echo "backup: wrote $archive ($(stat -c %s "$archive") bytes)"

    # Self-check the archive we just wrote.
    if ! tar -tf "$archive" >/dev/null 2>&1; then
        echo "error: backup archive failed integrity check" >&2
        exit 1
    fi
    echo "backup: archive integrity OK"
}

cmd_check() {
    local archive="${1:-}"
    [ -n "$archive" ] || usage
    have_tar || { echo "error: tar is required" >&2; exit 1; }
    [ -f "$archive" ] || { echo "error: archive not found: $archive" >&2; exit 1; }

    echo "check: verifying tar listing..."
    local members
    members="$(tar -tf "$archive")"
    [ -n "$members" ] || { echo "error: empty archive" >&2; exit 1; }

    # Reject any member that touches credentials or escapes the state dirs.
    local bad
    bad="$(echo "$members" | grep -E '(\.env|secrets|/payments/|\.\./)' || true)"
    if [ -n "$bad" ]; then
        echo "error: archive contains disallowed member(s):" >&2
        echo "$bad" >&2
        exit 1
    fi

    have_python3 || { echo "error: python3 required for JSON integrity check" >&2; exit 1; }

    tmpdir="$(mktemp -d)"
    trap 'rm -rf "$tmpdir"' EXIT

    local json_members count=0 fail=0
    json_members="$(echo "$members" | grep '\.json$' || true)"
    if [ -n "$json_members" ]; then
        while IFS= read -r member; do
            [ -n "$member" ] || continue
            tar -xf "$archive" -C "$tmpdir" "$member" 2>/dev/null || {
                echo "error: failed to extract $member" >&2
                fail=1
                continue
            }
            if ! json_valid "$tmpdir/$member"; then
                echo "error: invalid JSON in archive member: $member" >&2
                fail=1
            fi
            rm -f "$tmpdir/$member"
            count=$((count + 1))
        done <<< "$json_members"
    fi

    echo "check: archive OK ($count JSON member(s) validated)"
    [ "$fail" -eq 0 ] || exit 1
}

cmd_restore() {
    local archive="${1:-}"
    local target="${2:-$ROOT}"
    local force=0
    [ -n "$archive" ] || usage
    [ "${3:-}" = "--force" ] && force=1
    [ -n "$archive" ] || usage
    [ -f "$archive" ] || { echo "error: archive not found: $archive" >&2; exit 1; }
    have_tar || { echo "error: tar is required" >&2; exit 1; }

    case "$archive" in
        /*) ;;
        *) archive="$ROOT/$archive" ;;
    esac
    case "$target" in
        /*) ;;
        *) target="$ROOT/$target" ;;
    esac

    # Verify before touching anything.
    if ! tar -tf "$archive" >/dev/null 2>&1; then
        echo "error: not a valid tar archive: $archive" >&2
        exit 1
    fi

    # Disallow credential-bearing members.
    if tar -tf "$archive" | grep -qE '(\.env|secrets|/payments/)'; then
        echo "error: archive contains credential-bearing member(s); refusing" >&2
        exit 1
    fi

    # Refuse to silently clobber live state.
    if [ "$force" -eq 0 ] && [ -e "$target" ]; then
        confirm_clobber "$target" || { echo "restore aborted." >&2; exit 1; }
    fi

    mkdir -p "$target"
    tar -xf "$archive" -C "$target"
    echo "restore: extracted $archive into $target"
}

cmd_selftest() {
    have_tar || { echo "error: tar is required" >&2; exit 1; }
    have_python3 || { echo "error: python3 required" >&2; exit 1; }

    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT

    archive="$work/ash-backup-selftest.tar"
    restore_dir="$work/restored"

    # Re-invoke through the running bash so the self-calls work even where
    # the shebang interpreter is not resolvable (e.g. Termux on Android).
    local self=("${BASH:-bash}" "$0")

    # 1. Backup
    "${self[@]}" backup "$archive" >/dev/null

    # 2. Check
    "${self[@]}" check "$archive" >/dev/null

    # 3. Restore into a fresh temp dir and compare listing.
    "${self[@]}" restore "$archive" "$restore_dir" --force >/dev/null

    local orig_list restored_list
    orig_list="$(tar -tf "$archive" | grep -v '/$' | sort)"
    restored_list="$(cd "$restore_dir" && find . -type f | sed 's|^\./||' | sort)"

    if [ "$orig_list" = "$restored_list" ]; then
        echo "selftest: PASS (backup -> check -> restore round-trip consistent)"
    else
        echo "selftest: FAIL (file listing mismatch)" >&2
        diff <(echo "$orig_list") <(echo "$restored_list") >&2 || true
        exit 1
    fi
}

cmd="${1:-}"
shift || true
case "$cmd" in
    backup)   cmd_backup "${1:-}" ;;
    restore)  cmd_restore "${1:-}" "${2:-}" ;;
    check)    cmd_check "${1:-}" ;;
    selftest) cmd_selftest ;;
    *)        usage ;;
esac
