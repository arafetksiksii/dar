import enum
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    ARRAY,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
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


class Deal(enum.StrEnum):
    SALE = "sale"
    RENT = "rent"


class PropertyKind(enum.StrEnum):
    APARTMENT = "apartment"
    HOUSE = "house"
    VILLA = "villa"
    STUDIO = "studio"
    DUPLEX = "duplex"
    LAND = "land"
    OFFICE = "office"
    SHOP = "shop"


class PropertyStatus(enum.StrEnum):
    DRAFT = "draft"
    AVAILABLE = "available"
    RESERVED = "reserved"
    RENTED = "rented"
    SOLD = "sold"
    WITHDRAWN = "withdrawn"


class Property(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    __tablename__ = "properties"
    __table_args__ = (
        UniqueConstraint("agency_id", "reference"),
        Index("ix_properties_agency_search", "agency_id", "status", "deal", "city"),
    )

    # The agency's own code for the listing, as written on its ads ("A-102").
    reference: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(Text)
    deal: Mapped[Deal] = mapped_column(pg_enum(Deal, "deal"))
    kind: Mapped[PropertyKind] = mapped_column(pg_enum(PropertyKind, "property_kind"))
    status: Mapped[PropertyStatus] = mapped_column(
        pg_enum(PropertyStatus, "property_status"), server_default=PropertyStatus.DRAFT
    )
    # Tunisian dinars carry 3 decimals (millimes). Monthly for rent, total for sale.
    price: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    city: Mapped[str] = mapped_column(Text)
    area: Mapped[str | None] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    rooms: Mapped[int | None]
    bathrooms: Mapped[int | None]
    surface_m2: Mapped[int | None]
    floor: Mapped[int | None]
    features: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    description: Mapped[str | None] = mapped_column(Text)
    # The agent in charge of it; any member may still work on it.
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    owner_id: Mapped[UUID | None] = mapped_column(ForeignKey("customers.id"))
    # How long a listing has sat in its status: stale-listing alerts count from here.
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set while let when the tenant is leaving: the day it frees up, so it can be offered early.
    available_on: Mapped[date | None] = mapped_column(Date)
