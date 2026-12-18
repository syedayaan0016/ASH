# Operator setup checklist (required before any public deployment)

Status: **owner input required — placeholders must not be fabricated.**

ASH ships as local-first beta software with an explicit "not a legal
compliance claim" disclaimer in the UI. Before any hosted/public deployment,
the operator must supply the following real values and get qualified legal
review. Until then, do not claim compliance with any privacy/data-protection
regime.

## Values the owner must provide

1. Legal operator identity (person or entity name shown in About/contact).
2. Contact email/address for privacy and support requests.
3. Jurisdiction and governing law.
4. Policy effective date and version number.
5. Refund/dispute process for optional payments (provider, timelines,
   who decides).
6. Data-retention periods if a hosted mode is ever built (local mode:
   data stays until the user deletes it via Memory/chat/image controls).

## Where the values go

- `ash_ui/server.py` `/api/about` payload fields: `developer`, `contact`,
  `data_storage`, `notes` (currently safe placeholders such as
  "Set by the operator/deployer").
- Inline Privacy / Terms & disclosures cards in `frontend/js/app.js`
  (Settings/About screens) — update retention, egress, and contact text to
  match the versioned policy.
- `docs/SECURITY.md` Known limits section — remove or revise the local-only
  statements only if a hosted mode actually ships.

## Local-mode data handling (available today)

- Export: Settings → "Export my memory (JSON)", "Export conversation (JSON)".
- Delete: Memory items (Promote/Delete), `/memory delete <ID>`, conversation
  clear (removes `memory/chat.json`, `.tmp`, and `.backup`), image-history
  delete.
- ASH has no cloud account in the local build; there is no account-deletion
  endpoint because there is no account. Operator-managed local files under
  `memory/` and `automation/state/` are the system of record.

## Gate

Publishing a versioned privacy/terms policy requires owner-supplied details
plus legal review and SAGE review. This checklist completes the engineering
side; it does not substitute for that approval.
