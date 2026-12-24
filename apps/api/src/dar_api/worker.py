"""The worker process: `python -m dar_api.worker`.

It enqueues each agency's recurring jobs once a minute and runs whatever is due, any number of
workers side by side: claiming skips rows another worker holds.
"""

import asyncio
import contextlib
import logging
import signal
from datetime import UTC, datetime

from dar_api.core import observability
from dar_api.core.config import get_settings
from dar_api.modules.agent.models import AGENT_USER_ID
from dar_api.modules.agent.providers import Models, NotConfigured, current_models
from dar_api.modules.automation import leads, recovery, renewals, rent, viewings, watch
from dar_api.modules.automation.jobs import (
    Handler,
    JobRun,
    claim,
    run_job,
    schedule_all,
)
from dar_api.modules.automation.models import JobKind
from dar_api.modules.compliance.retention import run_retention
from dar_api.modules.conversations.transport import current_transport
from dar_api.modules.listings import calendar
from dar_api.modules.listings.destinations import current_adapters
from dar_api.modules.listings.publishing import sync_agency
from dar_api.modules.listings.storage import current_storage

log = logging.getLogger("dar.worker")


async def retention(run: JobRun) -> None:
    await run_retention(run.agency_id, run.now)


async def portal_sync(run: JobRun) -> None:
    await sync_agency(
        agency_id=run.agency_id,
        actor=AGENT_USER_ID,
        storage=current_storage(),
        adapters=current_adapters(),
    )


async def content_calendar(run: JobRun) -> None:
    await calendar.run_due(
        agency_id=run.agency_id,
        storage=current_storage(),
        adapters=current_adapters(),
        now=run.now,
    )


HANDLERS: dict[JobKind, Handler] = {
    JobKind.RETENTION: retention,
    JobKind.PORTAL_SYNC: portal_sync,
    JobKind.CONTENT_CALENDAR: content_calendar,
    JobKind.RESUME: recovery.resume,
    JobKind.RENT_REMINDERS: rent.rent_reminders,
    JobKind.VIEWING_REMINDERS: viewings.viewing_reminders,
    JobKind.UNCONFIRMED_VIEWINGS: viewings.unconfirmed_viewings,
    JobKind.LEASE_RENEWALS: renewals.lease_renewals,
    JobKind.LEAD_RECOVERY: leads.lead_recovery,
    JobKind.UNANSWERED: watch.unanswered_enquiries,
    JobKind.STALE_LISTINGS: watch.stale_listings,
}
BATCH = 10
IDLE_S = 2.0
SCHEDULE_EVERY_S = 60.0


def _models() -> Models | None:
    try:
        return current_models()
    except NotConfigured:
        return None  # reminders still go out; Derja text falls back to templates


async def main() -> None:
    settings = get_settings()
    observability.setup(settings.environment, settings.sentry_dsn)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        # Windows has no signal handlers on the loop; Ctrl+C still ends the process there.
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)
    transport, models = current_transport(), _models()
    next_schedule = 0.0
    log.info("worker started")
    while not stop.is_set():
        try:
            if loop.time() >= next_schedule:
                await schedule_all(datetime.now(UTC))
                next_schedule = loop.time() + SCHEDULE_EVERY_S
            claimed = await claim(BATCH)
            await asyncio.gather(
                *(
                    run_job(c, HANDLERS, transport=transport, models=models)
                    for c in claimed
                )
            )
        except Exception:
            # A database blip must not end the worker; the next pass retries.
            log.exception("worker pass failed")
            claimed = []
        if not claimed:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), IDLE_S)
    log.info("worker stopped")


if __name__ == "__main__":
    asyncio.run(main())
