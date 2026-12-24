"""AML for sales (Ministry of Commerce order of 26 January 2026): KYC, screening, suspicions.

Every member may capture KYC and raise a suspicion. Only owners, managers and the compliance
officer read the suspicion register; row-level security enforces the same in Postgres.
"""

import uuid
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from dar_api.core.lookup import owned
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.agencies.models import Member, MemberRole
from dar_api.modules.compliance.models import (
    IdentityDocument,
    KycRecord,
    SaleParty,
    Screening,
    Suspicion,
    SuspicionStatus,
)
from dar_api.modules.compliance.screening import current_screener
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance.models import Sale

router = APIRouter(prefix="/aml", tags=["aml"])

Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]  # ISO 3166 alpha-2


class BeneficialOwner(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    nationality: Country
    document_type: IdentityDocument
    document_number: str = Field(min_length=3, max_length=40)
    share_percent: float = Field(gt=0, le=100)


class KycIn(BaseModel):
    sale_id: UUID
    customer_id: UUID
    party: SaleParty
    document_type: IdentityDocument
    document_number: str = Field(min_length=3, max_length=40)
    nationality: Country
    address: str = Field(min_length=3, max_length=500)
    is_company: bool = False
    company_name: str | None = Field(default=None, max_length=200)
    beneficial_owners: list[BeneficialOwner] = Field(
        default_factory=list, max_length=20
    )
    pep: bool = False

    @model_validator(mode="after")
    def company_names_owners(self) -> "KycIn":
        if self.is_company and not (self.company_name and self.beneficial_owners):
            raise ValueError(
                "A company names itself and at least one beneficial owner."
            )
        return self


class ScreeningOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: str
    lists: list[str]
    names: list[str]
    hit: bool
    matches: list[dict[str, object]]
    screened_by: str
    created_at: datetime


class KycOut(KycIn):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    recorded_by: str
    retain_until: date
    created_at: datetime
    screenings: list[ScreeningOut] = Field(default_factory=list)


class SuspicionIn(BaseModel):
    sale_id: UUID | None = None
    customer_id: UUID | None = None
    reason: str = Field(min_length=10, max_length=5000)


class SuspicionRaised(BaseModel):
    """All the raiser gets back: they may not be allowed to read the register."""

    id: UUID


class SuspicionChanges(BaseModel):
    status: SuspicionStatus | None = None
    reported_to_ctaf_at: datetime | None = None


class SuspicionOut(SuspicionIn):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    raised_by: str
    status: SuspicionStatus
    reviewed_by: str | None
    reported_to_ctaf_at: datetime | None
    created_at: datetime
    updated_at: datetime


async def _check_party(acting: Acting, body: KycIn) -> Customer:
    sale = await owned(acting.session, Sale, body.sale_id, acting.agency_id, "sale")
    customer = await owned(
        acting.session, Customer, body.customer_id, acting.agency_id, "customer"
    )
    party_id = sale.buyer_id if body.party is SaleParty.BUYER else sale.seller_id
    if party_id != customer.id:
        raise HTTPException(422, f"This customer is not the sale's {body.party}.")
    return customer


async def _screen(acting: Acting, record: KycRecord, subject: str) -> Screening:
    names = [subject, *(o["full_name"] for o in record.beneficial_owners)]
    outcome = await current_screener().screen(names)
    screening = Screening(
        agency_id=acting.agency_id,
        kyc_record_id=record.id,
        provider=outcome.provider,
        lists=outcome.lists,
        names=names,
        hit=outcome.hit,
        matches=outcome.matches,
        screened_by=acting.user_id,
    )
    acting.session.add(screening)
    await acting.session.flush()
    await acting.session.refresh(screening)
    acting.audit(
        "kyc.screened",
        screening.id,
        {"kyc_record_id": str(record.id), "hit": outcome.hit},
    )
    return screening


async def _out(acting: Acting, record: KycRecord) -> KycOut:
    screenings = await acting.session.scalars(
        select(Screening)
        .where(
            Screening.agency_id == acting.agency_id,
            Screening.kyc_record_id == record.id,
        )
        .order_by(Screening.created_at)
    )
    out = KycOut.model_validate(record)
    out.screenings = [ScreeningOut.model_validate(s) for s in screenings]
    return out


@router.post("/kyc", status_code=201)
async def record_kyc(body: KycIn, acting: ActingFor) -> KycOut:
    """Records the party's identity and screens them, and any beneficial owners, at once."""
    customer = await _check_party(acting, body)
    record = KycRecord(
        agency_id=acting.agency_id,
        recorded_by=acting.user_id,
        **body.model_dump(),
    )
    acting.session.add(record)
    await acting.session.flush()
    await acting.session.refresh(record)
    # Ids only: the audit log is not a second copy of identity documents.
    acting.audit(
        "kyc.recorded",
        record.id,
        {"sale_id": str(body.sale_id), "customer_id": str(body.customer_id)},
    )
    await _screen(acting, record, body.company_name or customer.full_name)
    return await _out(acting, record)


@router.get("/kyc")
async def list_kyc(
    acting: ActingFor,
    sale_id: UUID | None = None,
    customer_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[KycOut]:
    query = select(KycRecord).where(KycRecord.agency_id == acting.agency_id)
    if sale_id:
        query = query.where(KycRecord.sale_id == sale_id)
    if customer_id:
        query = query.where(KycRecord.customer_id == customer_id)
    rows = await acting.session.scalars(
        query.order_by(KycRecord.created_at.desc()).limit(limit)
    )
    return [await _out(acting, r) for r in rows.all()]


@router.post("/kyc/{kyc_id}/screenings", status_code=201)
async def rescreen(kyc_id: UUID, acting: ActingFor) -> ScreeningOut:
    """Ongoing monitoring: screens the record again against today's lists."""
    record = await owned(
        acting.session, KycRecord, kyc_id, acting.agency_id, "KYC record"
    )
    customer = await owned(
        acting.session, Customer, record.customer_id, acting.agency_id, "customer"
    )
    screening = await _screen(acting, record, record.company_name or customer.full_name)
    return ScreeningOut.model_validate(screening)


async def _reviewer(acting: Acting) -> None:
    if acting.role in (MemberRole.OWNER, MemberRole.MANAGER):
        return
    officer = await acting.session.scalar(
        select(Member.compliance_officer).where(
            Member.agency_id == acting.agency_id, Member.user_id == acting.user_id
        )
    )
    if not officer:
        raise HTTPException(
            403,
            "Only an owner, a manager or the compliance officer reads the register.",
        )


@router.post("/suspicions", status_code=201)
async def raise_suspicion(body: SuspicionIn, acting: ActingFor) -> SuspicionRaised:
    if body.sale_id:
        await owned(acting.session, Sale, body.sale_id, acting.agency_id, "sale")
    if body.customer_id:
        await owned(
            acting.session, Customer, body.customer_id, acting.agency_id, "customer"
        )
    # The id is made here: RETURNING would need read access the raiser may not have.
    suspicion_id = uuid.uuid4()
    await acting.session.execute(
        insert(Suspicion).values(
            id=suspicion_id,
            agency_id=acting.agency_id,
            raised_by=acting.user_id,
            **body.model_dump(),
        )
    )
    acting.audit("suspicion.raised", suspicion_id, {})
    return SuspicionRaised(id=suspicion_id)


@router.get("/suspicions")
async def list_suspicions(
    acting: ActingFor,
    status: SuspicionStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SuspicionOut]:
    await _reviewer(acting)
    query = select(Suspicion).where(Suspicion.agency_id == acting.agency_id)
    if status:
        query = query.where(Suspicion.status == status)
    rows = await acting.session.scalars(
        query.order_by(Suspicion.created_at.desc()).limit(limit)
    )
    return [SuspicionOut.model_validate(s) for s in rows]


@router.patch("/suspicions/{suspicion_id}")
async def review_suspicion(
    suspicion_id: UUID, body: SuspicionChanges, acting: ActingFor
) -> SuspicionOut:
    await _reviewer(acting)
    suspicion = await owned(
        acting.session, Suspicion, suspicion_id, acting.agency_id, "suspicion"
    )
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] is None:
        raise HTTPException(422, "The status cannot be empty.")
    for field, value in changes.items():
        setattr(suspicion, field, value)
    if suspicion.reported_to_ctaf_at and suspicion.status is SuspicionStatus.OPEN:
        suspicion.status = SuspicionStatus.REPORTED
    suspicion.reviewed_by = acting.user_id
    await acting.session.flush()
    await acting.session.refresh(suspicion)
    acting.audit(
        "suspicion.reviewed",
        suspicion.id,
        body.model_dump(mode="json", exclude_unset=True),
    )
    return SuspicionOut.model_validate(suspicion)
