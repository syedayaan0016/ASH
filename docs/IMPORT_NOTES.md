# ASH import notes

**Imported:** 23 November 2026  
**Source archive:** `/sdcard/Download/ash-repo.tar.gz` (97 KB, exported from standalone Termux at 01:26)
**Original location:** `/data/data/com.termux/files/home/ASH`

## Verification performed

- `gzip -t` — archive intact.
- 158 entries, no absolute or `../` traversal paths.
- Git history preserved: `83e5335` (HEAD -> master), `0d504ce`.
- Working-tree state matches the saved memory export exactly:
  modified `automation/approval.py`, `automation/code_generator.py`, plus the
  untracked `.bak` files, `-not`, and `tatus --short --branch`.
- Source present: 1,858 lines across 6 `core/` and 9 `automation/` modules.

## What was added to the original repo

Only this `docs/` directory:

- `docs/PROJECT_ASH_MEMORY.md` — the verbatim ChatGPT memory export.
- `docs/IMPORT_NOTES.md` — this file.

No source, config, or git files were modified or reconstructed. The earlier
placeholder folders created during the documentation-only import were removed.

## Privacy / security reminders

- `.env` (103 bytes) and `memory/` + `config/identity.json` contain private data.
  They are present locally and are correctly ignored by `.gitignore`, but the
  source archive on shared storage **includes** them — delete
  `ash-repo.tar.gz` from `/sdcard/Download` when you no longer need it.
- An earlier, unrelated file `ASH-source.tar.gz` (24 MB, truncated) is also in
  Downloads. It contains an AntiGem bridge CSRF token and should be deleted too.

## Odd files (preserved verbatim)

`-not` (0 bytes) and `tatus --short --branch` (17,499 bytes) are real files in
the repo, almost certainly created by mistyped `git -not` / `git tatus`
commands. They were left untouched.
