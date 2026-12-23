from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance.figures import fee_amount
from dar_api.modules.finance.models import Fee, FeeBasis, FeePayer, Sale, SaleStage
from dar_api.modules.properties.models import Property, PropertyStatus
from dar_api.modules.rentals.models import Lease
from dar_api.modules.settings.router import settings_of, zone_of

router = APIRouter(tags=["sales"])

Amount = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]

# What a stage does to the listing, so the property's status follows the deal.
LISTING_AT_STAGE = {
    SaleStage.PROMISE: PropertyStatus.RESERVED,
    SaleStage.DEED: PropertyStatus.RESERVED,
    SaleStage.CLOSED: PropertyStatus.SOLD,
    SaleStage.FALLEN_THROUGH: PropertyStatus.AVAILABLE,
}


class NewSale(BaseModel):
    property_id: UUID
    buyer_id: UUID
    seller_id: UUID | None = None  # the property's owner when left out
    agreed_price: Amount
    # The agency's default rates when left out.
    seller_fee_rate: Rate | None = None
    buyer_fee_rate: Rate | None = None


class SaleChanges(BaseModel):
    agreed_price: Amount


class StageMove(BaseModel):
    stage: SaleStage


class NewFee(BaseModel):
    sale_id: UUID | None = None
    lease_id: UUID | None = None
    payer: FeePayer
    basis: FeeBasis
    rate: Rate | None = None
    amount: Amount | None = None  # for a fixed fee
    due_on: date
    label: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def coherent(self) -> "NewFee":
        if (self.sale_id is None) == (self.lease_id is None):
            raise ValueError("a fee belongs to exactly one sale or one lease")
        if self.basis is FeeBasis.PERCENT and self.rate is None:
            raise ValueError("a percentage fee needs its rate")
        if self.basis is FeeBasis.FIXED and (self.amount is None or self.rate):
            raise ValueError("a fixed fee needs its amount and no rate")
        return self


class FeeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sale_id: UUID | None
    lease_id: UUID | None
    payer: FeePayer
    basis: FeeBasis
    rate: Decimal | None
    amount: Decimal
    due_on: date
    label: str | None


class SaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    buyer_id: UUID
    seller_id: UUID
    agreed_price: Decimal
    stage: SaleStage
    stage_changed_at: datetime
    created_at: datetime


class SaleDetail(SaleOut):
    fees: list[FeeOut]


async def _detail(acting: Acting, sale: Sale) -> SaleDetail:
    fees = await acting.session.scalars(
        select(Fee)
        .where(Fee.agency_id == acting.agency_id, Fee.sale_id == sale.id)
        .order_by(Fee.created_at)
    )
    return SaleDetail.model_validate(
        {
            **SaleOut.model_validate(sale).model_dump(),
            "fees": [FeeOut.model_validate(f) for f in fees],
        }
    )


@router.post("/sales", status_code=201)
async def open_sale(body: NewSale, acting: ActingFor) -> SaleDetail:
    """The deal and its two commissions, at the agency's rates unless the deal says otherwise."""
    prop = await owned(
        acting.session, Property, body.property_id, acting.agency_id, "property"
    )
    seller_id = body.seller_id or prop.owner_id
    if seller_id is None:
        raise HTTPException(422, "The property has no owner; name the seller.")
    for customer_id, what in ((body.buyer_id, "buyer"), (seller_id, "seller")):
        await owned(acting.session, Customer, customer_id, acting.agency_id, what)
    settings = await settings_of(acting.session, acting.agency_id)
    sale = Sale(
        agency_id=acting.agency_id,
        property_id=prop.id,
        buyer_id=body.buyer_id,
        seller_id=seller_id,
        agreed_price=body.agreed_price,
    )
    acting.session.add(sale)
    await acting.session.flush()
    today = datetime.now(zone_of(settings)).date()
    for payer, asked, default in (
        (FeePayer.SELLER, body.seller_fee_rate, settings.seller_fee_rate),
        (FeePayer.BUYER, body.buyer_fee_rate, settings.buyer_fee_rate),
    ):
        rate = default if asked is None else asked  # 0 is a rate a deal may agree
        acting.session.add(
            Fee(
                agency_id=acting.agency_id,
                sale_id=sale.id,
                payer=payer,
                basis=FeeBasis.PERCENT,
                rate=rate,
                amount=fee_amount(rate, body.agreed_price),
                due_on=today,
                label="Commission",
            )
        )
    await acting.session.flush()
    await acting.session.refresh(sale)
    acting.audit("sale.opened", sale.id, body.model_dump(mode="json"))
    return await _detail(acting, sale)


@router.get("/sales")
async def list_sales(
    acting: ActingFor,
    stage: SaleStage | None = None,
    property_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[SaleOut]:
    query = select(Sale).where(Sale.agency_id == acting.agency_id)
    if stage:
        query = query.where(Sale.stage == stage)
    if property_id:
        query = query.where(Sale.property_id == property_id)
    rows = await acting.session.scalars(
        query.order_by(Sale.stage_changed_at.desc()).limit(limit)
    )
    return [SaleOut.model_validate(s) for s in rows]


@router.get("/sales/{sale_id}")
async def get_sale(sale_id: UUID, acting: ActingFor) -> SaleDetail:
    sale = await owned(acting.session, Sale, sale_id, acting.agency_id, "sale")
    return await _detail(acting, sale)


@router.patch("/sales/{sale_id}")
async def change_price(
    sale_id: UUID, body: SaleChanges, acting: ActingFor
) -> SaleDetail:
    """A new price carries through to every percentage fee on the deal."""
    sale = await owned(acting.session, Sale, sale_id, acting.agency_id, "sale")
    sale.agreed_price = body.agreed_price
    fees = await acting.session.scalars(
        select(Fee).where(
            Fee.agency_id == acting.agency_id,
            Fee.sale_id == sale.id,
            Fee.basis == FeeBasis.PERCENT,
        )
    )
    for fee in fees:
        assert fee.rate is not None  # the rate_when_percent check holds it
        fee.amount = fee_amount(fee.rate, body.agreed_price)
    await acting.session.flush()
    await acting.session.refresh(sale)
    acting.audit("sale.price_changed", sale.id, body.model_dump(mode="json"))
    return await _detail(acting, sale)


@router.post("/sales/{sale_id}/stage")
async def move_stage(sale_id: UUID, body: StageMove, acting: ActingFor) -> SaleDetail:
    sale = await owned(acting.session, Sale, sale_id, acting.agency_id, "sale")
    if sale.stage in (SaleStage.CLOSED, SaleStage.FALLEN_THROUGH):
        raise HTTPException(409, f"A {sale.stage} deal does not move again.")
    if body.stage == sale.stage:
        raise HTTPException(409, f"The deal is already at {sale.stage}.")
    sale.stage, sale.stage_changed_at = body.stage, datetime.now(UTC)
    if listing := LISTING_AT_STAGE.get(body.stage):
        prop = await owned(
            acting.session, Property, sale.property_id, acting.agency_id, "property"
        )
        prop.status = listing
    await acting.session.flush()
    await acting.session.refresh(sale)
    acting.audit("sale.stage", sale.id, {"stage": body.stage})
    return await _detail(acting, sale)


@router.post("/fees", status_code=201)
async def add_fee(body: NewFee, acting: ActingFor) -> FeeOut:
    """A percentage fee is on the sale price, or on the monthly rent for a lease."""
    if body.sale_id:
        base = (
            await owned(acting.session, Sale, body.sale_id, acting.agency_id, "sale")
        ).agreed_price
    else:
        assert body.lease_id is not None  # the validator allows one or the other
        base = (
            await owned(acting.session, Lease, body.lease_id, acting.agency_id, "lease")
        ).monthly_rent
    amount = fee_amount(body.rate, base) if body.rate is not None else body.amount
    fee = Fee(
        agency_id=acting.agency_id, **body.model_dump(exclude={"amount"}), amount=amount
    )
    acting.session.add(fee)
    await acting.session.flush()
    await acting.session.refresh(fee)
    acting.audit("fee.added", fee.id, body.model_dump(mode="json"))
    return FeeOut.model_validate(fee)


@router.get("/fees")
async def list_fees(
    acting: ActingFor, sale_id: UUID | None = None, lease_id: UUID | None = None
) -> list[FeeOut]:
    query = select(Fee).where(Fee.agency_id == acting.agency_id)
    if sale_id:
        query = query.where(Fee.sale_id == sale_id)
    if lease_id:
        query = query.where(Fee.lease_id == lease_id)
    rows = await acting.session.scalars(query.order_by(Fee.due_on))
    return [FeeOut.model_validate(f) for f in rows]
