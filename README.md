# Dar

An AI operating system for Tunisian real estate agencies (sales and rentals), under rules each agency controls.

- **Conversations**: one agent per agency answers customers on WhatsApp in their own language (Tunisian Derja, French, Arabic), drafts from what it remembers about each customer and checks its facts before sending. Anything the agency's approval policy holds waits in the dashboard's approvals queue.
- **Properties and listings**: the agency's listings, with copy and photos published to Tayara, Facebook and Instagram, and feeds for Mubawab and agency websites.
- **Viewings, rentals and sales**: viewings booked and reminded, leases, rent and renewals, sales and expenses, statements and usage reports.
- **Automation**: a worker sends rent and viewing reminders, chases unconfirmed viewings, runs renewals, recovers quiet leads and flags unanswered enquiries.
- **Compliance**: consent, opt-out, sanctions screening, retention and erasure, with an audit log of every change.

The full plan is in [docs/blueprint.pdf](docs/blueprint.pdf).

## Layout

- `apps/api`: Python, FastAPI, SQLAlchemy on PostgreSQL 18 (pgvector) with row-level security per agency.
- `apps/web`: Next.js agency dashboard (inbox, approvals, customers, properties, viewings, rentals, sales, reports, memory, team, settings) with Better Auth sign-in. `pnpm install`, copy `.env.example` to `.env`, `pnpm auth:migrate` once, then `pnpm dev` (port 5000).

## Deploy

Two images, four processes:

| Process | Image | Command |
| -- | -- | -- |
| migrate (each deploy, before the rest) | `apps/api` | `alembic upgrade head`; Better Auth's tables: `node scripts/migrate-auth.mts` from the web image's `build` stage |
| api | `apps/api` | default (uvicorn on `$PORT`, 8000) |
| worker | `apps/api` | `python -m dar_api.worker` (several may run side by side) |
| web | `apps/web` | default (Next standalone server on port 5000) |

Every variable is listed with a comment in `apps/api/.env.example` and `apps/web/.env.example`. In production the API needs at least `ENVIRONMENT=production`, `DATABASE_URL`, `AUTH_ISSUER`, `AUTH_AUDIENCE`, `AUTH_JWKS_URL`, `ALLOWED_ORIGINS`, `SEALING_KEY`, `GEMINI_API_KEY`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `PUBLIC_API_URL`, and `MEDIA_STORAGE=s3` with the `S3_*` and `MEDIA_PUBLIC_URL` values. Only the migrate step gets `MIGRATION_DATABASE_URL`. The web app needs `DATABASE_URL`, `BETTER_AUTH_SECRET` and `BETTER_AUTH_URL` at runtime, and `API_URL` at build time (the `/api` rewrite is fixed when the image is built).

Postgres roles:

- **Owner**: runs the migrations (`MIGRATION_DATABASE_URL`) and Better Auth, whose tables live in the `auth` schema.
- **dar_app**: the API and the worker connect as it (`DATABASE_URL`). The first migration creates it without a login, so give it one once: `ALTER ROLE dar_app LOGIN PASSWORD '...'`.
- **Row-level security** filters every agency-owned row by the transaction's agency, and is forced on the owner too, so a query that forgets its agency returns nothing.

WhatsApp webhook: point the Meta app at `https://<api host>/webhooks/whatsapp`, with `WHATSAPP_VERIFY_TOKEN` as its verify token.

Local full stack: copy both `.env.example` files to `.env`, then `docker compose up --build`. Compose starts Postgres with pgvector, creates `dar_app`, migrates, and serves the web app on http://localhost:5000 and the API on http://localhost:8000.
