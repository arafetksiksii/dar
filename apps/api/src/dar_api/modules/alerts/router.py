"""Alerts as plain queries over the record. Nothing runs them on a timer yet; each answers now."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.finance.models import Sale, SaleStage
from dar_api.modules.finance.sales import SaleOut
from dar_api.modules.rentals.models import Lease, LeaseStatus, Payment, RentDue
from dar_api.modules.rentals.router import LeaseOut
from dar_api.modules.settings.router import settings_of, zone_of
from dar_api.modules.viewings.models import Viewing, ViewingStatus
from dar_api.modules.viewings.router import ViewingOut

router = APIRouter(prefix="/alerts", tags=["alerts"])

LIVE_LEASES = (LeaseStatus.ACTIVE, LeaseStatus.ENDING)
Days = Annotated[int, Query(ge=1, le=365)]


class OverdueRent(BaseModel):
    rent_due_id: UUID
    lease_id: UUID
    property_id: UUID
    tenant_id: UUID
    due_on: date
    amount: Decimal
    paid: Decimal
    outstanding: Decimal
    days_late: int


async def _today(acting: ActingFor) -> tuple[date, ZoneInfo]:
    zone = zone_of(await settings_of(acting.session, acting.agency_id))
    return datetime.now(zone).date(), zone


@router.get("/overdue-rent")
async def overdue_rent(acting: ActingFor) -> list[OverdueRent]:
    today, _ = await _today(acting)
    agency = acting.agency_id
    paid = func.coalesce(func.sum(Payment.amount), 0)
    rows = await acting.session.execute(
        select(RentDue, Lease.property_id, Lease.tenant_id, paid)
        .join(Lease, (Lease.id == RentDue.lease_id) & (Lease.agency_id == agency))
        .outerjoin(
            Payment, (Payment.rent_due_id == RentDue.id) & (Payment.agency_id == agency)
        )
        .where(
            RentDue.agency_id == agency,
            RentDue.due_on < today,
            Lease.status.in_((*LIVE_LEASES, LeaseStatus.ENDED, LeaseStatus.RENEWED)),
        )
        .group_by(RentDue.id, Lease.property_id, Lease.tenant_id)
        .having(paid < RentDue.amount)
        .order_by(RentDue.due_on)
    )
    return [
        OverdueRent(
            rent_due_id=due.id,
            lease_id=due.lease_id,
            property_id=property_id,
            tenant_id=tenant_id,
            due_on=due.due_on,
            amount=due.amount,
            paid=total,
            outstanding=due.amount - total,
            days_late=(today - due.due_on).days,
        )
        for due, property_id, tenant_id, total in rows
    ]


@router.get("/leases-ending")
async def leases_ending(acting: ActingFor, days: Days = 60) -> list[LeaseOut]:
    today, _ = await _today(acting)
    rows = await acting.session.scalars(
        select(Lease)
        .where(
            Lease.agency_id == acting.agency_id,
            Lease.status.in_(LIVE_LEASES),
            Lease.ends_on >= today,
            Lease.ends_on <= today + timedelta(days=days),
        )
        .order_by(Lease.ends_on)
    )
    return [LeaseOut.model_validate(lease) for lease in rows]


@router.get("/viewings-tomorrow")
async def viewings_tomorrow(acting: ActingFor) -> list[ViewingOut]:
    today, zone = await _today(acting)
    start = datetime.combine(today + timedelta(days=1), time(), zone)
    end = datetime.combine(today + timedelta(days=2), time(), zone)
    rows = await acting.session.scalars(
        select(Viewing)
        .where(
            Viewing.agency_id == acting.agency_id,
            Viewing.status.in_((ViewingStatus.SCHEDULED, ViewingStatus.CONFIRMED)),
            Viewing.starts_at >= start,
            Viewing.starts_at < end,
        )
        .order_by(Viewing.starts_at)
    )
    return [ViewingOut.model_validate(v) for v in rows]


@router.get("/stuck-deals")
async def stuck_deals(acting: ActingFor, days: Days = 30) -> list[SaleOut]:
    rows = await acting.session.scalars(
        select(Sale)
        .where(
            Sale.agency_id == acting.agency_id,
            Sale.stage.notin_((SaleStage.CLOSED, SaleStage.FALLEN_THROUGH)),
            Sale.stage_changed_at < datetime.now(UTC) - timedelta(days=days),
        )
        .order_by(Sale.stage_changed_at)
    )
    return [SaleOut.model_validate(s) for s in rows]
