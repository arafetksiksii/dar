"""Rent reminders before the due date, overdue notices after it, and an alert to staff when late."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, ActionType
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.automation.outreach import deliver, tell_staff_if_undelivered
from dar_api.modules.automation.texts import rent_overdue, rent_reminder, tnd
from dar_api.modules.properties.models import Property
from dar_api.modules.rentals.models import Lease, LeaseStatus, Payment, RentDue
from dar_api.modules.settings.router import settings_of, zone_of

# A worker that was down catches up on a missed stage for this long, then lets it go: a notice
# about a line years old is noise.
CATCH_UP = timedelta(days=7)
LIVE = (LeaseStatus.ACTIVE, LeaseStatus.ENDING)


@dataclass(frozen=True)
class RentNotice:
    stage: str  # "before", or "late<n>" for the notice n days after the due date
    days_late: int


def rent_notice(
    due_on: date, today: date, days_before: int, overdue_days: list[int]
) -> RentNotice | None:
    """Pure: the latest stage an unpaid line has reached, or None before the first or long after
    the last. Sending only the latest means a missed day never sends two notices at once."""
    stages = [(due_on - timedelta(days=days_before), RentNotice("before", 0))]
    stages += [
        (due_on + timedelta(days=n), RentNotice(f"late{n}", n))
        for n in sorted(set(overdue_days))
    ]
    reached = [notice for on, notice in stages if on <= today]
    if not reached or today > stages[-1][0] + CATCH_UP:
        return None
    return reached[-1]


@dataclass(frozen=True)
class _Line:
    due: RentDue
    tenant_id: UUID
    reference: str
    outstanding: Decimal


async def rent_reminders(run: JobRun) -> None:
    today, days_before, overdue = await _today_and_rules(run)
    for line in await _unpaid(run, today, days_before, max(overdue, default=0)):
        notice = rent_notice(line.due.due_on, today, days_before, overdue)
        if notice is not None:
            await _send_notice(run, line, notice)


async def _today_and_rules(run: JobRun) -> tuple[date, int, list[int]]:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        settings = await settings_of(s, run.agency_id)
    today = run.now.astimezone(zone_of(settings)).date()
    return today, settings.rent_reminder_days_before, list(settings.rent_overdue_days)


async def _unpaid(
    run: JobRun, today: date, days_before: int, last_late: int
) -> list[_Line]:
    agency = run.agency_id
    paid = func.coalesce(func.sum(Payment.amount), 0)
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        rows = await s.execute(
            select(RentDue, Lease.tenant_id, Property.reference, paid)
            .join(Lease, (Lease.id == RentDue.lease_id) & (Lease.agency_id == agency))
            .join(
                Property,
                (Property.id == Lease.property_id) & (Property.agency_id == agency),
            )
            .outerjoin(
                Payment,
                (Payment.rent_due_id == RentDue.id) & (Payment.agency_id == agency),
            )
            .where(
                RentDue.agency_id == agency,
                Lease.status.in_(LIVE),
                RentDue.due_on <= today + timedelta(days=days_before),
                RentDue.due_on >= today - timedelta(days=last_late) - CATCH_UP,
            )
            .group_by(RentDue.id, Lease.tenant_id, Property.reference)
            .having(paid < RentDue.amount)
        )
        return [_Line(due, t, ref, due.amount - total) for due, t, ref, total in rows]


async def _send_notice(run: JobRun, line: _Line, notice: RentNotice) -> None:
    key = f"rent:{line.due.id}:{notice.stage}"
    late = notice.days_late > 0
    message = (
        rent_overdue(line.outstanding, line.reference, line.due.due_on)
        if late
        else rent_reminder(line.outstanding, line.reference, line.due.due_on)
    )
    delivery = await deliver(
        run,
        customer_id=line.tenant_id,
        action=ActionType.REMINDER,
        key=key,
        message=message,
        reason=f"rent {notice.stage} for {line.reference}",
    )
    link = f"/leases/{line.due.lease_id}"
    if late:
        async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
            await notify(
                s,
                run.agency_id,
                kind=NotificationKind.RENT_OVERDUE,
                title=f"Rent overdue: {line.reference}",
                body=f"{tnd(line.outstanding)} TND due on {line.due.due_on:%d/%m/%Y} is "
                f"{notice.days_late} days late. The tenant was reminded ({delivery.outcome}).",
                key=key,
                link=link,
            )
    await tell_staff_if_undelivered(
        run, delivery, key=key, what=f"rent notice for {line.reference}", link=link
    )
