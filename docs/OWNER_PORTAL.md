# ASH Owner Portal — P0 (read-only)

Status: **P0 built (SAGE B1 Option A). P1/P2 not built and not authorized.**

## What P0 is

A separate, loopback-only, read-only operations view over the existing
one-time payment records (`payments.db`: orders + ledger events). It runs as
its own process on its own port — it is not part of, and never served by,
the user-facing PWA server.

Run it (locally only):

```bash
export ASH_OWNER_TOKEN='<at least 16 characters; a real secret>'
python -m owner_portal.server            # http://127.0.0.1:8797/
# optional: ASH_OWNER_PORT=9000, ASH_OWNER_SECURE_COOKIE=1 (behind HTTPS)
```

## Security model (P0)

- Refuses to start without a ≥16-character `ASH_OWNER_TOKEN`; binds
  loopback only.
- Server-side sessions (HttpOnly, SameSite=Strict cookie, 8h expiry);
  login attempts are constant-time compared and audit-logged
  (`owner.portal.login` success/denied via `core/security_audit.py`).
- The payments database is opened `mode=ro` — **no business-data writes**.
  Logout only clears the in-memory session. All other write methods → 405.
- No secrets are stored in or rendered by the portal (the DB holds none);
  no subscriptions, plans, users, payouts, or test/live toggles exist in P0.
- Behind any real deployment, terminate TLS in front of it and set
  `ASH_OWNER_SECURE_COOKIE=1`.

## Deliberately not in P0 (gated — SAGE B1 Option A)

- **P1 — hosted auth + subscriptions:** requires owner rulings on hosting
  provider/cost, operator legal identity, and the subscription product
  definition, plus legal review. No users/plans tables exist yet.
- **P2 — payouts:** requires a separate explicit owner ruling on payout
  authority. Payout destination changes must be Owner-only with MFA
  step-up, executed through the payment provider's merchant process; the
  portal would store masked metadata only, never bank credentials.
- Portal screens such as MRR/conversion must not be faked from one-time
  order data; they belong to a future subscriptions domain.

See `docs/HOSTING.md` for the hosting evaluation and
`docs/OPERATOR_SETUP.md` for the operator/legal checklist that gates P1.
