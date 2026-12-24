"""The compliance records: the consent ledger, AML (KYC, screenings, suspicions) and the register
of foreign providers personal data is sent to."""

import enum
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)

# The AML order of 26 January 2026 keeps due-diligence records for 10 years.
AML_RETENTION = text("(CURRENT_DATE + INTERVAL '10 years')::date")


class ConsentPurpose(enum.StrEnum):
    MARKETING = "marketing"
    SERVICE = "service"


class ConsentAction(enum.StrEnum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


class SaleParty(enum.StrEnum):
    BUYER = "buyer"
    SELLER = "seller"


class IdentityDocument(enum.StrEnum):
    CIN = "cin"
    PASSPORT = "passport"
    RESIDENCE_PERMIT = "residence_permit"
    COMPANY_REGISTRATION = "company_registration"  # registre national des entreprises


class SuspicionStatus(enum.StrEnum):
    OPEN = "open"
    REPORTED = "reported"  # filed with the CTAF by a person
    DISMISSED = "dismissed"


class ConsentEvent(Base, IdMixin, AgencyOwned, CreatedMixin):
    """One grant or withdrawal, with its proof. The app role may only add rows (Law 2004-63 Art. 30)."""

    __tablename__ = "consent_events"
    __table_args__ = (
        Index("ix_consent_events_agency_customer", "agency_id", "customer_id", "at"),
    )

    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"))
    purpose: Mapped[ConsentPurpose] = mapped_column(
        pg_enum(ConsentPurpose, "consent_purpose")
    )
    action: Mapped[ConsentAction] = mapped_column(
        pg_enum(ConsentAction, "consent_action")
    )
    channel: Mapped[str] = mapped_column(String(20))  # "whatsapp", "email", "form"
    # The proof: a message id, a signed form's reference, or who entered it.
    evidence: Mapped[str] = mapped_column(Text)
    message_id: Mapped[UUID | None] = mapped_column(ForeignKey("messages.id"))
    wording_shown: Mapped[str | None] = mapped_column(Text)
    # Null when the customer acted themselves (a STOP on WhatsApp).
    recorded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KycRecord(Base, IdMixin, AgencyOwned, CreatedMixin):
    """Due diligence on one party to a sale. Insert-only: a correction is a newer record."""

    __tablename__ = "kyc_records"
    __table_args__ = (
        CheckConstraint(
            "NOT is_company OR (company_name IS NOT NULL"
            " AND jsonb_array_length(beneficial_owners) > 0)",
            name="company_names_owners",
        ),
        Index("ix_kyc_records_agency_sale", "agency_id", "sale_id"),
        Index("ix_kyc_records_agency_customer", "agency_id", "customer_id"),
    )

    sale_id: Mapped[UUID] = mapped_column(ForeignKey("sales.id"))
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"))
    party: Mapped[SaleParty] = mapped_column(pg_enum(SaleParty, "sale_party"))
    document_type: Mapped[IdentityDocument] = mapped_column(
        pg_enum(IdentityDocument, "identity_document")
    )
    document_number: Mapped[str] = mapped_column(String(40))
    nationality: Mapped[str] = mapped_column(String(2))  # ISO 3166 alpha-2
    address: Mapped[str] = mapped_column(Text)
    is_company: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    company_name: Mapped[str | None] = mapped_column(Text)
    # [{"full_name", "nationality", "document_type", "document_number", "share_percent"}]
    beneficial_owners: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    pep: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    recorded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    retain_until: Mapped[date] = mapped_column(Date, server_default=AML_RETENTION)


class Screening(Base, IdMixin, AgencyOwned, CreatedMixin):
    """One check of a KYC record's names against the sanctions lists, as the provider answered."""

    __tablename__ = "sanctions_screenings"
    __table_args__ = (
        Index("ix_sanctions_screenings_agency_kyc", "agency_id", "kyc_record_id"),
    )

    kyc_record_id: Mapped[UUID] = mapped_column(ForeignKey("kyc_records.id"))
    provider: Mapped[str] = mapped_column(String(40))
    lists: Mapped[list[str]] = mapped_column(JSONB)
    names: Mapped[list[str]] = mapped_column(JSONB)
    hit: Mapped[bool] = mapped_column(Boolean)
    matches: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    screened_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    retain_until: Mapped[date] = mapped_column(Date, server_default=AML_RETENTION)


class Suspicion(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """The suspicion register: never shown to the customer, read only by reviewers (no tipping off)."""

    __tablename__ = "suspicions"
    __table_args__ = (Index("ix_suspicions_agency_status", "agency_id", "status"),)

    sale_id: Mapped[UUID | None] = mapped_column(ForeignKey("sales.id"))
    customer_id: Mapped[UUID | None] = mapped_column(ForeignKey("customers.id"))
    raised_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[SuspicionStatus] = mapped_column(
        pg_enum(SuspicionStatus, "suspicion_status"),
        server_default=SuspicionStatus.OPEN,
    )
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reported_to_ctaf_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    retain_until: Mapped[date] = mapped_column(Date, server_default=AML_RETENTION)


class Processor(Base, IdMixin, AgencyOwned, UpdatedMixin):
    """A foreign provider personal data goes to: each is a transfer under Law 2004-63 Art. 52."""

    __tablename__ = "foreign_processors"
    __table_args__ = (UniqueConstraint("agency_id", "name"),)

    name: Mapped[str] = mapped_column(String(80))
    country: Mapped[str] = mapped_column(String(80))
    purpose: Mapped[str] = mapped_column(Text)
    data_sent: Mapped[str] = mapped_column(Text)
    inpdp_authorisation_ref: Mapped[str | None] = mapped_column(String(80))
    inpdp_authorised_on: Mapped[date | None] = mapped_column(Date)
