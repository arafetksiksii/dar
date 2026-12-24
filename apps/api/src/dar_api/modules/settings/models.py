from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import ARRAY, ForeignKey, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import Base, UpdatedMixin, pg_enum
from dar_api.modules.customers.models import Language, Script

# The defaults live in the column definitions, so a new agency's row starts from them and an
# agency changes its own values; the code never assumes a rate.
DEFAULT_HOURS = (
    '{"default": {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]],'
    ' "wed": [["09:00", "18:00"]], "thu": [["09:00", "18:00"]],'
    ' "fri": [["09:00", "18:00"]], "sat": [["09:00", "13:00"]], "sun": []}}'
)


class AgencySettings(Base, UpdatedMixin):
    """One row per agency: time zone, hours, default fee rates, and when Dar acts by itself."""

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
    # Proactive work: lead times, then one switch per workflow. Every switch starts on, because
    # Dar acts by itself unless the agency says otherwise.
    rent_reminder_days_before: Mapped[int] = mapped_column(Integer, server_default="7")
    rent_overdue_days: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), server_default="{3,10,30}"
    )
    viewing_confirm_hours: Mapped[int] = mapped_column(Integer, server_default="12")
    renewal_lead_days: Mapped[int] = mapped_column(Integer, server_default="60")
    unanswered_minutes: Mapped[int] = mapped_column(Integer, server_default="30")
    stale_listing_days: Mapped[int] = mapped_column(Integer, server_default="30")
    lead_recovery_limit: Mapped[int] = mapped_column(Integer, server_default="5")
    auto_rent_reminders: Mapped[bool] = mapped_column(server_default=text("true"))
    auto_viewing_reminders: Mapped[bool] = mapped_column(server_default=text("true"))
    auto_renewals: Mapped[bool] = mapped_column(server_default=text("true"))
    auto_lead_recovery: Mapped[bool] = mapped_column(server_default=text("true"))
    auto_unanswered_alerts: Mapped[bool] = mapped_column(server_default=text("true"))
    auto_stale_listings: Mapped[bool] = mapped_column(server_default=text("true"))
    # The language of public posts, listings and ads; Derja goes through the OpenAI step.
    channel_language: Mapped[Language] = mapped_column(
        pg_enum(Language, "language"), server_default=Language.FR
    )
    # The script Derja copy is written in.
    channel_script: Mapped[Script] = mapped_column(
        pg_enum(Script, "script"), server_default=Script.ARABIC
    )
    # The agency's own AI disclosure lines by language key; a missing key uses Dar's default.
    ai_disclosure: Mapped[dict[str, str]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    # A lead with no deal, lease or AML record is erased after this many days without activity.
    lead_retention_days: Mapped[int] = mapped_column(Integer, server_default="730")
