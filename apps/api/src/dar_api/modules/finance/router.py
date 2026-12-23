"""Expenses, owner statements and revenue reports: queries load plain rows, figures.py does the sums."""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance import figures
from dar_api.modules.finance.models import Expense, Fee, FeePayer, OwnerStatement
from dar_api.modules.properties.models import Property
from dar_api.modules.rentals.models import (
    Lease,
    Payment,
    PaymentMethod,
    PaymentPurpose,
)
from dar_api.modules.settings.router import settings_of, zone_of

router = APIRouter(tags=["finance"])

Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"  # "2027-01"
Month = Annotated[str, Field(pattern=MONTH)]


class NewExpense(BaseModel):
    category: str = Field(min_length=1, max_length=40)
    amount: Amount
    spent_on: date
    method: PaymentMethod
    property_id: UUID | None = None
    charged_to_owner: bool = False
    description: str | None = Field(default=None, max_length=2_000)


class ExpenseOut(NewExpense):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recorded_by: str
    created_at: datetime


class StatementRequest(BaseModel):
    owner_id: UUID
    month: Month


class StatementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    owner_id: UUID
    month: date
    figures: dict[str, Any]
    net_due: Decimal
    issued_at: datetime
    issued_by: str


def _first_day(month: str) -> date:
    return date.fromisoformat(f"{month}-01")


def _next_month(first: date) -> date:
    return first.replace(
        year=first.year + first.month // 12, month=first.month % 12 + 1
    )


def _local(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(), zone)


@router.post("/expenses", status_code=201)
async def record_expense(body: NewExpense, acting: ActingFor) -> ExpenseOut:
    if body.property_id:
        await owned(
            acting.session, Property, body.property_id, acting.agency_id, "property"
        )
    elif body.charged_to_owner:
        raise HTTPException(422, "An expense charged to an owner names the property.")
    expense = Expense(
        agency_id=acting.agency_id, **body.model_dump(), recorded_by=acting.user_id
    )
    acting.session.add(expense)
    await acting.session.flush()
    await acting.session.refresh(expense)
    acting.audit("expense.recorded", expense.id, body.model_dump(mode="json"))
    return ExpenseOut.model_validate(expense)


@router.get("/expenses")
async def list_expenses(
    acting: ActingFor,
    spent_from: date | None = None,
    spent_to: date | None = None,
    property_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ExpenseOut]:
    query = select(Expense).where(Expense.agency_id == acting.agency_id)
    if spent_from:
        query = query.where(Expense.spent_on >= spent_from)
    if spent_to:
        query = query.where(Expense.spent_on <= spent_to)
    if property_id:
        query = query.where(Expense.property_id == property_id)
    rows = await acting.session.scalars(
        query.order_by(Expense.spent_on.desc()).limit(limit)
    )
    return [ExpenseOut.model_validate(e) for e in rows]


async def _statement_lines(
    acting: Acting, owner_id: UUID, first: date, zone: ZoneInfo
) -> list[figures.StatementLine]:
    """The owner's month from the ledger: rent received, owner-paid lease fees, owner expenses."""
    after = _next_month(first)
    agency = acting.agency_id
    rents = await acting.session.execute(
        select(
            Property.id, Property.reference, Payment.amount, Lease.management_fee_rate
        )
        .join(Lease, (Lease.id == Payment.lease_id) & (Lease.agency_id == agency))
        .join(
            Property,
            (Property.id == Lease.property_id) & (Property.agency_id == agency),
        )
        .where(
            Payment.agency_id == agency,
            Payment.purpose == PaymentPurpose.RENT,
            Lease.owner_id == owner_id,
            Payment.paid_at >= _local(first, zone),
            Payment.paid_at < _local(after, zone),
        )
    )
    fees = await acting.session.execute(
        select(Property.id, Property.reference, Fee.amount)
        .join(Lease, (Lease.id == Fee.lease_id) & (Lease.agency_id == agency))
        .join(
            Property,
            (Property.id == Lease.property_id) & (Property.agency_id == agency),
        )
        .where(
            Fee.agency_id == agency,
            Fee.payer == FeePayer.OWNER,
            Lease.owner_id == owner_id,
            Fee.due_on >= first,
            Fee.due_on < after,
        )
    )
    expenses = await acting.session.execute(
        select(Property.id, Property.reference, Expense.amount)
        .join(
            Property,
            (Property.id == Expense.property_id) & (Property.agency_id == agency),
        )
        .where(
            Expense.agency_id == agency,
            Expense.charged_to_owner.is_(True),
            Property.owner_id == owner_id,
            Expense.spent_on >= first,
            Expense.spent_on < after,
        )
    )
    return [
        *(figures.StatementLine(p, r, "rent", a, rate) for p, r, a, rate in rents),
        *(figures.StatementLine(p, r, "fee", a) for p, r, a in fees),
        *(figures.StatementLine(p, r, "expense", a) for p, r, a in expenses),
    ]


async def _figures(
    acting: Acting, body: StatementRequest
) -> tuple[date, dict[str, Any]]:
    await owned(acting.session, Customer, body.owner_id, acting.agency_id, "owner")
    zone = zone_of(await settings_of(acting.session, acting.agency_id))
    first = _first_day(body.month)
    lines = await _statement_lines(acting, body.owner_id, first, zone)
    return first, figures.owner_statement(first, lines)


@router.get("/owner-statements/preview")
async def preview_statement(
    acting: ActingFor, owner_id: UUID, month: Annotated[str, Query(pattern=MONTH)]
) -> dict[str, Any]:
    """The figures as they stand, without issuing anything."""
    _, result = await _figures(acting, StatementRequest(owner_id=owner_id, month=month))
    return result


@router.post("/owner-statements", status_code=201)
async def issue_statement(body: StatementRequest, acting: ActingFor) -> StatementOut:
    """Issued once the month is over; the stored figures never change afterwards."""
    zone = zone_of(await settings_of(acting.session, acting.agency_id))
    if _next_month(_first_day(body.month)) > datetime.now(zone).date():
        raise HTTPException(
            409, "A month is issued once it is over; preview it meanwhile."
        )
    first, result = await _figures(acting, body)
    statement = OwnerStatement(
        agency_id=acting.agency_id,
        owner_id=body.owner_id,
        month=first,
        figures=result,
        net_due=Decimal(str(result["net_due"])),
        issued_by=acting.user_id,
    )
    acting.session.add(statement)
    try:
        await acting.session.flush()
    except IntegrityError as error:
        raise HTTPException(409, "This owner's month is already issued.") from error
    await acting.session.refresh(statement)
    acting.audit("owner_statement.issued", statement.id, body.model_dump(mode="json"))
    return StatementOut.model_validate(statement)


@router.get("/owner-statements")
async def list_statements(
    acting: ActingFor, owner_id: UUID | None = None
) -> list[StatementOut]:
    query = select(OwnerStatement).where(OwnerStatement.agency_id == acting.agency_id)
    if owner_id:
        query = query.where(OwnerStatement.owner_id == owner_id)
    rows = await acting.session.scalars(query.order_by(OwnerStatement.month.desc()))
    return [StatementOut.model_validate(s) for s in rows]


@router.get("/owner-statements/{statement_id}")
async def get_statement(statement_id: UUID, acting: ActingFor) -> StatementOut:
    return StatementOut.model_validate(
        await owned(
            acting.session, OwnerStatement, statement_id, acting.agency_id, "statement"
        )
    )


@router.get("/reports/revenue")
async def revenue(
    acting: ActingFor,
    year: Annotated[int, Query(ge=2000, le=2100)],
    month: Annotated[int | None, Query(ge=1, le=12)] = None,
) -> dict[str, object]:
    """The agency's own money: commissions received and management fees, less its own expenses."""
    zone = zone_of(await settings_of(acting.session, acting.agency_id))
    start, end = date(year, 1, 1), date(year + 1, 1, 1)
    agency = acting.agency_id
    paid = await acting.session.execute(
        select(
            Payment.paid_at, Payment.purpose, Payment.amount, Lease.management_fee_rate
        )
        .outerjoin(Lease, (Lease.id == Payment.lease_id) & (Lease.agency_id == agency))
        .where(
            Payment.agency_id == agency,
            Payment.purpose.in_((PaymentPurpose.FEE, PaymentPurpose.RENT)),
            Payment.paid_at >= _local(start, zone),
            Payment.paid_at < _local(end, zone),
        )
    )
    income = [
        figures.Line(at.astimezone(zone).date(), "commission", amount)
        if purpose is PaymentPurpose.FEE
        else figures.Line(
            at.astimezone(zone).date(),
            "management",
            figures.fee_amount(rate or Decimal(0), amount),
        )
        for at, purpose, amount, rate in paid
    ]
    spent = await acting.session.execute(
        select(Expense.spent_on, Expense.category, Expense.amount).where(
            Expense.agency_id == agency,
            Expense.charged_to_owner.is_(False),
            Expense.spent_on >= start,
            Expense.spent_on < end,
        )
    )
    expenses = [figures.Line(on, category, amount) for on, category, amount in spent]
    return figures.revenue_report(income, expenses, year, month)
