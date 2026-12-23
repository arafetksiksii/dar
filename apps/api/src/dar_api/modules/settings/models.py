from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import Base, UpdatedMixin

# The defaults live in the column definitions, so a new agency's row starts from them and an
# agency changes its own values; the code never assumes a rate.
DEFAULT_HOURS = (
    '{"default": {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]],'
    ' "wed": [["09:00", "18:00"]], "thu": [["09:00", "18:00"]],'
    ' "fri": [["09:00", "18:00"]], "sat": [["09:00", "13:00"]], "sun": []}}'
)


class AgencySettings(Base, UpdatedMixin):
    """One row per agency: its time zone, working hours and the fee rates it charges by default."""

    __tablename__ = "agency_settings"

    agency_id: Mapped[UUID] = mapped_column(
        ForeignKey("agencies.id", ondelete="CASCADE"), primary_key=True
    )
    time_zone: Mapped[str] = mapped_column(Text, server_default="Africa/Tunis")
    # {"default": week, "<user id>": week}; a week maps "mon".."sun" to [["09:00", "18:00"], ...].
    working_hours: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text(f"'{DEFAULT_HOURS}'::jsonb")
    )
    # Percentages of the agreed price. Market practice is 3% from the seller, 2% from the buyer.
    seller_fee_rate: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), server_default="3.000"
    )
    buyer_fee_rate: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), server_default="2.000"
    )
    # Percentage of rent collected that the agency keeps for managing a let.
    management_fee_rate: Mapped[Decimal] = mapped_column(
        Numeric(6, 3), server_default="0.000"
    )
