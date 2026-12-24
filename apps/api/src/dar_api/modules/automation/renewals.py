"""Lease renewal: ask the tenant ahead of the end date, record the answer, act on it.

The tenant answers on WhatsApp; the agent records it as the customer fact `renewal_intent`, and
staff can record it the same way. Only an answer given after the question counts.
"""

import enum
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, ActionType
from dar_api.modules.audit.log import record
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.automation.leads import offer_upcoming
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.automation.outreach import deliver, tell_staff_if_undelivered
from dar_api.modules.automation.texts import availability_copy, day, renewal_question
from dar_api.modules.memory.models import Fact, SubjectKind
from dar_api.modules.properties.models import Property
from dar_api.modules.rentals.models import Lease, LeaseStatus, RenewalAnswer
from dar_api.modules.settings.router import settings_of, zone_of

# With no answer this long after asking, a person calls the tenant.
FOLLOW_UP = timedelta(days=7)
INTENT = "renewal_intent"


class Step(enum.StrEnum):
    WAIT = "wait"
    ASK = "ask"
    RENEW = "renew"
    LEAVING = "leaving"
    UNDECIDED = "undecided"
    SILENT = "silent"


def renewal_step(
    *,
    today: date,
    ends_on: date,
    lead_days: int,
    asked_on: date | None,
    answer: RenewalAnswer | None,
    heard: RenewalAnswer | None,
) -> Step:
    """Pure: what the renewal of one lease needs today. `answer` is the one already recorded;
    `heard` is what the tenant has said since the question."""
    if answer is not None:
        return Step.WAIT
    if asked_on is None:
        return Step.ASK if today >= ends_on - timedelta(days=lead_days) else Step.WAIT
    if heard is not None:
        return Step(heard.value)
    return Step.SILENT if today >= asked_on + FOLLOW_UP else Step.WAIT


def heard_from(
    value: object, said_at: datetime, asked_at: datetime | None
) -> RenewalAnswer | None:
    """Pure: the tenant's answer, if it is one and came after the question."""
    if asked_at is None or said_at < asked_at:
        return None
    try:
        return RenewalAnswer(str(value).lower())
    except ValueError:
        return None


async def lease_renewals(run: JobRun) -> None:
    agency = run.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        settings = await settings_of(s, agency)
        zone, lead_days = zone_of(settings), settings.renewal_lead_days
        today = run.now.astimezone(zone).date()
        rows = (
            await s.execute(
                select(Lease, Property)
                .join(
                    Property,
                    (Property.id == Lease.property_id) & (Property.agency_id == agency),
                )
                .where(
                    Lease.agency_id == agency,
                    Lease.status == LeaseStatus.ACTIVE,
                    Lease.renewal_answer.is_(None),
                    Lease.ends_on >= today,
                    Lease.ends_on <= today + timedelta(days=lead_days),
                )
            )
        ).all()
        intents = await _intents(s, agency, [lease.tenant_id for lease, _ in rows])
    for lease, prop in rows:
        said = intents.get(lease.tenant_id)
        step = renewal_step(
            today=today,
            ends_on=lease.ends_on,
            lead_days=lead_days,
            asked_on=lease.renewal_asked_at.astimezone(zone).date()
            if lease.renewal_asked_at
            else None,
            answer=lease.renewal_answer,
            heard=heard_from(said[0], said[1], lease.renewal_asked_at)
            if said
            else None,
        )
        await STEPS[step](run, lease, prop, today)


async def _intents(
    s: AsyncSession, agency_id: UUID, tenants: list[UUID]
) -> dict[UUID, tuple[object, datetime]]:
    rows = await s.execute(
        select(Fact.subject_id, Fact.value, Fact.valid_from).where(
            Fact.agency_id == agency_id,
            Fact.subject_kind == SubjectKind.CUSTOMER,
            Fact.subject_id.in_(tenants),
            Fact.predicate == INTENT,
            Fact.valid_to.is_(None),
        )
    )
    return {tenant: (value, said_at) for tenant, value, said_at in rows}


async def _wait(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    return None


async def _ask(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    key = f"renewal:{lease.id}:ask"
    link = f"/leases/{lease.id}"
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.RENEWAL,
            title=f"Renewal: {prop.reference} ends on {day(lease.ends_on)}",
            body="Dar is asking the tenant whether they renew and will record the answer.",
            key=f"renewal:{lease.id}:task",
            link=link,
            user_id=prop.agent_id,
        )
    delivery = await deliver(
        run,
        customer_id=lease.tenant_id,
        action=ActionType.RENEWAL_QUESTION,
        key=key,
        message=renewal_question(prop.reference, lease.ends_on),
        reason=f"the lease of {prop.reference} ends on {day(lease.ends_on)}",
    )
    await tell_staff_if_undelivered(
        run, delivery, key=key, what=f"renewal question for {prop.reference}", link=link
    )
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await _set(s, run.agency_id, lease.id, renewal_asked_at=run.now)


async def _renew(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await _set(s, run.agency_id, lease.id, renewal_answer=RenewalAnswer.RENEW)
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.RENEWAL,
            title=f"The tenant of {prop.reference} renews",
            body=f"The lease ends on {day(lease.ends_on)}. Agree the terms and renew it.",
            key=f"renewal:{lease.id}:renew",
            link=f"/leases/{lease.id}",
            user_id=prop.agent_id,
        )


async def _leaving(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    """Notice taken, the property marked as freeing up, its listing drafted and offered early."""
    free_on = lease.ends_on + timedelta(days=1)
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await _set(
            s,
            run.agency_id,
            lease.id,
            renewal_answer=RenewalAnswer.LEAVING,
            status=LeaseStatus.ENDING,
            notice_on=today,
        )
        current = await s.scalar(
            select(Property).where(
                Property.agency_id == run.agency_id, Property.id == prop.id
            )
        )
        assert current is not None  # the lease points at it
        current.available_on = free_on
        await s.flush()
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.AVAILABILITY_DRAFT,
            title=f"{prop.reference} frees up on {day(free_on)}",
            body="The tenant is leaving. A listing draft to check and publish:\n\n"
            + availability_copy(current, free_on),
            key=f"renewal:{lease.id}:leaving",
            link=f"/properties/{prop.id}",
            user_id=prop.agent_id,
        )
        await offer_upcoming(s, current)


async def _undecided(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    await _tell(run, lease, prop, "undecided", "has not decided yet")


async def _silent(run: JobRun, lease: Lease, prop: Property, today: date) -> None:
    await _tell(run, lease, prop, "silent", "has not answered the renewal question")


async def _tell(
    run: JobRun, lease: Lease, prop: Property, what: str, said: str
) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.RENEWAL,
            title=f"The tenant of {prop.reference} {said}",
            body=f"The lease ends on {day(lease.ends_on)}. A call may settle it.",
            key=f"renewal:{lease.id}:{what}",
            link=f"/leases/{lease.id}",
            user_id=prop.agent_id,
        )


async def _set(
    s: AsyncSession, agency_id: UUID, lease_id: UUID, **values: object
) -> None:
    lease = await s.scalar(
        select(Lease).where(Lease.agency_id == agency_id, Lease.id == lease_id)
    )
    assert lease is not None
    for field, value in values.items():
        setattr(lease, field, value)
    await s.flush()
    record(
        s,
        agency_id=agency_id,
        actor_id=AGENT_USER_ID,
        action="lease.renewal",
        entity_id=lease_id,
        changes={k: str(v) for k, v in values.items()},
    )


STEPS = {
    Step.WAIT: _wait,
    Step.ASK: _ask,
    Step.RENEW: _renew,
    Step.LEAVING: _leaving,
    Step.UNDECIDED: _undecided,
    Step.SILENT: _silent,
}
