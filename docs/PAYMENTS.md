# Payments in ASH

ASH supports optional payments through **hosted checkout only** (Stripe or
Razorpay). ASH never receives, renders or stores card numbers, so it stays
out of PCI-DSS cardholder-data scope. The provider hosts the payment page.

## Security model

- **No card data.** Only the provider's hosted page handles card details.
- **Secrets stay in the environment** (`.env`, gitignored, mode 600). They are
  never returned by APIs, printed, or stored in the ledger.
- **Webhook signatures are mandatory.** Raw request bodies are verified with
  HMAC before anything is recorded:
  - Stripe: `Stripe-Signature` (`t=...,v1=...`), HMAC-SHA256 over
    `timestamp.body`, with a 5-minute replay window.
  - Razorpay: `X-Razorpay-Signature`, HMAC-SHA256 over the raw body, plus a
    5-minute `created_at` freshness window.
- **Idempotent ledger.** Replayed webhooks are ignored by event id.
- **Minimal storage.** The SQLite ledger keeps provider, event id, event type,
  amount, currency, status and time only. No payloads, emails or customer data.
- **Live-mode gate.** Test keys are required unless
  `ASH_PAYMENTS_LIVE=1` *and* a live-looking key is configured.
- **Loopback only.** The webhook receiver binds `127.0.0.1`; real providers
  need an HTTPS tunnel in front of it.

## Configuration

```sh
cp .env.example .env
# then fill, for example:
ASH_PAYMENTS_PROVIDER=stripe        # mock | stripe | razorpay
ASH_PAYMENTS_CURRENCY=INR
ASH_PAYMENTS_AMOUNT_MINOR=1000      # 1000 = ₹10.00 / $10.00
STRIPE_SECRET_KEY=sk_test_...       # test key until you flip live mode
STRIPE_WEBHOOK_SECRET=whsec_...
# or Razorpay
RAZORPAY_KEY_ID=rzp_test_...
RAZORPAY_KEY_SECRET=...
RAZORPAY_WEBHOOK_SECRET=...
# Optional: restrict currencies (comma-separated, default INR)
# ASH_PAYMENTS_CURRENCIES=INR,USD
```

`mock` needs no keys and is the default for local development.

## Razorpay Orders flow (server-side)

1. `POST /api/payments/order` — ASH calls Razorpay `POST /v1/orders`
   server-side with a server-generated amount, currency and unique ASCII
   receipt; the returned order is stored in the local order state machine.
2. The browser receives **only** the public `key_id`, `order_id`, amount and
   currency. The key secret and webhook secret never leave the server.
3. The dedicated page `/pay/razorpay?order=<id>` loads Razorpay Checkout in
   an isolated page with its own CSP; the main Liquid Glass UI keeps its
   strict `script-src 'self'` policy, and the Android WebView keeps its
   loopback-only request filter (the checkout page opens in the system
   browser via `ASHNative.openCheckout`).
4. The Checkout callback (`razorpay_payment_id`, `razorpay_order_id`,
   `razorpay_signature`) is posted to `POST /api/payments/verify`. ASH uses
   the **server-stored** order id, verifies
   `HMAC-SHA256(order_id + "|" + payment_id, key_secret)`, then atomically
   moves the order to `paid` and records one ledger event. The frontend
   callback is never trusted on its own.
5. Webhooks at `/webhooks/razorpay` are verified over the raw body with
   `X-Razorpay-Signature`, reconciled with `GET /v1/payments/:id` (captured,
   amount and currency must match), and credited exactly once. Duplicate
   events and duplicate payment ids never grant a second credit.

Order states: `created → attempted → paid | failed | cancelled | expired`;
`failed` may be retried. Terminal states (`paid`, `cancelled`, `expired`)
never change.

Payment state and recovery endpoints:

- `GET /api/payments/status?order=<id>` — order status, transition audit and
  ledger events for that order.
- `POST /api/payments/cancel` — cancels an unfinished order when the Checkout
  modal is dismissed.
- `POST /api/payments/retry` — creates a fresh order with the same amount and
  currency after a failure/cancellation. Paid orders can never be retried.

To enable TEST MODE:

1. Create a Razorpay account and open **Dashboard → Settings → API Keys**;
   generate **Test** keys (mode toggle = Test).
2. Set `ASH_PAYMENTS_PROVIDER=razorpay`, `RAZORPAY_KEY_ID=rzp_test_...`,
   `RAZORPAY_KEY_SECRET=...` in `.env` (mode 600, gitignored).
3. Set a webhook at **Dashboard → Webhooks → Add Webhook** pointing to your
   HTTPS tunnel URL `https://<tunnel>/webhooks/razorpay`; select
   `payment.captured` and `order.paid`; copy the webhook secret into
   `RAZORPAY_WEBHOOK_SECRET`.
4. Leave `ASH_PAYMENTS_LIVE` unset (or `0`). ASH refuses live keys unless
   this is `1`.
5. Restart ASH, run `python dev.py payments`, then
   `python -m pytest tests/test_razorpay.py tests/test_orders.py tests/test_razorpay_webhook.py tests/test_payment_ui.py -q`.

No real payment is made by these tests; all calls are mocked.

## Usage

Create a checkout session (Python):

```python
from payments.gateway import create_checkout

session = create_checkout(
    1000, "INR", "Support ASH",
    success_url="http://127.0.0.1:8765/?paid=1",
)
print(session["url"])
```

Receive webhooks:

```sh
python -m payments.webhook_server    # http://127.0.0.1:8766
# point the provider's webhook at https://<tunnel>/webhooks/stripe
#                                  or https://<tunnel>/webhooks/razorpay
```

Inspect the ledger:

```python
from payments.ledger import list_events, totals
print(totals(), list_events(limit=10))
```

## Tests

`python -m pytest tests/test_payments.py tests/test_razorpay.py
tests/test_orders.py tests/test_razorpay_webhook.py
tests/test_payment_ui.py -q` runs everything offline with the `mock`
provider and TEST-MODE-shaped keys: signature checks, replay rejection,
amount mismatch, duplicate-credit protection and a loopback webhook round-trip.

## Rollback

Payments are additive and optional: unset the `ASH_PAYMENTS_*` variables,
delete `automation/state/payments.db` if you want a clean ledger, and remove
the `payments/` package if you no longer want the feature.
