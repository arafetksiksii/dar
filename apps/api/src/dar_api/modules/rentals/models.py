import enum
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)

Money = Numeric(14, 3)  # dinars to the millime


class LeaseStatus(enum.StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ENDING = "ending"  # notice given, not yet over
    ENDED = "ended"
    RENEWED = "renewed"  # carried on by the lease that renewed it


class RenewalAnswer(enum.StrEnum):
    RENEW = "renew"
    LEAVING = "leaving"
    UNDECIDED = "undecided"


class PaymentMethod(enum.StrEnum):
    CASH = "cash"
    CHEQUE = "cheque"
    TRANSFER = "transfer"
    FLOUCI = "flouci"
    KONNECT = "konnect"
    D17 = "d17"


class PaymentPurpose(enum.StrEnum):
    RENT = "rent"
    DEPOSIT = "deposit"  # received and held for the tenant
    DEPOSIT_RETURN = "deposit_return"  # paid back out of what is held
    FEE = "fee"
    SALE = "sale"
    OTHER = "other"


class Lease(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    __tablename__ = "leases"
    __table_args__ = (
        CheckConstraint("ends_on > starts_on", name="ends_after_start"),
        CheckConstraint("payment_day BETWEEN 1 AND 31", name="payment_day_in_month"),
        CheckConstraint("monthly_rent > 0 AND deposit >= 0", name="amounts"),
        Index("ix_leases_agency_status_ends", "agency_id", "status", "ends_on"),
    )

    property_id: Mapped[UUID] = mapped_column(ForeignKey("properties.id"), index=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    starts_on: Mapped[date] = mapped_column(Date)
    ends_on: Mapped[date] = mapped_column(Date)  # the last day of the let, included
    monthly_rent: Mapped[Decimal] = mapped_column(Money)
    deposit: Mapped[Decimal] = mapped_column(Money, server_default="0")
    # The day of the month rent falls due; 31 means the last day of shorter months.
    payment_day: Mapped[int] = mapped_column(SmallInteger)
    # Copied from the agency's settings when the lease is written, so later changes do not
    # rewrite past statements.
    management_fee_rate: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    status: Mapped[LeaseStatus] = mapped_column(
        pg_enum(LeaseStatus, "lease_status"), server_default=LeaseStatus.DRAFT
    )
    notice_on: Mapped[date | None] = mapped_column(Date)
    renews_id: Mapped[UUID | None] = mapped_column(ForeignKey("leases.id"))
    # The renewal workflow's state: when the tenant was asked, and what they answered.
    renewal_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    renewal_answer: Mapped[RenewalAnswer | None] = mapped_column(
        pg_enum(RenewalAnswer, "renewal_answer")
    )


class RentDue(Base, IdMixin, AgencyOwned):
    """One line of a lease's rent schedule, written when the lease becomes active."""

    __tablename__ = "rent_dues"
    __table_args__ = (
        UniqueConstraint("lease_id", "period_start"),
        Index("ix_rent_dues_agency_due", "agency_id", "due_on"),
    )

    lease_id: Mapped[UUID] = mapped_column(ForeignKey("leases.id", ondelete="CASCADE"))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    due_on: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money)


class Payment(Base, IdMixin, AgencyOwned, CreatedMixin):
    """Money in or out, as it happened. The app role may only add rows: a mistake is reversed by
    another payment, so the record of what was said to have been paid never changes."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive"),
        # The 2026 Finance Law: cash above the limit names who paid it.
        CheckConstraint(
            "NOT cash_over_limit OR (payer_name IS NOT NULL AND payer_document IS NOT NULL)",
            name="large_cash_names_payer",
        ),
        Index("ix_payments_agency_paid", "agency_id", "paid_at"),
    )

    purpose: Mapped[PaymentPurpose] = mapped_column(
        pg_enum(PaymentPurpose, "payment_purpose")
    )
    amount: Mapped[Decimal] = mapped_column(Money)
    method: Mapped[PaymentMethod] = mapped_column(
        pg_enum(PaymentMethod, "payment_method")
    )
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reference: Mapped[str | None] = mapped_column(String(120))  # cheque or transfer no.
    recorded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    lease_id: Mapped[UUID | None] = mapped_column(ForeignKey("leases.id"), index=True)
    rent_due_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rent_dues.id"), index=True
    )
    sale_id: Mapped[UUID | None] = mapped_column(ForeignKey("sales.id"), index=True)
    fee_id: Mapped[UUID | None] = mapped_column(ForeignKey("fees.id"), index=True)
    payer_id: Mapped[UUID | None] = mapped_column(ForeignKey("customers.id"))
    cash_over_limit: Mapped[bool] = mapped_column(server_default=text("false"))
    # Who handed over the cash, as on their ID (CIN or passport); kept for the declaration.
    payer_name: Mapped[str | None] = mapped_column(Text)
    payer_document: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)
