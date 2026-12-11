# PharmaPrep AI

PharmaPrep AI helps pharmacy students turn question papers into editable revision drafts. The interface uses Next.js, React and TypeScript. Student and administration screens share one responsive Liquid Glass design system.

## On-device development

The Android development path stays lightweight and uses Python's standard library plus SQLite. It makes no cloud call by default; answer outlines are placeholders and clearly require review.

```sh
cd backend
PP_DATA_DIR="$HOME/.pharmaprep" python -m app.server
```

In another terminal:

```sh
cd frontend
pnpm install
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 pnpm dev
```

Open `http://127.0.0.1:3000`. The backend binds to `127.0.0.1` by default and has no TLS; keep it loopback-only. The first account is a student. A Super Admin is created only when `PP_SUPER_ADMIN_EMAIL` and `PP_SUPER_ADMIN_PASSWORD` are set before first launch.

## Production deployment path

Production uses the separate FastAPI + SQLAlchemy backend and PostgreSQL. Use a supported Linux host with Python 3.11 or newer, PostgreSQL, and the backend requirements installed:

```sh
cd backend
pip install -r requirements.txt
```

Set `APP_ENV=production`, `DATABASE_URL=postgresql+psycopg://...`, a random `APP_SECRET_KEY` of at least 32 characters, `CORS_ORIGINS`, and deployment-time owner credentials. Never commit `.env` or real credentials. Start with:

```sh
uvicorn app.fastapi_app:app --host 0.0.0.0 --port 8000
```

The production API exposes OpenAPI docs at `/docs` unless disabled by deployment configuration.

## Hybrid status and known limits

The on-device SQLite API remains the verified development path. The production FastAPI app now includes a compatibility router for the current frontend's `/api` endpoints, backed by SQLAlchemy models and PostgreSQL configuration. The compatibility routes have been syntax-checked, but could not be run in this Android Python 3.14 environment because `pydantic-core` has no compatible wheel here. Production startup and PostgreSQL behavior therefore still need verification on a supported Linux host.

Document uploads, answer edits, PDF export, progress, subscriptions, admin operations, and sandbox payment verification have matching FastAPI routes. The current frontend has no live Razorpay Checkout flow, so paid checkout is disabled in production even if gateway credentials are configured. Provider accounts and live credentials remain owner-gated. A paid entitlement is never granted from a browser success message: sandbox signatures are checked server-side, and production Razorpay verification performs a server-side capture lookup.

Scanned PDF OCR requires Tesseract on the deployment host; if it is unavailable, the API reports that OCR is needed. PostgreSQL schema setup currently uses SQLAlchemy `create_all`; a versioned migration workflow, production object storage, deployment, and full production integration tests remain outstanding.

## Checks

```sh
cd backend && python -m pytest -q
cd frontend && pnpm typecheck && pnpm build
```
