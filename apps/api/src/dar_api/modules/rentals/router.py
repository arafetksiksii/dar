from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.automation.leads import Listed, offer_if_new
from dar_api.modules.customers.models import Customer
from dar_api.modules.properties.models import Property, PropertyStatus
from dar_api.modules.rentals import money
from dar_api.modules.rentals.models import (
    Lease,
    LeaseStatus,
    Payment,
    RenewalAnswer,
    RentDue,
)
from dar_api.modules.settings.router import settings_of, zone_of

router = APIRouter(prefix="/leases", tags=["rentals"])

Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Deposit = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]
PaymentDay = Annotated[int, Field(ge=1, le=31)]


class LeaseTerms(BaseModel):
    starts_on: date
    ends_on: date  # the last day of the let, included
    monthly_rent: Amount
    deposit: Deposit = Decimal(0)
    payment_day: PaymentDay = 1

    @model_validator(mode="after")
    def ordered(self) -> "LeaseTerms":
        if self.ends_on <= self.starts_on:
            raise ValueError("a lease must end after it starts")
        return self


class NewLease(LeaseTerms):
    property_id: UUID
    tenant_id: UUID
    # Defaults to the property's owner; a lease always has one, their statement needs it.
    owner_id: UUID | None = None
    # Defaults to the agency's management fee rate.
    management_fee_rate: Rate | None = None


class Notice(BaseModel):
    notice_on: date


class Renewal(BaseModel):
    ends_on: date
    monthly_rent: Amount | None = None  # unchanged when left out


class LeaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    tenant_id: UUID
    owner_id: UUID
    starts_on: date
    ends_on: date
    monthly_rent: Decimal
    deposit: Decimal
    payment_day: int
    management_fee_rate: Decimal
    status: LeaseStatus
    notice_on: date | None
    renews_id: UUID | None
    renewal_asked_at: datetime | None
    renewal_answer: RenewalAnswer | None
    created_at: datetime
    updated_at: datetime


class LeaseDetail(LeaseOut):
    deposit_held: Decimal


class DueOut(BaseModel):
    id: UUID
    period_start: date
    period_end: date
    due_on: date
    amount: Decimal
    paid: Decimal
    outstanding: Decimal
    overdue: bool


async def _save(acting: Acting) -> None:
    try:
        await acting.session.flush()
    except IntegrityError as error:
        if "one_live_lease" in str(error.orig):
            raise HTTPException(
                409, "The property already has a live lease for these dates."
            ) from error
        raise


async def _lease(acting: Acting, lease_id: UUID) -> Lease:
    return await owned(acting.session, Lease, lease_id, acting.agency_id, "lease")


async def _activate(acting: Acting, lease: Lease) -> None:
    """The lease goes live: its rent schedule is written and the property is let."""
    # Loaded before any change: the query would autoflush a clash outside _save's 409.
    prop = await owned(
        acting.session, Property, lease.property_id, acting.agency_id, "property"
    )
    lease.status = LeaseStatus.ACTIVE
    for due in money.rent_schedule(
        lease.starts_on, lease.ends_on, lease.monthly_rent, lease.payment_day
    ):
        acting.session.add(
            RentDue(agency_id=acting.agency_id, lease_id=lease.id, **vars(due))
        )
    prop.status = PropertyStatus.RENTED
    await _save(acting)


@router.post("", status_code=201)
async def write_lease(body: NewLease, acting: ActingFor) -> LeaseOut:
    prop = await owned(
        acting.session, Property, body.property_id, acting.agency_id, "property"
    )
    owner_id = body.owner_id or prop.owner_id
    if owner_id is None:
        raise HTTPException(422, "The property has no owner; name one for the lease.")
    for customer_id, what in ((body.tenant_id, "tenant"), (owner_id, "owner")):
        await owned(acting.session, Customer, customer_id, acting.agency_id, what)
    rate = body.management_fee_rate
    if rate is None:
        rate = (await settings_of(acting.session, acting.agency_id)).management_fee_rate
    lease = Lease(
        agency_id=acting.agency_id,
        **body.model_dump(exclude={"owner_id", "management_fee_rate"}),
        owner_id=owner_id,
        management_fee_rate=rate,
    )
    acting.session.add(lease)
    await _save(acting)
    await acting.session.refresh(lease)
    acting.audit("lease.written", lease.id, body.model_dump(mode="json"))
    return LeaseOut.model_validate(lease)


@router.get("")
async def list_leases(
    acting: ActingFor,
    status: LeaseStatus | None = None,
    property_id: UUID | None = None,
    tenant_id: UUID | None = None,
    owner_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[LeaseOut]:
    query = select(Lease).where(Lease.agency_id == acting.agency_id)
    if status:
        query = query.where(Lease.status == status)
    if property_id:
        query = query.where(Lease.property_id == property_id)
    if tenant_id:
        query = query.where(Lease.tenant_id == tenant_id)
    if owner_id:
        query = query.where(Lease.owner_id == owner_id)
    rows = await acting.session.scalars(query.order_by(Lease.ends_on).limit(limit))
    return [LeaseOut.model_validate(lease) for lease in rows]


@router.get("/{lease_id}")
async def get_lease(lease_id: UUID, acting: ActingFor) -> LeaseDetail:
    lease = await _lease(acting, lease_id)
    rows = await acting.session.execute(
        select(Payment.purpose, Payment.amount).where(
            Payment.agency_id == acting.agency_id, Payment.lease_id == lease.id
        )
    )
    held = money.deposit_held((p, a) for p, a in rows)
    return LeaseDetail.model_validate(
        {**LeaseOut.model_validate(lease).model_dump(), "deposit_held": held}
    )


@router.patch("/{lease_id}")
async def change_terms(lease_id: UUID, body: LeaseTerms, acting: ActingFor) -> LeaseOut:
    """Terms change only while the lease is a draft; a live lease is renewed instead."""
    lease = await _lease(acting, lease_id)
    if lease.status != LeaseStatus.DRAFT:
        raise HTTPException(409, "Only a draft lease can change its terms.")
    for field, value in body.model_dump().items():
        setattr(lease, field, value)
    await _save(acting)
    await acting.session.refresh(lease)
    acting.audit("lease.changed", lease.id, body.model_dump(mode="json"))
    return LeaseOut.model_validate(lease)


@router.post("/{lease_id}/activate")
async def activate_lease(lease_id: UUID, acting: ActingFor) -> LeaseOut:
    lease = await _lease(acting, lease_id)
    if lease.status != LeaseStatus.DRAFT:
        raise HTTPException(409, f"An {lease.status} lease cannot be activated.")
    await _activate(acting, lease)
    await acting.session.refresh(lease)
    acting.audit("lease.activated", lease.id, {"status": lease.status})
    return LeaseOut.model_validate(lease)


@router.post("/{lease_id}/notice")
async def give_notice(lease_id: UUID, body: Notice, acting: ActingFor) -> LeaseOut:
    lease = await _lease(acting, lease_id)
    if lease.status != LeaseStatus.ACTIVE:
        raise HTTPException(409, f"An {lease.status} lease cannot take notice.")
    lease.status, lease.notice_on = LeaseStatus.ENDING, body.notice_on
    await _save(acting)
    await acting.session.refresh(lease)
    acting.audit("lease.notice", lease.id, body.model_dump(mode="json"))
    return LeaseOut.model_validate(lease)


@router.post("/{lease_id}/end")
async def end_lease(lease_id: UUID, acting: ActingFor) -> LeaseOut:
    lease = await _lease(acting, lease_id)
    if lease.status not in (LeaseStatus.ACTIVE, LeaseStatus.ENDING):
        raise HTTPException(409, f"An {lease.status} lease cannot end.")
    lease.status = LeaseStatus.ENDED
    prop = await owned(
        acting.session, Property, lease.property_id, acting.agency_id, "property"
    )
    before = Listed(prop.status, prop.price)
    if prop.status == PropertyStatus.RENTED:
        prop.status = PropertyStatus.AVAILABLE
    await _save(acting)
    await offer_if_new(acting.session, prop, before=before)
    await acting.session.refresh(lease)
    acting.audit("lease.ended", lease.id, {"status": lease.status})
    return LeaseOut.model_validate(lease)


@router.post("/{lease_id}/renew", status_code=201)
async def renew_lease(lease_id: UUID, body: Renewal, acting: ActingFor) -> LeaseOut:
    """The old lease is closed as renewed and a new one runs on from the day after it ends."""
    old = await _lease(acting, lease_id)
    if old.status not in (LeaseStatus.ACTIVE, LeaseStatus.ENDING):
        raise HTTPException(409, f"An {old.status} lease cannot be renewed.")
    starts_on = old.ends_on + timedelta(days=1)
    if body.ends_on <= starts_on:
        raise HTTPException(422, "The renewal must end after the current lease.")
    old.status = LeaseStatus.RENEWED
    await _save(acting)
    new = Lease(
        agency_id=acting.agency_id,
        property_id=old.property_id,
        tenant_id=old.tenant_id,
        owner_id=old.owner_id,
        starts_on=starts_on,
        ends_on=body.ends_on,
        monthly_rent=body.monthly_rent or old.monthly_rent,
        deposit=old.deposit,
        payment_day=old.payment_day,
        management_fee_rate=old.management_fee_rate,
        renews_id=old.id,
    )
    acting.session.add(new)
    await _save(acting)
    await _activate(acting, new)
    await acting.session.refresh(new)
    acting.audit(
        "lease.renewed",
        new.id,
        {"renews_id": str(old.id), **body.model_dump(mode="json")},
    )
    return LeaseOut.model_validate(new)


@router.get("/{lease_id}/schedule")
async def rent_schedule(lease_id: UUID, acting: ActingFor) -> list[DueOut]:
    lease = await _lease(acting, lease_id)
    today = datetime.now(
        zone_of(await settings_of(acting.session, acting.agency_id))
    ).date()
    paid = func.coalesce(func.sum(Payment.amount), 0)
    rows = await acting.session.execute(
        select(RentDue, paid)
        .outerjoin(
            Payment,
            (Payment.rent_due_id == RentDue.id)
            & (Payment.agency_id == acting.agency_id),
        )
        .where(RentDue.agency_id == acting.agency_id, RentDue.lease_id == lease.id)
        .group_by(RentDue.id)
        .order_by(RentDue.period_start)
    )
    return [_due_out(due, Decimal(total), today) for due, total in rows]


def _due_out(due: RentDue, paid: Decimal, today: date) -> DueOut:
    outstanding = max(due.amount - paid, Decimal(0))
    return DueOut(
        id=due.id,
        period_start=due.period_start,
        period_end=due.period_end,
        due_on=due.due_on,
        amount=due.amount,
        paid=money.tnd(paid),
        outstanding=money.tnd(outstanding),
        overdue=outstanding > 0 and due.due_on < today,
    )
