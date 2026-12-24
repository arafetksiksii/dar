"""Lead recovery: when a property frees up or gets cheaper, offer it to past enquirers it fits.

Matching reads what each customer has told us (their current facts). A hard constraint missed
rules a customer out; a preference met ranks them higher. Every match says why.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, ActionType
from dar_api.modules.automation.jobs import JobRun, enqueue
from dar_api.modules.automation.models import JobKind, NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.automation.outreach import deliver
from dar_api.modules.automation.texts import new_listing, tnd
from dar_api.modules.customers.models import Customer
from dar_api.modules.memory.models import Fact, SubjectKind
from dar_api.modules.memory.normalise import normalise
from dar_api.modules.properties.models import (
    Deal,
    Property,
    PropertyKind,
    PropertyStatus,
)
from dar_api.modules.rentals.models import Lease, LeaseStatus
from dar_api.modules.settings.router import settings_of

MATCHED_ON = (
    "deal",
    "budget_max",
    "rooms_min",
    "wants_city",
    "wants_area",
    "property_kind",
)
# A price this far under the budget is worth saying: the customer has room to negotiate less.
ROOMY = Decimal("0.9")


@dataclass(frozen=True)
class Listed:
    status: PropertyStatus
    price: Decimal


def recovery_reason(before: Listed | None, after: Listed) -> str | None:
    """Pure: why a change is worth offering to past enquirers, or None when it is not."""
    if after.status is not PropertyStatus.AVAILABLE:
        return None
    if before is None or before.status is not PropertyStatus.AVAILABLE:
        return "available"
    return "price_drop" if after.price < before.price else None


async def offer_if_new(
    session: AsyncSession, prop: Property, *, before: Listed | None
) -> None:
    """Enqueues lead recovery in the caller's transaction, so it exists only if the change does."""
    reason = recovery_reason(before, Listed(prop.status, prop.price))
    if reason is not None:
        await _enqueue(session, prop, reason)


async def offer_upcoming(session: AsyncSession, prop: Property) -> None:
    """A let property whose tenant is leaving can be offered before it frees up."""
    await _enqueue(session, prop, "upcoming")


async def _enqueue(session: AsyncSession, prop: Property, reason: str) -> None:
    today = datetime.now(UTC).date().isoformat()
    await enqueue(
        session,
        prop.agency_id,
        JobKind.LEAD_RECOVERY,
        f"lead:{prop.id}:{reason}:{tnd(prop.price)}:{today}",
        payload={"property_id": str(prop.id), "reason": reason},
    )


@dataclass(frozen=True)
class Offer:
    deal: Deal
    kind: PropertyKind
    price: Decimal
    city: str
    area: str | None
    rooms: int | None


@dataclass(frozen=True)
class Match:
    customer_id: UUID
    score: int
    reasons: list[str]


def _money(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value).replace(" ", "").replace(",", "."))
    except InvalidOperation:
        return None


def _count(value: Any) -> int | None:
    money = _money(value)
    return int(money) if money is not None else None


def same_place(wanted: Any, actual: str | None) -> bool:
    """ "marsa" finds "La Marsa", and an Arabizi spelling finds its usual one."""
    if not isinstance(wanted, str) or not actual:
        return False
    a, b = normalise(wanted), normalise(actual)
    return bool(a and b) and (a in b or b in a)


def _hard(offer: Offer, facts: Mapping[str, Any]) -> list[str] | None:
    """The hard constraints the customer stated, explained; None as soon as one is missed."""
    met: list[str] = []
    if (deal := facts.get("deal")) is not None:
        if str(deal).lower() != offer.deal:
            return None
        met.append(f"wants to {'rent' if offer.deal is Deal.RENT else 'buy'}")
    if (budget := _money(facts.get("budget_max"))) is not None:
        if offer.price > budget:
            return None
        met.append(f"within budget ({tnd(offer.price)} of {tnd(budget)} TND)")
    rooms = _count(facts.get("rooms_min"))
    if rooms is not None and offer.rooms is not None:
        if offer.rooms < rooms:
            return None
        met.append(f"S+{offer.rooms}, wants at least S+{rooms}")
    if (city := facts.get("wants_city")) is not None:
        if not same_place(city, offer.city):
            return None
        met.append(f"in {offer.city}")
    return met


def _preferred(offer: Offer, facts: Mapping[str, Any]) -> tuple[int, list[str]]:
    """Each preference met adds to the score (the area counts most); one missed is only said."""
    score, said = 0, list[str]()
    area = facts.get("wants_area")
    if area is not None and same_place(area, offer.area):
        score += 3
        said.append(f"in {offer.area}, the area they want")
    elif area is not None:
        said.append(f"not in {area}, which they prefer")
    if str(facts.get("property_kind", "")).lower() == offer.kind:
        score += 1
        said.append(f"a {offer.kind}, as wanted")
    budget = _money(facts.get("budget_max"))
    if budget is not None and offer.price <= budget * ROOMY:
        score += 1
        said.append("at least 10% under budget")
    return score, said


def match(offer: Offer, customer_id: UUID, facts: Mapping[str, Any]) -> Match | None:
    """Pure: whether the listing fits what one customer said, how well, and why."""
    hard = _hard(offer, facts)
    # Without one stated constraint met, nothing says they want this kind of listing at all.
    if not hard:
        return None
    score, preferences = _preferred(offer, facts)
    return Match(customer_id, len(hard) + score, hard + preferences)


def rank(offer: Offer, wants: Mapping[UUID, Mapping[str, Any]]) -> list[Match]:
    """Pure: every fitting customer, best first; ties broken by id so a rerun picks the same."""
    found = (match(offer, customer, facts) for customer, facts in wants.items())
    return sorted((m for m in found if m), key=lambda m: (-m.score, str(m.customer_id)))


def offerable(prop: Property) -> bool:
    return prop.status is PropertyStatus.AVAILABLE or (
        prop.status is PropertyStatus.RENTED and prop.available_on is not None
    )


async def lead_recovery(run: JobRun) -> None:
    property_id = UUID(run.payload["property_id"])
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        limit = (await settings_of(s, run.agency_id)).lead_recovery_limit
        prop = await s.scalar(
            select(Property).where(
                Property.agency_id == run.agency_id, Property.id == property_id
            )
        )
        if prop is None or not offerable(prop):
            return  # let or withdrawn since: nothing to offer
        wants = await _wants(s, run.agency_id, await _excluded(s, prop))
        consented = await _consented(s, run.agency_id, wants)
    offer = Offer(prop.deal, prop.kind, prop.price, prop.city, prop.area, prop.rooms)
    chosen = [m for m in rank(offer, wants) if m.customer_id in consented][:limit]
    for m in chosen:
        await deliver(
            run,
            customer_id=m.customer_id,
            action=ActionType.LEAD_RECOVERY,
            key=f"lead:{prop.id}:{tnd(prop.price)}:{m.customer_id}",
            message=new_listing(prop, prop.available_on),
            reason=f"{prop.reference} fits their search: {'; '.join(m.reasons)}",
        )
    if chosen:
        await _tell_staff(run, prop, chosen)


async def _excluded(s: AsyncSession, prop: Property) -> set[UUID]:
    """The owner and the sitting tenant are never offered their own place."""
    tenants = await s.scalars(
        select(Lease.tenant_id).where(
            Lease.agency_id == prop.agency_id,
            Lease.property_id == prop.id,
            Lease.status.in_((LeaseStatus.ACTIVE, LeaseStatus.ENDING)),
        )
    )
    return {*tenants, *([prop.owner_id] if prop.owner_id else [])}


async def _wants(
    s: AsyncSession, agency_id: UUID, excluded: Iterable[UUID]
) -> dict[UUID, dict[str, Any]]:
    rows = await s.execute(
        select(Fact.subject_id, Fact.predicate, Fact.value).where(
            Fact.agency_id == agency_id,
            Fact.subject_kind == SubjectKind.CUSTOMER,
            Fact.valid_to.is_(None),
            Fact.predicate.in_(MATCHED_ON),
            Fact.subject_id.notin_(list(excluded)),
        )
    )
    wants: dict[UUID, dict[str, Any]] = defaultdict(dict)
    for customer_id, predicate, value in rows:
        wants[customer_id][predicate] = value
    return wants


async def _consented(
    s: AsyncSession, agency_id: UUID, wants: Mapping[UUID, Any]
) -> set[UUID]:
    """Law 2004-63 Art. 30: offering a listing is advertising, so only those who agreed to it."""
    if not wants:
        return set()
    rows = await s.scalars(
        select(Customer.id).where(
            Customer.agency_id == agency_id,
            Customer.id.in_(list(wants)),
            Customer.marketing_consent_at.is_not(None),
            Customer.phone.is_not(None),
        )
    )
    return set(rows)


async def _tell_staff(run: JobRun, prop: Property, chosen: list[Match]) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        names = dict(
            (
                await s.execute(
                    select(Customer.id, Customer.full_name).where(
                        Customer.agency_id == run.agency_id,
                        Customer.id.in_([m.customer_id for m in chosen]),
                    )
                )
            )
            .tuples()
            .all()
        )
        lines = [f"- {names[m.customer_id]}: {'; '.join(m.reasons)}" for m in chosen]
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.LEAD_MATCHES,
            title=f"{len(chosen)} past enquirers fit {prop.reference}",
            body="Dar offered it, or drafted the offer for your approval, to:\n"
            + "\n".join(lines),
            key=f"lead:{prop.id}:{tnd(prop.price)}",
            link=f"/properties/{prop.id}",
            user_id=prop.agent_id,
        )
