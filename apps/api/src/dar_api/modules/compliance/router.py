"""Consent, erasure and the foreign provider register, for the dashboard."""

import csv
import io
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.agencies.models import MemberRole
from dar_api.modules.compliance.consent import Change, record_consent
from dar_api.modules.compliance.erasure import (
    ErasurePlan,
    erase_customer,
    holdings,
    plan_erasure,
)
from dar_api.modules.compliance.models import (
    ConsentAction,
    ConsentEvent,
    ConsentPurpose,
    Processor,
)
from dar_api.modules.customers.models import Customer

router = APIRouter(tags=["compliance"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}
ConsentChannel = Literal["whatsapp", "email", "phone", "form", "in_person", "staff"]

# Every agency starts with the providers Dar itself sends data to; its owners correct the rest.
DEFAULT_PROCESSORS = [
    {
        "name": "Google (Gemini API)",
        "country": "United States",
        "purpose": "Drafting replies, extracting facts and embeddings for memory search.",
        "data_sent": "Message text, customer facts and listing details; no credentials.",
    },
    {
        "name": "OpenAI",
        "country": "United States",
        "purpose": "Writing the final reply in Tunisian Derja for Derja-speaking customers.",
        "data_sent": "The outgoing reply text only.",
    },
    {
        "name": "Neon",
        "country": "Germany (AWS eu-central-1)",
        "purpose": "Hosting the database.",
        "data_sent": "Every record the agency keeps in Dar.",
    },
    {
        "name": "Meta (WhatsApp Business Platform)",
        "country": "Ireland",
        "purpose": "Sending and receiving WhatsApp messages.",
        "data_sent": "Phone numbers, profile names and message content.",
    },
]


class ConsentIn(BaseModel):
    purpose: ConsentPurpose
    action: ConsentAction
    channel: ConsentChannel
    evidence: str = Field(min_length=1, max_length=500)
    at: datetime
    wording_shown: str | None = Field(default=None, max_length=2000)
    message_id: UUID | None = None


class ConsentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    purpose: ConsentPurpose
    action: ConsentAction
    channel: str
    evidence: str
    message_id: UUID | None
    wording_shown: str | None
    recorded_by: str | None
    at: datetime
    created_at: datetime


class ErasureOut(BaseModel):
    delete: dict[str, int]
    redact: dict[str, int]
    keep: dict[str, str]
    erased: bool


class ProcessorIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    country: str = Field(min_length=2, max_length=80)
    purpose: str = Field(min_length=1, max_length=1000)
    data_sent: str = Field(min_length=1, max_length=1000)
    inpdp_authorisation_ref: str | None = Field(default=None, max_length=80)
    inpdp_authorised_on: date | None = None


class ProcessorChanges(BaseModel):
    country: str | None = Field(default=None, min_length=2, max_length=80)
    purpose: str | None = Field(default=None, min_length=1, max_length=1000)
    data_sent: str | None = Field(default=None, min_length=1, max_length=1000)
    inpdp_authorisation_ref: str | None = Field(default=None, max_length=80)
    inpdp_authorised_on: date | None = None


class ProcessorOut(ProcessorIn):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    updated_at: datetime


def _require(acting: Acting, roles: set[MemberRole], who: str) -> None:
    if acting.role not in roles:
        raise HTTPException(403, f"Only {who} can do this.")


@router.get("/customers/{customer_id}/consents")
async def list_consents(customer_id: UUID, acting: ActingFor) -> list[ConsentOut]:
    await owned(acting.session, Customer, customer_id, acting.agency_id, "customer")
    rows = await acting.session.scalars(
        select(ConsentEvent)
        .where(
            ConsentEvent.agency_id == acting.agency_id,
            ConsentEvent.customer_id == customer_id,
        )
        .order_by(ConsentEvent.at, ConsentEvent.created_at)
    )
    return [ConsentOut.model_validate(e) for e in rows]


@router.post("/customers/{customer_id}/consents", status_code=201)
async def add_consent(
    customer_id: UUID, body: ConsentIn, acting: ActingFor
) -> ConsentOut:
    customer = await owned(
        acting.session, Customer, customer_id, acting.agency_id, "customer"
    )
    if customer.erased_at is not None:
        raise HTTPException(409, "This customer was erased.")
    event = await record_consent(
        acting.session,
        acting.agency_id,
        customer_id,
        Change(**body.model_dump(), recorded_by=acting.user_id),
    )
    await acting.session.refresh(event)
    acting.audit(
        "consent.recorded",
        event.id,
        {
            "customer_id": str(customer_id),
            "purpose": body.purpose,
            "action": body.action,
        },
    )
    return ConsentOut.model_validate(event)


def _erasure_out(plan: ErasurePlan, erased: bool) -> ErasureOut:
    return ErasureOut(
        delete=plan.delete, redact=plan.redact, keep=plan.keep, erased=erased
    )


@router.get("/customers/{customer_id}/erasure")
async def preview_erasure(customer_id: UUID, acting: ActingFor) -> ErasureOut:
    """What an erasure would delete, redact and keep, before an owner or manager confirms it."""
    _require(acting, ADMINS, "an owner or a manager")
    await owned(acting.session, Customer, customer_id, acting.agency_id, "customer")
    found = await holdings(acting.session, acting.agency_id, customer_id)
    return _erasure_out(plan_erasure(found), erased=False)


@router.post("/customers/{customer_id}/erasure")
async def erase(customer_id: UUID, acting: ActingFor) -> ErasureOut:
    _require(acting, ADMINS, "an owner or a manager")
    customer = await owned(
        acting.session, Customer, customer_id, acting.agency_id, "customer"
    )
    if customer.erased_at is not None:
        raise HTTPException(409, "This customer is already erased.")
    plan = await erase_customer(
        acting.session, acting.agency_id, customer, acting.user_id
    )
    return _erasure_out(plan, erased=True)


async def seed_processors(session: AsyncSession, agency_id: UUID) -> None:
    await session.execute(
        insert(Processor)
        .values([{**p, "agency_id": agency_id} for p in DEFAULT_PROCESSORS])
        .on_conflict_do_nothing(constraint="uq_foreign_processors_agency_id_name")
    )


async def _processors(acting: Acting) -> list[Processor]:
    rows = await acting.session.scalars(
        select(Processor)
        .where(Processor.agency_id == acting.agency_id)
        .order_by(Processor.name)
    )
    return list(rows)


@router.get("/compliance/processors")
async def list_processors(acting: ActingFor) -> list[ProcessorOut]:
    return [ProcessorOut.model_validate(p) for p in await _processors(acting)]


@router.get("/compliance/processors/export")
async def export_processors(acting: ActingFor) -> Response:
    """The register as CSV, for the INPDP file and the agency's own records."""
    columns = list(ProcessorIn.model_fields)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    for p in await _processors(acting):
        writer.writerow([getattr(p, c) or "" for c in columns])
    return Response(
        out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="foreign-processors.csv"'
        },
    )


@router.post("/compliance/processors", status_code=201)
async def add_processor(body: ProcessorIn, acting: ActingFor) -> ProcessorOut:
    _require(acting, {MemberRole.OWNER}, "an owner")
    processor = Processor(agency_id=acting.agency_id, **body.model_dump())
    acting.session.add(processor)
    try:
        await acting.session.flush()
    except IntegrityError as error:
        raise HTTPException(409, "This provider is already in the register.") from error
    await acting.session.refresh(processor)
    acting.audit("processor.added", processor.id, body.model_dump(mode="json"))
    return ProcessorOut.model_validate(processor)


@router.patch("/compliance/processors/{processor_id}")
async def change_processor(
    processor_id: UUID, body: ProcessorChanges, acting: ActingFor
) -> ProcessorOut:
    _require(acting, {MemberRole.OWNER}, "an owner")
    processor = await owned(
        acting.session, Processor, processor_id, acting.agency_id, "provider"
    )
    changes = body.model_dump(exclude_unset=True)
    required = {"country", "purpose", "data_sent"}
    if any(changes.get(f, "") is None for f in required):
        raise HTTPException(422, "Country, purpose and data sent cannot be empty.")
    for field, value in changes.items():
        setattr(processor, field, value)
    await acting.session.flush()
    await acting.session.refresh(processor)
    acting.audit(
        "processor.changed",
        processor.id,
        body.model_dump(mode="json", exclude_unset=True),
    )
    return ProcessorOut.model_validate(processor)


@router.delete("/compliance/processors/{processor_id}", status_code=204)
async def remove_processor(processor_id: UUID, acting: ActingFor) -> None:
    _require(acting, {MemberRole.OWNER}, "an owner")
    processor = await owned(
        acting.session, Processor, processor_id, acting.agency_id, "provider"
    )
    await acting.session.delete(processor)
    acting.audit("processor.removed", processor.id, {"name": processor.name})
