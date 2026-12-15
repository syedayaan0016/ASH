# ASH backup and recovery

ASH stores local state as JSON. It is not encrypted at rest. Keep backups in a
private location and preserve any existing backup or recovery archive before
restoring.

## State to include

- `memory/profile.json`: user-controlled persistent memory settings and items.
- `memory/chat.json`: local conversation history used for context.
- `automation/state/tasks.json`, `dev_jobs.json`, `approvals.json`, and
  `llm_cooldowns.json`: tasks, job state, proposal decisions, and provider state.
  Other state files may also exist (e.g. `images.db`, `payments.db`,
  `provider_quota.json`, `server.state.json`); back up the whole
  `automation/state/` directory plus `memory/` rather than individual files.
- Any project `.env` file: contains credentials; keep it private and never put it
  in a report or public archive.
- Reviewed proposal backups (`*.bak`) and existing recovery archives.

## Make a backup

Stop ASH and its workers before copying state. Create a new timestamped archive
outside the repository so it cannot be mistaken for source or committed by
accident. Do not replace an existing backup with the same name. On Termux, a
private directory under `$HOME` is suitable; use Android shared storage only if
its access controls are appropriate for the data.

Example from the repository root (replace the destination with a new private
path):

```sh
tar -czf "$HOME/ash-backup-YYYYMMDD-HHMMSS.tar.gz" \
  memory/profile.json memory/chat.json automation/state
```

Add `.env` only when you have a secure backup destination and a specific need to
restore those credentials. The example intentionally omits it.

## Restore

1. Stop ASH and all worker processes.
2. Make a fresh backup of the current state before restoring anything.
3. Extract the archive into a temporary directory and inspect its paths and JSON
   files before copying.
4. Move current files aside to a new timestamped recovery directory; do not
   overwrite them.
5. Restore only the required state files, preserving private file permissions.
6. Start ASH and inspect `python dev.py state --json`, memory settings, and the
   worker/job status before resuming automation.

If JSON is invalid, keep the original and backup unchanged. Restore from the
most recent known-good copy or use the application's memory commands to repair
individual entries. Proposal backups are separate from state archives and must
also be preserved.
