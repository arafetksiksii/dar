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
from dar_api.modules.settings.models import AgencySettings

router = APIRouter(prefix="/settings", tags=["settings"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}
Rate = Annotated[Decimal, Field(ge=0, le=100, max_digits=6, decimal_places=3)]
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Week = dict[Day, list[tuple[time, time]]]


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


class SettingsChanges(BaseModel):
    time_zone: str | None = None
    # Replaces the whole map: "default" for everyone, a member's user id for their own week.
    working_hours: dict[str, Week] | None = None
    seller_fee_rate: Rate | None = None
    buyer_fee_rate: Rate | None = None
    management_fee_rate: Rate | None = None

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
