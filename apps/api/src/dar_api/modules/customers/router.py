from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.compliance.consent import Change, record_consent
from dar_api.modules.compliance.models import ConsentAction, ConsentPurpose
from dar_api.modules.customers.models import Customer, Language, Script

router = APIRouter(prefix="/customers", tags=["customers"])

# E.164, the form WhatsApp sends: "+" then country code and number, no spaces.
Phone = Annotated[str, Field(pattern=r"^\+[1-9]\d{6,14}$")]
Name = Annotated[str, Field(min_length=1, max_length=120)]


class CustomerFields(BaseModel):
    full_name: Name
    phone: Phone | None = None
    email: str | None = Field(default=None, max_length=200)
    language: Language | None = None
    script: Script | None = None
    source: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=10_000)
    marketing_consent_at: datetime | None = None


class CustomerChanges(BaseModel):
    """Only the fields sent are changed; null clears an optional field."""

    full_name: Name | None = None
    phone: Phone | None = None
    email: str | None = Field(default=None, max_length=200)
    language: Language | None = None
    script: Script | None = None
    source: str | None = Field(default=None, max_length=80)
    notes: str | None = Field(default=None, max_length=10_000)
    marketing_consent_at: datetime | None = None


class CustomerOut(CustomerFields):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime
    erased_at: datetime | None = None


async def _find(acting: ActingFor, customer_id: UUID) -> Customer:
    found = await acting.session.scalar(
        select(Customer).where(
            Customer.id == customer_id, Customer.agency_id == acting.agency_id
        )
    )
    if found is None:
        raise HTTPException(404, "No such customer.")
    return found


async def _save(acting: ActingFor) -> None:
    try:
        await acting.session.flush()
    except IntegrityError as error:
        raise HTTPException(
            409, "Another customer already has this phone number."
        ) from error


async def _staff_consent(
    acting: ActingFor, customer_id: UUID, at: datetime | None
) -> None:
    """Consent entered on the customer goes through the ledger like any other."""
    granted = at is not None
    await record_consent(
        acting.session,
        acting.agency_id,
        customer_id,
        Change(
            ConsentPurpose.MARKETING,
            ConsentAction.GRANTED if granted else ConsentAction.WITHDRAWN,
            channel="staff",
            evidence=f"Entered by {acting.user_id}",
            at=at or datetime.now(UTC),
            recorded_by=acting.user_id,
        ),
    )


@router.post("", status_code=201)
async def create_customer(body: CustomerFields, acting: ActingFor) -> CustomerOut:
    customer = Customer(
        agency_id=acting.agency_id, **body.model_dump(exclude={"marketing_consent_at"})
    )
    acting.session.add(customer)
    await _save(acting)
    if body.marketing_consent_at:
        await _staff_consent(acting, customer.id, body.marketing_consent_at)
    await acting.session.refresh(customer)
    acting.audit("customer.created", customer.id, body.model_dump(mode="json"))
    return CustomerOut.model_validate(customer)


@router.get("")
async def list_customers(
    acting: ActingFor,
    q: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[CustomerOut]:
    query = select(Customer).where(Customer.agency_id == acting.agency_id)
    if q:
        like = f"%{q}%"
        query = query.where(
            or_(Customer.full_name.ilike(like), Customer.phone.ilike(like))
        )
    rows = await acting.session.scalars(
        query.order_by(Customer.updated_at.desc()).limit(limit)
    )
    return [CustomerOut.model_validate(c) for c in rows]


@router.get("/{customer_id}")
async def get_customer(customer_id: UUID, acting: ActingFor) -> CustomerOut:
    return CustomerOut.model_validate(await _find(acting, customer_id))


@router.patch("/{customer_id}")
async def change_customer(
    customer_id: UUID, body: CustomerChanges, acting: ActingFor
) -> CustomerOut:
    customer = await _find(acting, customer_id)
    changes = body.model_dump(exclude_unset=True)
    if "full_name" in changes and changes["full_name"] is None:
        raise HTTPException(422, "The name cannot be empty.")
    if customer.erased_at is not None:
        raise HTTPException(409, "This customer was erased.")
    consent = changes.pop("marketing_consent_at", ...)
    for field, value in changes.items():
        setattr(customer, field, value)
    await _save(acting)
    if consent is not ...:
        await _staff_consent(acting, customer.id, consent)
    await acting.session.refresh(customer)
    acting.audit(
        "customer.changed",
        customer.id,
        body.model_dump(mode="json", exclude_unset=True),
    )
    return CustomerOut.model_validate(customer)
