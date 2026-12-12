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
  - Razorpay: `X-Razorpay-Signature`, HMAC-SHA256 over the raw body.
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
```

`mock` needs no keys and is the default for local development.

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

`python -m pytest tests/test_payments.py -q` runs everything offline with
the `mock` provider: signature checks, replay rejection, idempotency and a
loopback webhook round-trip.

## Rollback

Payments are additive and optional: unset the `ASH_PAYMENTS_*` variables,
delete `automation/state/payments.db` if you want a clean ledger, and remove
the `payments/` package if you no longer want the feature.
