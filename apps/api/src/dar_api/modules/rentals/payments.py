from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance.models import Fee, Sale
from dar_api.modules.rentals import money
from dar_api.modules.rentals.models import (
    Lease,
    Payment,
    PaymentMethod,
    PaymentPurpose,
    RentDue,
)

router = APIRouter(prefix="/payments", tags=["payments"])

Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]


class NewPayment(BaseModel):
    purpose: PaymentPurpose
    amount: Amount
    method: PaymentMethod
    paid_at: datetime
    reference: str | None = Field(default=None, max_length=120)
    lease_id: UUID | None = None
    # A rent payment names the schedule line it settles; its lease follows from it.
    rent_due_id: UUID | None = None
    sale_id: UUID | None = None
    fee_id: UUID | None = None
    payer_id: UUID | None = None
    # Required for cash above the legal limit, as written on the payer's ID.
    payer_name: str | None = Field(default=None, min_length=2, max_length=120)
    payer_document: str | None = Field(default=None, min_length=4, max_length=40)
    note: str | None = Field(default=None, max_length=2_000)


class PaymentOut(NewPayment):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recorded_by: str
    cash_over_limit: bool
    created_at: datetime


async def _resolve_links(acting: Acting, body: NewPayment) -> None:
    """Every id must be the agency's; a rent line also fixes the lease the payment belongs to."""
    if body.rent_due_id:
        due = await owned(
            acting.session, RentDue, body.rent_due_id, acting.agency_id, "rent line"
        )
        if body.lease_id not in (None, due.lease_id):
            raise HTTPException(422, "The rent line belongs to another lease.")
        body.lease_id = due.lease_id
    if (body.purpose is PaymentPurpose.RENT) != (body.rent_due_id is not None):
        raise HTTPException(
            422, "A rent payment, and only a rent payment, names a rent line."
        )
    if body.lease_id:
        await owned(acting.session, Lease, body.lease_id, acting.agency_id, "lease")
    if body.sale_id:
        await owned(acting.session, Sale, body.sale_id, acting.agency_id, "sale")
    if body.fee_id:
        await owned(acting.session, Fee, body.fee_id, acting.agency_id, "fee")
    if body.payer_id:
        await owned(acting.session, Customer, body.payer_id, acting.agency_id, "payer")


@router.post("", status_code=201)
async def record_payment(body: NewPayment, acting: ActingFor) -> PaymentOut:
    await _resolve_links(acting, body)
    over = money.is_cash_over_limit(body.method, body.amount)
    if over and not (body.payer_name and body.payer_document):
        raise HTTPException(
            422,
            f"Cash above {money.CASH_LIMIT} TND must be declared with the payer's name "
            "and ID number (2026 Finance Law).",
        )
    payment = Payment(
        agency_id=acting.agency_id,
        **body.model_dump(),
        recorded_by=acting.user_id,
        cash_over_limit=over,
    )
    acting.session.add(payment)
    await acting.session.flush()
    await acting.session.refresh(payment)
    acting.audit(
        "payment.recorded",
        payment.id,
        {**body.model_dump(mode="json"), "cash_over_limit": over},
    )
    return PaymentOut.model_validate(payment)


@router.get("")
async def list_payments(
    acting: ActingFor,
    lease_id: UUID | None = None,
    sale_id: UUID | None = None,
    purpose: PaymentPurpose | None = None,
    cash_over_limit: bool | None = None,
    paid_from: datetime | None = None,
    paid_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[PaymentOut]:
    query = select(Payment).where(Payment.agency_id == acting.agency_id)
    if lease_id:
        query = query.where(Payment.lease_id == lease_id)
    if sale_id:
        query = query.where(Payment.sale_id == sale_id)
    if purpose:
        query = query.where(Payment.purpose == purpose)
    if cash_over_limit is not None:
        query = query.where(Payment.cash_over_limit == cash_over_limit)
    if paid_from:
        query = query.where(Payment.paid_at >= paid_from)
    if paid_to:
        query = query.where(Payment.paid_at < paid_to)
    rows = await acting.session.scalars(
        query.order_by(Payment.paid_at.desc()).limit(limit)
    )
    return [PaymentOut.model_validate(p) for p in rows]
