from datetime import time
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, available_timezones

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.agencies.models import MemberRole
from dar_api.modules.compliance.disclosure import KEYS
from dar_api.modules.customers.models import Language, Script
from dar_api.modules.settings.models import AgencySettings

router = APIRouter(prefix="/settings", tags=["settings"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Week = dict[Day, list[tuple[time, time]]]
OverdueDays = Annotated[
    list[Annotated[int, Field(ge=1, le=365)]], Field(min_length=1, max_length=10)
]


async def settings_of(session: AsyncSession, agency_id: UUID) -> AgencySettings:
    """The agency's row, created from the column defaults the first time anything reads it."""
    await session.execute(
        insert(AgencySettings)
        .values(agency_id=agency_id)
        .on_conflict_do_nothing(index_elements=["agency_id"])
    )
    found = await session.scalar(
        select(AgencySettings).where(AgencySettings.agency_id == agency_id)
    )
    assert found is not None  # just inserted or already there, in this transaction
    return found


def zone_of(settings: AgencySettings) -> ZoneInfo:
    return ZoneInfo(settings.time_zone)


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    time_zone: str
    working_hours: dict[str, Week]
    seller_fee_rate: Decimal
    buyer_fee_rate: Decimal
    management_fee_rate: Decimal
    rent_reminder_days_before: int
    rent_overdue_days: list[int]
    viewing_confirm_hours: int
    renewal_lead_days: int
    unanswered_minutes: int
    stale_listing_days: int
    lead_recovery_limit: int
    auto_rent_reminders: bool
    auto_viewing_reminders: bool
    auto_renewals: bool
    auto_lead_recovery: bool
    auto_unanswered_alerts: bool
    auto_stale_listings: bool
    channel_language: Language
    channel_script: Script
    ai_disclosure: dict[str, str]
    lead_retention_days: int


class SettingsChanges(BaseModel):
    # Days before rent is due for the reminder, and days after it for each overdue notice.
    rent_reminder_days_before: Annotated[int, Field(ge=0, le=60)] | None = None
    rent_overdue_days: OverdueDays | None = None
    viewing_confirm_hours: Annotated[int, Field(ge=1, le=168)] | None = None
    renewal_lead_days: Annotated[int, Field(ge=1, le=365)] | None = None
    unanswered_minutes: Annotated[int, Field(ge=5, le=10_080)] | None = None
    stale_listing_days: Annotated[int, Field(ge=1, le=365)] | None = None
    lead_recovery_limit: Annotated[int, Field(ge=1, le=50)] | None = None
    auto_rent_reminders: bool | None = None
    auto_viewing_reminders: bool | None = None
    auto_renewals: bool | None = None
    auto_lead_recovery: bool | None = None
    auto_unanswered_alerts: bool | None = None
    auto_stale_listings: bool | None = None
    time_zone: str | None = None
    # Replaces the whole map: "default" for everyone, a member's user id for their own week.
    working_hours: dict[str, Week] | None = None
    seller_fee_rate: Rate | None = None
    buyer_fee_rate: Rate | None = None
    management_fee_rate: Rate | None = None
    channel_language: Language | None = None
    channel_script: Script | None = None
    # Replaces the agency's own lines; keys are fr, en, ar, tn_derja_arabic, tn_derja_latin.
    ai_disclosure: (
        dict[str, Annotated[str, Field(min_length=1, max_length=300)]] | None
    ) = None
    lead_retention_days: Annotated[int, Field(ge=30, le=3650)] | None = None

    @field_validator("ai_disclosure")
    @classmethod
    def known_languages(cls, lines: dict[str, str] | None) -> dict[str, str] | None:
        unknown = set(lines or {}) - KEYS
        if unknown:
            raise ValueError(f"unknown language keys: {', '.join(sorted(unknown))}")
        return lines

    @field_validator("time_zone")
    @classmethod
    def known_zone(cls, zone: str | None) -> str | None:
        if zone is not None and zone not in available_timezones():
            raise ValueError("unknown time zone")
        return zone

    @field_validator("working_hours")
    @classmethod
    def ordered_windows(cls, hours: dict[str, Week] | None) -> dict[str, Week] | None:
        for week in (hours or {}).values():
            for windows in week.values():
                if any(start >= end for start, end in windows):
                    raise ValueError("each window must start before it ends")
        return hours


@router.get("")
async def read_settings(acting: ActingFor) -> SettingsOut:
    return SettingsOut.model_validate(
        await settings_of(acting.session, acting.agency_id)
    )


@router.patch("")
async def change_settings(body: SettingsChanges, acting: ActingFor) -> SettingsOut:
    if acting.role not in ADMINS:
        raise HTTPException(403, "Only an owner or a manager changes the settings.")
    row = await settings_of(acting.session, acting.agency_id)
    as_json = body.model_dump(mode="json", exclude_unset=True, exclude_none=True)
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        # Hours go in as JSON text pairs; rates stay Decimal for the numeric columns.
        setattr(row, field, as_json[field] if field == "working_hours" else value)
    await acting.session.flush()
    await acting.session.refresh(row)
    acting.audit("settings.changed", acting.agency_id, as_json)
    return SettingsOut.model_validate(row)
