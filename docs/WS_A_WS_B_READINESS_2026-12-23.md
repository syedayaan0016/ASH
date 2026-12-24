# WS-A / WS-B Readiness (no-merge)

Date: 2026-12-23
Baseline: `milestone/0.3.4-security-reliability` @ `d8c6f14`
Rule: do not merge isolated-looking packages; file ownership, deps, tests, integration boundaries must be explicit. SAGE verifies.

## WS-A — RouteDecision scorer (TITAN evidenced)
**Status:** READY FOR ISOLATED SAGE/OWNER COMMIT CANDIDATE (no wiring).

**File ownership (exact):**
- `providers/routing.py` (new)
- `tests/test_route_decision.py` (new)
- `docs/engineering/PARALLEL_WORK_HANDOFF.md` (new)

**Dependencies:** stdlib only (`dataclasses`, `collections.abc`). No core/providers runtime imports. No env/network/fs.
**Integration boundary:** NOT wired into `LLMRouter` or server. `RouteDecision`/`route()` referenced only inside `providers/routing.py` (grep verified). Wiring is a separate SAGE-gated change.
**Tests (actual):**
- `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_route_decision.py` → **15 passed**.
- Included in full suite → 895 passed, 3 skipped.
**Risks/gates:** scorer unused until wired; wiring requires SAGE review (audit/handoff). No commit without owner approval.
**SAGE:** PASS WITH CONDITIONS (keep unwired, isolated candidate, wiring review).

## WS-B — Payments + Owner Portal hardening (minimal safe slice)
**Status:** TEST-GREEN; ISOLATION CANDIDATE ONLY WITH EXCLUSIONS.

**File ownership (proposed minimal slice):**
- `payments/gateway.py`
- `payments/razorpay.py`
- `payments/webhook_server.py`
- `owner_portal/server.py`
- `tests/test_payments.py`
- `tests/test_razorpay.py`
- `tests/test_razorpay_webhook.py`
- `tests/test_owner_portal.py`
- `tests/test_orders.py`
- `tests/test_payment_ui.py`

**Explicit exclusions (cross-cutting, do NOT bundle as WS-B):**
- `core/state_lock.py` (stdlib-only but imported by `core/assistant.py`, `core/conversation_store.py`; WS-C/F dependency).
- `providers/registry.py` (provider-routing overlap WS-C/B; not payments-owned).
- `ash_ui/server.py` payment endpoint wiring (WS-F integration hub).

**Dependencies:**
- payments: stdlib + existing `requests` dep + intra-package `payments.*` imports only.
- owner_portal: stdlib + lazy `payments.orders` db path import.
- No new deps.

**Integration boundaries:**
- `ash_ui/server.py` imports payments modules for `/api/payments/*` flows (WS-F depends on WS-B). Do not merge WS-B by editing server in isolation.
- `owner_portal/server.py` reads orders DB path; schema/DB contract owned by payments/orders.
- Runtime behavior change is limited to payment/portal hardening; no provider routing/UI architecture changes.

**Tests (actual):**
- `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_payments.py tests/test_razorpay.py tests/test_razorpay_webhook.py tests/test_owner_portal.py tests/test_orders.py tests/test_payment_ui.py` → **69 passed**.

**Risks/gates:**
- WS-F server still imports payments; isolated commit without server alignment may break integration context (do not merge blindly).
- Owner-portal/payment surfaces are security-sensitive; SAGE verification required before integration.
- No credentials/secrets; `.env` remains ignored/untracked.

## Decision
- WS-A: ready for isolated candidate review/owner-approved commit.
- WS-B: ready for isolated review package; not merge-ready until WS-F server coupling reviewed explicitly.
- WS-F untouched.
