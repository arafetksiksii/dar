"""The job queue: enqueue once per key, claim across agencies through one narrow function, retry
with backoff, and run every job inside its own agency's scoped session.

A job may run twice (a worker dies after the side effect, before marking it done), so every side
effect a handler performs is keyed: the send guard's idempotency key, a notification's key.
"""

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID
from dar_api.modules.agent.providers import Models
from dar_api.modules.automation.models import Job, JobKind, JobStatus
from dar_api.modules.conversations.transport import Transport
from dar_api.modules.settings.models import AgencySettings
from dar_api.modules.settings.router import settings_of, zone_of

log = logging.getLogger("dar.jobs")

MAX_ATTEMPTS = 5
BACKOFF_BASE = timedelta(seconds=30)
BACKOFF_CAP = timedelta(hours=1)
# Longer than any handler runs; a job still running past it is taken to have lost its worker.
LEASE = timedelta(minutes=10)
# Daily work runs at this local hour, when a customer reading a reminder is awake.
DAILY_HOUR = 9

# None: daily at DAILY_HOUR in the agency's zone. Lead recovery is not here: a property change
# enqueues it.
RECURRING: dict[JobKind, timedelta | None] = {
    JobKind.RESUME: timedelta(minutes=5),
    JobKind.UNANSWERED: timedelta(minutes=15),
    JobKind.UNCONFIRMED_VIEWINGS: timedelta(hours=1),
    # Portals show a sold or changed listing for at most this long.
    JobKind.PORTAL_SYNC: timedelta(hours=1),
    # A scheduled post goes out at most this late; staff scheduled it, so it has no switch.
    JobKind.CONTENT_CALENDAR: timedelta(minutes=5),
    JobKind.RENT_REMINDERS: None,
    JobKind.VIEWING_REMINDERS: None,
    JobKind.LEASE_RENEWALS: None,
    JobKind.STALE_LISTINGS: None,
    # A legal duty (Law 2004-63), so it has no switch.
    JobKind.RETENTION: None,
}

# The agency's switch for each workflow; resuming stuck work has none, it only finishes what began.
SWITCHES: dict[JobKind, str] = {
    JobKind.RENT_REMINDERS: "auto_rent_reminders",
    JobKind.VIEWING_REMINDERS: "auto_viewing_reminders",
    JobKind.UNCONFIRMED_VIEWINGS: "auto_viewing_reminders",
    JobKind.LEASE_RENEWALS: "auto_renewals",
    JobKind.LEAD_RECOVERY: "auto_lead_recovery",
    JobKind.UNANSWERED: "auto_unanswered_alerts",
    JobKind.STALE_LISTINGS: "auto_stale_listings",
}


@dataclass(frozen=True)
class JobRun:
    """What a handler gets: whose job, its payload, and the clock and doors to the outside."""

    agency_id: UUID
    job_id: UUID
    payload: dict[str, Any]
    now: datetime
    transport: Transport
    models: (
        Models | None
    )  # None without model keys: Derja text falls back to a template


Handler = Callable[[JobRun], Awaitable[None]]


@dataclass(frozen=True)
class Claimed:
    job_id: UUID
    agency_id: UUID


def retry_at(attempts: int, now: datetime) -> datetime | None:
    """Pure: when a failed job runs again (doubling from 30 s, capped at an hour), or None to give up."""
    if attempts >= MAX_ATTEMPTS:
        return None
    return now + min(BACKOFF_BASE * 2 ** max(attempts - 1, 0), BACKOFF_CAP)


def slot(
    kind: JobKind, every: timedelta | None, now: datetime, zone: ZoneInfo
) -> tuple[str, datetime]:
    """Pure: the key and start time of the current run of a recurring job.

    The key names the period, so every scheduler tick within it enqueues the same row.
    """
    if every is not None:
        bucket = int(now.timestamp() // every.total_seconds())
        return f"{kind}:{bucket}", now
    local = now.astimezone(zone)
    starts = datetime.combine(local.date(), time(DAILY_HOUR), zone)
    return f"{kind}:{local.date().isoformat()}", max(now, starts)


def switched_on(settings: AgencySettings, kind: JobKind) -> bool:
    switch = SWITCHES.get(kind)
    return switch is None or bool(getattr(settings, switch))


async def enqueue(
    session: AsyncSession,
    agency_id: UUID,
    kind: JobKind,
    key: str,
    *,
    run_at: datetime | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Adds the job to the caller's transaction, once per key, so it commits with the change."""
    values: dict[str, Any] = {
        "agency_id": agency_id,
        "kind": kind,
        "idempotency_key": key,
        "payload": payload or {},
    }
    if run_at is not None:
        values["run_at"] = run_at
    await session.execute(
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(constraint="uq_jobs_agency_id_idempotency_key")
    )


async def claim(how_many: int) -> list[Claimed]:
    """Due jobs of any agency, marked running for this worker (see claim_jobs in the migration)."""
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=None) as session:
        rows = await session.execute(
            text("SELECT job_id, job_agency FROM claim_jobs(:n, :lease)"),
            {"n": how_many, "lease": int(LEASE.total_seconds())},
        )
        return [Claimed(job_id, agency_id) for job_id, agency_id in rows]


async def schedule(agency_id: UUID, now: datetime) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as session:
        settings = await settings_of(session, agency_id)
        zone = zone_of(settings)
        for kind, every in RECURRING.items():
            if switched_on(settings, kind):
                key, run_at = slot(kind, every, now, zone)
                await enqueue(session, agency_id, kind, key, run_at=run_at)


async def schedule_all(now: datetime) -> None:
    # ponytail: one transaction per agency per minute; batch it if agencies reach the thousands.
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=None) as session:
        agency_ids = list(await session.scalars(select(func.agency_ids())))
    for agency_id in agency_ids:
        await schedule(agency_id, now)


async def run_job(
    claimed: Claimed,
    handlers: Mapping[JobKind, Handler],
    *,
    transport: Transport,
    models: Models | None,
) -> JobStatus | None:
    """Runs one claimed job and records how it went; None when it was not ours to run."""
    agency_id = claimed.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as session:
        job = await session.scalar(
            select(Job).where(Job.agency_id == agency_id, Job.id == claimed.job_id)
        )
        on = job is not None and switched_on(
            await settings_of(session, agency_id), job.kind
        )
    if job is None or job.status is not JobStatus.RUNNING:
        return None
    error = None
    if on:
        run = JobRun(
            agency_id, job.id, job.payload, datetime.now(UTC), transport, models
        )
        try:
            await handlers[job.kind](run)
        except Exception as failure:
            # Kept on the job for the retry and for a person reading failed jobs.
            log.exception("job %s (%s) failed", job.id, job.kind)
            error = f"{type(failure).__name__}: {failure}"
    return await finish(agency_id, job.id, job.attempts, error=error)


async def finish(
    agency_id: UUID, job_id: UUID, attempts: int, *, error: str | None
) -> JobStatus:
    now = datetime.now(UTC)
    again = retry_at(attempts, now) if error else None
    if error is None:
        values: dict[str, Any] = {"status": JobStatus.DONE, "last_error": None}
    elif again is None:
        values = {"status": JobStatus.FAILED, "last_error": error[:2000]}
    else:
        values = {
            "status": JobStatus.PENDING,
            "run_at": again,
            "last_error": error[:2000],
        }
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as session:
        # Only the claim that ran it may settle it: a worker that lost its lease changes nothing.
        await session.execute(
            update(Job)
            .where(
                Job.agency_id == agency_id,
                Job.id == job_id,
                Job.attempts == attempts,
                Job.status == JobStatus.RUNNING,
            )
            .values(locked_until=None, **values)
        )
    return values["status"]  # type: ignore[no-any-return]
