# Dar

An AI operating system for Tunisian real estate agencies (sales and rentals), under rules each agency controls.

- **Conversations**: one agent per agency answers customers on WhatsApp in their own language (Tunisian Derja, French, Arabic), drafts from what it remembers about each customer and checks its facts before sending. Anything the agency's approval policy holds waits in the dashboard's approvals queue.
- **Properties and listings**: the agency's listings, with copy and photos published to Tayara, Facebook and Instagram, and feeds for Mubawab and agency websites.
- **Viewings, rentals and sales**: viewings booked and reminded, leases, rent and renewals, sales and expenses, statements and usage reports.
- **Automation**: a worker sends rent and viewing reminders, chases unconfirmed viewings, runs renewals, recovers quiet leads and flags unanswered enquiries.
- **Compliance**: consent, opt-out, sanctions screening, retention and erasure, with an audit log of every change.

The full plan is in [docs/blueprint.pdf](docs/blueprint.pdf).

## How it works

- **One send guard.** Every WhatsApp message leaves through `conversations/guard.py`: the 24-hour window, approved templates outside it, idempotency keys, marketing consent, the AI disclosure on the agent's first message, and real sends only in production.
- **Agencies cannot see each other.** Every agency-owned table has Postgres row-level security, forced on the owner too. Each request runs in one transaction that sets its user and agency; the few cross-agency lookups (the webhook's channel, the job queue, erasure) are narrow `SECURITY DEFINER` functions.
- **Memory.** Facts about each customer are bi-temporal (when true, when learned), documents are versioned markdown, and recall is hybrid: pgvector `halfvec` HNSW plus full text over the raw words and an Arabizi-normalised copy, fused by reciprocal rank. Context is assembled in a cache-friendly order.
- **Models.** A cheap Gemini model does the work: drafting, extraction, voice-note transcription and image descriptions. OpenAI writes only the final text for customers who write in Tunisian Derja, the one job where it is clearly better. A deterministic fact checker makes sure every price, date and reference survives the Derja step, and every call is recorded with its tokens and cost.
- **Policy.** Each action the agent can take is set by the agency to act, ask a person first, or hand over; held drafts wait in the approvals queue.
- **Evals.** `apps/api/evals` holds a 40-message Derja gold set, used to choose the cheapest OpenAI tier that is good enough, and 16 agent scenarios covering routing, language mirroring and not inventing facts. They run on demand, never in CI.

## Develop

```sh
cd apps/api && uv sync && uv run alembic upgrade head && uv run uvicorn dar_api.main:app --reload
cd apps/web && pnpm install && pnpm auth:migrate && pnpm dev
```

Tests: `uv run pytest` in `apps/api` (set `RUN_DB_TESTS=1` with a database for the integration tests) and `pnpm test` in `apps/web`. Evals: `uv run python -m evals.derja --models <a,b> --judge <model>` and `uv run python -m evals.agent --judge <model>`.

## Layout

- `apps/api`: Python, FastAPI, SQLAlchemy on PostgreSQL 18 (pgvector) with row-level security per agency.
- `apps/web`: Next.js agency dashboard (today, inbox, approvals, customers, properties and listings, viewings, rentals, sales, reports, memory, compliance, team, settings) with Better Auth sign-in, on port 5000.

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

Hosting: the web app on Vercel (`apps/web/vercel.json`, project root `apps/web`; its build runs Better Auth's migration first), the API and the worker on Render from `render.yaml` (Frankfurt, closest to Tunis; the API's pre-deploy step runs `alembic upgrade head`), Postgres on Neon (Frankfurt). The app connects through Neon's pooled host, which is safe because the engine keeps no statement cache; migrations use the direct host (the URL without `-pooler`). Photos go to Cloudflare R2 (`MEDIA_STORAGE=s3`).

WhatsApp webhook: point the Meta app at `https://<api host>/webhooks/whatsapp`, with `WHATSAPP_VERIFY_TOKEN` as its verify token.

Local full stack: copy both `.env.example` files to `.env`, then `docker compose up --build`. Compose starts Postgres with pgvector, creates `dar_app`, migrates, and serves the web app on http://localhost:5000 and the API on http://localhost:8000.

## Licence

MIT, see [LICENSE](LICENSE).
