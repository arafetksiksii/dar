from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.agencies.models import Member
from dar_api.modules.customers.models import Customer
from dar_api.modules.memory.facts import (
    Author,
    Proposal,
    Source,
    Subject,
    facts_of,
    record_fact,
)
from dar_api.modules.memory.models import AuthorKind, SubjectKind
from dar_api.modules.properties.models import Property
from dar_api.modules.settings.router import settings_of, zone_of
from dar_api.modules.viewings import rules
from dar_api.modules.viewings.models import Viewing, ViewingOutcome, ViewingStatus

router = APIRouter(prefix="/viewings", tags=["viewings"])

Feature = Annotated[str, Field(min_length=1, max_length=60)]


class Times(BaseModel):
    starts_at: datetime
    ends_at: datetime
    # Weekend or evening visits happen; the agent's hours are a guard, not a wall.
    outside_hours: bool = False

    @model_validator(mode="after")
    def ordered(self) -> "Times":
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("times need a time zone offset")
        if self.ends_at <= self.starts_at:
            raise ValueError("a viewing must end after it starts")
        return self


class NewViewing(Times):
    property_id: UUID
    customer_id: UUID
    agent_id: str


class Feedback(BaseModel):
    outcome: ViewingOutcome
    feedback: str | None = Field(default=None, max_length=5_000)
    # What put the customer off ("lift", "parking"), remembered for the next matches.
    rejected_features: list[Feature] = Field(default_factory=list, max_length=20)


class ViewingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    customer_id: UUID
    agent_id: str
    starts_at: datetime
    ends_at: datetime
    status: ViewingStatus
    outcome: ViewingOutcome | None
    feedback: str | None
    created_at: datetime
    updated_at: datetime


async def _check_agent(acting: Acting, agent_id: str) -> None:
    is_member = await acting.session.scalar(
        select(Member.user_id).where(
            Member.agency_id == acting.agency_id, Member.user_id == agent_id
        )
    )
    if is_member is None:
        raise HTTPException(404, "No such agent.")


async def _check_hours(acting: Acting, agent_id: str, times: Times) -> None:
    if times.outside_hours:
        return
    settings = await settings_of(acting.session, acting.agency_id)
    week = rules.week_of(settings.working_hours, agent_id)
    if not rules.within_hours(
        week, zone_of(settings), (times.starts_at, times.ends_at)
    ):
        raise HTTPException(
            422,
            "This is outside the agent's working hours; send outside_hours to book it.",
        )


async def _save(acting: Acting) -> None:
    try:
        await acting.session.flush()
    except IntegrityError as error:
        if "no_double_booking" in str(error.orig):
            raise HTTPException(
                409, "The agent already has a viewing at this time."
            ) from error
        raise


def _day_bounds(day: date, zone: Any) -> tuple[datetime, datetime]:
    return (
        datetime.combine(day, time(), zone),
        datetime.combine(day + timedelta(days=1), time(), zone),
    )


@router.post("", status_code=201)
async def book_viewing(body: NewViewing, acting: ActingFor) -> ViewingOut:
    await owned(
        acting.session, Property, body.property_id, acting.agency_id, "property"
    )
    await owned(
        acting.session, Customer, body.customer_id, acting.agency_id, "customer"
    )
    await _check_agent(acting, body.agent_id)
    await _check_hours(acting, body.agent_id, body)
    viewing = Viewing(
        agency_id=acting.agency_id,
        **body.model_dump(exclude={"outside_hours"}),
    )
    acting.session.add(viewing)
    await _save(acting)
    await acting.session.refresh(viewing)
    acting.audit("viewing.booked", viewing.id, body.model_dump(mode="json"))
    return ViewingOut.model_validate(viewing)


@router.get("")
async def list_viewings(
    acting: ActingFor,
    day: date | None = None,
    agent_id: str | None = None,
    property_id: UUID | None = None,
    customer_id: UUID | None = None,
    status: ViewingStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ViewingOut]:
    """`day` is a calendar day in the agency's time zone."""
    query = select(Viewing).where(Viewing.agency_id == acting.agency_id)
    if day:
        settings = await settings_of(acting.session, acting.agency_id)
        start, end = _day_bounds(day, zone_of(settings))
        query = query.where(Viewing.starts_at >= start, Viewing.starts_at < end)
    if agent_id:
        query = query.where(Viewing.agent_id == agent_id)
    if property_id:
        query = query.where(Viewing.property_id == property_id)
    if customer_id:
        query = query.where(Viewing.customer_id == customer_id)
    if status:
        query = query.where(Viewing.status == status)
    rows = await acting.session.scalars(query.order_by(Viewing.starts_at).limit(limit))
    return [ViewingOut.model_validate(v) for v in rows]


@router.get("/slots")
async def free_slots(
    acting: ActingFor,
    agent_id: str,
    day: date,
    minutes: Annotated[int, Query(ge=15, le=240)] = 45,
) -> list[datetime]:
    """Where the agent can still take a viewing that day, inside their working hours."""
    await _check_agent(acting, agent_id)
    settings = await settings_of(acting.session, acting.agency_id)
    zone = zone_of(settings)
    week = rules.week_of(settings.working_hours, agent_id)
    start, end = _day_bounds(day, zone)
    windows = rules.windows_on(week, day, zone) if week else [(start, end)]
    busy = await acting.session.execute(
        select(Viewing.starts_at, Viewing.ends_at).where(
            Viewing.agency_id == acting.agency_id,
            Viewing.agent_id == agent_id,
            Viewing.status.in_(rules.HOLDS_TIME),
            Viewing.starts_at < end,
            Viewing.ends_at > start,
        )
    )
    length = timedelta(minutes=minutes)
    return rules.free_slots(
        windows, [(s, e) for s, e in busy], length, timedelta(minutes=15)
    )


@router.get("/{viewing_id}")
async def get_viewing(viewing_id: UUID, acting: ActingFor) -> ViewingOut:
    return ViewingOut.model_validate(
        await owned(acting.session, Viewing, viewing_id, acting.agency_id, "viewing")
    )


@router.post("/{viewing_id}/reschedule")
async def reschedule_viewing(
    viewing_id: UUID, body: Times, acting: ActingFor
) -> ViewingOut:
    viewing = await owned(
        acting.session, Viewing, viewing_id, acting.agency_id, "viewing"
    )
    if viewing.status not in (ViewingStatus.SCHEDULED, ViewingStatus.CONFIRMED):
        raise HTTPException(409, f"A {viewing.status} viewing cannot be moved.")
    await _check_hours(acting, viewing.agent_id, body)
    before = {"starts_at": viewing.starts_at.isoformat()}
    viewing.starts_at, viewing.ends_at = body.starts_at, body.ends_at
    # A new time needs the customer's confirmation again.
    viewing.status = ViewingStatus.SCHEDULED
    await _save(acting)
    await acting.session.refresh(viewing)
    acting.audit(
        "viewing.rescheduled", viewing.id, {**before, **body.model_dump(mode="json")}
    )
    return ViewingOut.model_validate(viewing)


async def _move(acting: Acting, viewing_id: UUID, to: ViewingStatus) -> ViewingOut:
    viewing = await owned(
        acting.session, Viewing, viewing_id, acting.agency_id, "viewing"
    )
    if not rules.can_move(viewing.status, to):
        raise HTTPException(409, f"A {viewing.status} viewing cannot become {to}.")
    viewing.status = to
    await acting.session.flush()
    await acting.session.refresh(viewing)
    acting.audit(f"viewing.{to}", viewing.id, {"status": to})
    return ViewingOut.model_validate(viewing)


@router.post("/{viewing_id}/confirm")
async def confirm_viewing(viewing_id: UUID, acting: ActingFor) -> ViewingOut:
    return await _move(acting, viewing_id, ViewingStatus.CONFIRMED)


@router.post("/{viewing_id}/cancel")
async def cancel_viewing(viewing_id: UUID, acting: ActingFor) -> ViewingOut:
    return await _move(acting, viewing_id, ViewingStatus.CANCELLED)


@router.post("/{viewing_id}/no-show")
async def no_show(viewing_id: UUID, acting: ActingFor) -> ViewingOut:
    return await _move(acting, viewing_id, ViewingStatus.NO_SHOW)


@router.post("/{viewing_id}/feedback")
async def record_feedback(
    viewing_id: UUID, body: Feedback, acting: ActingFor
) -> ViewingOut:
    """Closes the visit and teaches memory what the customer thought of the property."""
    viewing = await owned(
        acting.session, Viewing, viewing_id, acting.agency_id, "viewing"
    )
    if viewing.status != ViewingStatus.DONE and not rules.can_move(
        viewing.status, ViewingStatus.DONE
    ):
        raise HTTPException(409, f"A {viewing.status} viewing has no feedback.")
    viewing.status = ViewingStatus.DONE
    viewing.outcome, viewing.feedback = body.outcome, body.feedback
    prop = await owned(
        acting.session, Property, viewing.property_id, acting.agency_id, "property"
    )
    await _remember(acting, viewing, prop.reference, body)
    await acting.session.flush()
    await acting.session.refresh(viewing)
    acting.audit("viewing.feedback", viewing.id, body.model_dump(mode="json"))
    return ViewingOut.model_validate(viewing)


async def _remember(
    acting: Acting, viewing: Viewing, reference: str, body: Feedback
) -> None:
    source = Source("viewing", viewing.id)
    author = Author(AuthorKind.MEMBER, acting.user_id)
    customer = Subject(SubjectKind.CUSTOMER, viewing.customer_id)
    liked = body.outcome in (ViewingOutcome.INTERESTED, ViewingOutcome.OFFER)
    predicate = "liked_properties" if liked else "rejected_properties"
    for name, items in (
        (predicate, [reference]),
        ("rejects_features", body.rejected_features),
    ):
        if items:
            await _add_to_list(acting, customer, name, items, source, author)
    await record_fact(
        acting.session,
        acting.agency_id,
        Subject(SubjectKind.PROPERTY, viewing.property_id),
        "last_viewing_feedback",
        Proposal(
            {
                "viewing_id": str(viewing.id),
                "customer_id": str(viewing.customer_id),
                "outcome": body.outcome,
                "feedback": body.feedback,
                "rejected_features": body.rejected_features,
            },
            1.0,
            datetime.now(UTC),
            pinned=True,
        ),
        source=source,
        author=author,
    )


async def _add_to_list(
    acting: Acting,
    subject: Subject,
    predicate: str,
    items: list[str],
    source: Source,
    author: Author,
) -> None:
    """List facts grow: a new value is the old list plus the new items, so nothing is lost."""
    current = await _current_value(acting.session, acting.agency_id, subject, predicate)
    old = current if isinstance(current, list) else []
    await record_fact(
        acting.session,
        acting.agency_id,
        subject,
        predicate,
        Proposal(sorted({*map(str, old), *items}), 1.0, datetime.now(UTC), pinned=True),
        source=source,
        author=author,
    )


async def _current_value(
    session: AsyncSession, agency_id: UUID, subject: Subject, predicate: str
) -> Any:
    for fact in await facts_of(session, agency_id, subject):
        if fact.predicate == predicate:
            return fact.value
    return None
