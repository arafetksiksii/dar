import enum
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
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
from dar_api.modules.rentals.models import Money, PaymentMethod


class SaleStage(enum.StrEnum):
    OFFER = "offer"
    PROMISE = "promise"  # promesse de vente signed
    DEED = "deed"  # acte at the notary
    CLOSED = "closed"
    FALLEN_THROUGH = "fallen_through"


class FeePayer(enum.StrEnum):
    SELLER = "seller"
    BUYER = "buyer"
    OWNER = "owner"
    TENANT = "tenant"


class FeeBasis(enum.StrEnum):
    PERCENT = "percent"  # of the sale price, or of the monthly rent for a let (100: one month)
    FIXED = "fixed"


class Sale(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    __tablename__ = "sales"
    __table_args__ = (
        CheckConstraint("agreed_price > 0", name="positive_price"),
        Index("ix_sales_agency_stage", "agency_id", "stage", "stage_changed_at"),
    )

    property_id: Mapped[UUID] = mapped_column(ForeignKey("properties.id"), index=True)
    buyer_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    seller_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    agreed_price: Mapped[Decimal] = mapped_column(Money)
    stage: Mapped[SaleStage] = mapped_column(
        pg_enum(SaleStage, "sale_stage"), server_default=SaleStage.OFFER
    )
    # When the deal last moved, so a deal stuck in a stage can be found.
    stage_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Fee(Base, IdMixin, AgencyOwned, CreatedMixin):
    """What the agency charges one party on one sale or lease: a commission or an agency fee."""

    __tablename__ = "fees"
    __table_args__ = (
        CheckConstraint("num_nonnulls(sale_id, lease_id) = 1", name="one_deal"),
        CheckConstraint(
            "(basis = 'percent') = (rate IS NOT NULL)", name="rate_when_percent"
        ),
        CheckConstraint("amount >= 0", name="amount"),
    )

    sale_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sales.id", ondelete="CASCADE"), index=True
    )
    lease_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("leases.id", ondelete="CASCADE"), index=True
    )
    payer: Mapped[FeePayer] = mapped_column(pg_enum(FeePayer, "fee_payer"))
    basis: Mapped[FeeBasis] = mapped_column(pg_enum(FeeBasis, "fee_basis"))
    rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    # Always stored, worked out from the rate when there is one, so reports add plain amounts.
    amount: Mapped[Decimal] = mapped_column(Money)
    due_on: Mapped[date] = mapped_column(Date)
    label: Mapped[str | None] = mapped_column(String(120))


class Expense(Base, IdMixin, AgencyOwned, CreatedMixin):
    __tablename__ = "expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive"),
        Index("ix_expenses_agency_spent", "agency_id", "spent_on"),
    )

    category: Mapped[str] = mapped_column(String(40))  # "repairs", "advertising", ...
    amount: Mapped[Decimal] = mapped_column(Money)
    spent_on: Mapped[date] = mapped_column(Date)
    method: Mapped[PaymentMethod] = mapped_column(
        pg_enum(PaymentMethod, "payment_method")
    )
    property_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("properties.id"), index=True
    )
    # Spent for the owner (a plumber at their flat): it comes off their statement.
    charged_to_owner: Mapped[bool] = mapped_column(server_default=text("false"))
    description: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class OwnerStatement(Base, IdMixin, AgencyOwned):
    """An owner's month, frozen when issued: the app role may add a statement, never change one."""

    __tablename__ = "owner_statements"
    __table_args__ = (UniqueConstraint("agency_id", "owner_id", "month"),)

    owner_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    month: Mapped[date] = mapped_column(Date)  # its first day
    figures: Mapped[dict[str, Any]] = mapped_column(JSONB)
    net_due: Mapped[Decimal] = mapped_column(Money)
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    issued_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
