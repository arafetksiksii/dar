from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.automation.leads import Listed, offer_if_new
from dar_api.modules.properties.models import (
    Deal,
    Property,
    PropertyKind,
    PropertyStatus,
)

router = APIRouter(prefix="/properties", tags=["properties"])

Price = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Count = Annotated[int, Field(ge=0, le=100)]


class PropertyFields(BaseModel):
    reference: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=200)
    deal: Deal
    kind: PropertyKind
    status: PropertyStatus = PropertyStatus.DRAFT
    price: Price
    city: str = Field(min_length=1, max_length=80)
    area: str | None = None
    address: str | None = None
    rooms: Count | None = None
    bathrooms: Count | None = None
    surface_m2: Annotated[int, Field(gt=0, le=1_000_000)] | None = None
    floor: Annotated[int, Field(ge=-5, le=200)] | None = None
    features: list[str] = Field(default_factory=list, max_length=50)
    description: str | None = Field(default=None, max_length=10_000)
    agent_id: str | None = None
    owner_id: UUID | None = None
    available_on: date | None = None


class PropertyChanges(BaseModel):
    """Only the fields sent are changed; null clears an optional field."""

    reference: str | None = Field(default=None, min_length=1, max_length=40)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    deal: Deal | None = None
    kind: PropertyKind | None = None
    status: PropertyStatus | None = None
    price: Price | None = None
    city: str | None = Field(default=None, min_length=1, max_length=80)
    area: str | None = None
    address: str | None = None
    rooms: Count | None = None
    bathrooms: Count | None = None
    surface_m2: Annotated[int, Field(gt=0, le=1_000_000)] | None = None
    floor: Annotated[int, Field(ge=-5, le=200)] | None = None
    features: list[str] | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=10_000)
    agent_id: str | None = None
    owner_id: UUID | None = None
    available_on: date | None = None


# These columns are NOT NULL, so a null in a change is refused rather than written.
REQUIRED = {"reference", "title", "deal", "kind", "status", "price", "city", "features"}


class PropertyOut(PropertyFields):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status_changed_at: datetime
    created_at: datetime
    updated_at: datetime


async def _find(acting: ActingFor, property_id: UUID) -> Property:
    found = await acting.session.scalar(
        select(Property).where(
            Property.id == property_id, Property.agency_id == acting.agency_id
        )
    )
    if found is None:
        raise HTTPException(404, "No such property.")
    return found


async def _save(acting: ActingFor) -> None:
    try:
        await acting.session.flush()
    except IntegrityError as error:
        raise HTTPException(
            409, "Another property already uses this reference."
        ) from error


@router.post("", status_code=201)
async def create_property(body: PropertyFields, acting: ActingFor) -> PropertyOut:
    prop = Property(agency_id=acting.agency_id, **body.model_dump())
    acting.session.add(prop)
    await _save(acting)
    await acting.session.refresh(prop)
    await offer_if_new(acting.session, prop, before=None)
    acting.audit("property.created", prop.id, body.model_dump(mode="json"))
    return PropertyOut.model_validate(prop)


@router.get("")
async def list_properties(
    acting: ActingFor,
    deal: Deal | None = None,
    status: PropertyStatus | None = None,
    city: str | None = None,
    max_price: Decimal | None = None,
    min_rooms: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PropertyOut]:
    query = select(Property).where(Property.agency_id == acting.agency_id)
    if deal:
        query = query.where(Property.deal == deal)
    if status:
        query = query.where(Property.status == status)
    if city:
        query = query.where(Property.city.ilike(city))
    if max_price is not None:
        query = query.where(Property.price <= max_price)
    if min_rooms is not None:
        query = query.where(Property.rooms >= min_rooms)
    rows = await acting.session.scalars(
        query.order_by(Property.updated_at.desc()).limit(limit)
    )
    return [PropertyOut.model_validate(p) for p in rows]


@router.get("/{property_id}")
async def get_property(property_id: UUID, acting: ActingFor) -> PropertyOut:
    return PropertyOut.model_validate(await _find(acting, property_id))


@router.patch("/{property_id}")
async def change_property(
    property_id: UUID, body: PropertyChanges, acting: ActingFor
) -> PropertyOut:
    prop = await _find(acting, property_id)
    changes = body.model_dump(exclude_unset=True)
    if cleared := sorted(k for k, v in changes.items() if v is None and k in REQUIRED):
        raise HTTPException(422, f"These fields cannot be empty: {', '.join(cleared)}.")
    before = Listed(prop.status, prop.price)
    for field, value in changes.items():
        setattr(prop, field, value)
    await _save(acting)
    await acting.session.refresh(prop)
    await offer_if_new(acting.session, prop, before=before)
    acting.audit(
        "property.changed", prop.id, body.model_dump(mode="json", exclude_unset=True)
    )
    return PropertyOut.model_validate(prop)
