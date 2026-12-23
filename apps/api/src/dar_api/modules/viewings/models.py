import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)


class ViewingStatus(enum.StrEnum):
    SCHEDULED = "scheduled"
    CONFIRMED = "confirmed"
    DONE = "done"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class ViewingOutcome(enum.StrEnum):
    INTERESTED = "interested"
    NOT_INTERESTED = "not_interested"
    OFFER = "offer"


class Viewing(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """A visit of one property by one customer with one agent.

    The migration adds `no_double_booking`, an exclusion constraint: one agent's live viewings in
    one agency never overlap, however many requests race to book them.
    """

    __tablename__ = "viewings"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        Index("ix_viewings_agency_starts", "agency_id", "starts_at"),
    )

    property_id: Mapped[UUID] = mapped_column(ForeignKey("properties.id"), index=True)
    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[ViewingStatus] = mapped_column(
        pg_enum(ViewingStatus, "viewing_status"),
        server_default=ViewingStatus.SCHEDULED,
    )
    outcome: Mapped[ViewingOutcome | None] = mapped_column(
        pg_enum(ViewingOutcome, "viewing_outcome")
    )
    feedback: Mapped[str | None] = mapped_column(Text)
