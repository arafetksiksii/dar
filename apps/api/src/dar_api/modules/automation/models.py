"""Background work and what it tells staff: the job queue and the staff notifications."""

import enum
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)


class JobKind(enum.StrEnum):
    RESUME = "resume"  # stuck agent turns and inbound events left unapplied
    RENT_REMINDERS = "rent_reminders"
    VIEWING_REMINDERS = "viewing_reminders"
    UNCONFIRMED_VIEWINGS = "unconfirmed_viewings"
    LEASE_RENEWALS = "lease_renewals"
    LEAD_RECOVERY = "lead_recovery"  # one property became available or cheaper
    UNANSWERED = "unanswered"
    STALE_LISTINGS = "stale_listings"
    RETENTION = "retention"  # leads past the agency's period are erased
    PORTAL_SYNC = "portal_sync"
    CONTENT_CALENDAR = "content_calendar"  # scheduled posts whose time came


class JobStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"  # out of attempts; a person reads last_error


class Job(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """One unit of background work for one agency, claimed by exactly one worker at a time."""

    __tablename__ = "jobs"
    __table_args__ = (
        # Enqueueing the same work twice (a scheduler tick, a retried request) adds nothing.
        UniqueConstraint("agency_id", "idempotency_key"),
        # Leads with run_at, not agency_id: the claim reads across agencies.
        Index(
            "ix_jobs_due",
            "run_at",
            postgresql_where=text("status IN ('pending', 'running')"),
        ),
    )

    kind: Mapped[JobKind] = mapped_column(pg_enum(JobKind, "job_kind"))
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    status: Mapped[JobStatus] = mapped_column(
        pg_enum(JobStatus, "job_status"), server_default=JobStatus.PENDING
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    # A running job whose worker died is claimable again once this passes.
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(200))


class NotificationKind(enum.StrEnum):
    RENT_OVERDUE = "rent_overdue"
    VIEWING_UNCONFIRMED = "viewing_unconfirmed"
    RENEWAL = "renewal"  # the renewal task: ask, then act on the tenant's answer
    AVAILABILITY_DRAFT = "availability_draft"
    LEAD_MATCHES = "lead_matches"
    UNANSWERED = "unanswered"
    STALE_LISTING = "stale_listing"
    UNDELIVERED = "undelivered"  # a customer message Dar could not send
    VOICE_NOTE = "voice_note"  # a voice note Dar could not transcribe
    IMAGE = "image"  # an image Dar could not describe


class Notification(Base, IdMixin, AgencyOwned, CreatedMixin):
    """What Dar tells staff instead of emailing them. No user means every member sees it."""

    __tablename__ = "notifications"
    __table_args__ = (
        # The same alert from a retried or repeated job lands once.
        UniqueConstraint("agency_id", "key"),
        Index("ix_notifications_agency_inbox", "agency_id", "read_at", "created_at"),
    )

    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    # A dashboard path ("/leases/<id>"), so the alert carries its action.
    link: Mapped[str | None] = mapped_column(Text)
    key: Mapped[str | None] = mapped_column(String(200))
    # ponytail: one read mark for a team notification; per-member marks if teams ask for them.
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
