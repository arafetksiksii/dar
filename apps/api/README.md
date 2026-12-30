# Dar API

FastAPI on PostgreSQL 18. Every agency-owned table has row-level security; the app connects as `dar_app`, migrations run as the owner.

```sh
uv sync
uv run alembic upgrade head
uv run uvicorn dar_api.main:app --reload
```

## Worker

```sh
uv run python -m dar_api.worker
```

The worker runs the `jobs` queue: it claims due jobs across agencies through `claim_jobs()` (ids only), runs each inside its agency's scope, retries a failure with backoff (5 attempts) and enqueues each agency's recurring work every minute. Several workers may run at once.

| Job | When | Does |
| -- | -- | -- |
| `resume` | every 5 min | re-applies stored inbound events and finishes agent turns a crash left behind |
| `unanswered` | every 15 min | alerts staff to enquiries waiting past `unanswered_minutes` |
| `unconfirmed_viewings` | hourly | alerts the viewing's agent to visits unconfirmed within `viewing_confirm_hours` |
| `rent_reminders` | daily, 09:00 local | reminds tenants `rent_reminder_days_before` the due date, chases on each of `rent_overdue_days`, alerts staff |
| `viewing_reminders` | daily, 09:00 local | reminds tomorrow's visitors, asking those not yet confirmed to confirm |
| `lease_renewals` | daily, 09:00 local | asks the tenant `renewal_lead_days` before the end; on "leaving", gives notice, dates the property's availability, drafts its listing and offers it early |
| `stale_listings` | daily, 09:00 local | alerts staff to listings with no viewing after `stale_listing_days` |
| `lead_recovery` | when a property frees up or gets cheaper | offers it to the `lead_recovery_limit` best-fitting past enquirers who consented to marketing |
| `retention` | daily, 09:00 local | deletes or anonymises what has passed its retention period |
| `portal_sync` | hourly | reads each publication's status back from the portals and withdraws let or sold listings |
| `content_calendar` | every 5 min | posts the approved listing copy that is due |

Each workflow has an agency switch in `/settings` (`auto_*`, on by default). Messages to customers go through the send guard and the agency's policy levels (`reminder`, `renewal_question`, `lead_recovery`); outside the 24-hour window they go as the approved templates `rent_reminder`, `rent_overdue`, `viewing_confirm`, `viewing_reminder`, `renewal_question` and `new_listing`, which must be registered at Meta in French, English and Arabic. Staff hear through `/notifications`, never by email.
