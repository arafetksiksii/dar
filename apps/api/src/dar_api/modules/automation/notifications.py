"""Staff notifications: every workflow writes here, and the dashboard lists and marks them read."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.automation.models import Notification, NotificationKind

router = APIRouter(prefix="/notifications", tags=["notifications"])


async def notify(
    session: AsyncSession,
    agency_id: UUID,
    *,
    kind: NotificationKind,
    title: str,
    body: str,
    key: str,
    link: str | None = None,
    user_id: str | None = None,
) -> None:
    """Once per key: a job that runs again, or runs every hour, never repeats an alert."""
    await session.execute(
        insert(Notification)
        .values(
            agency_id=agency_id,
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            link=link,
            key=key,
        )
        .on_conflict_do_nothing(constraint="uq_notifications_agency_id_key")
    )


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: str | None
    kind: str
    title: str
    body: str
    link: str | None
    read_at: datetime | None
    created_at: datetime


class ReadOut(BaseModel):
    read: int


def _visible_to(acting: ActingFor) -> tuple[ColumnElement[bool], ...]:
    # The member's own and the team's; a colleague's personal alerts stay theirs.
    return (
        Notification.agency_id == acting.agency_id,
        or_(Notification.user_id.is_(None), Notification.user_id == acting.user_id),
    )


@router.get("")
async def list_notifications(
    acting: ActingFor,
    unread: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[NotificationOut]:
    query = select(Notification).where(*_visible_to(acting))
    if unread:
        query = query.where(Notification.read_at.is_(None))
    rows = await acting.session.scalars(
        query.order_by(Notification.created_at.desc()).limit(limit)
    )
    return [NotificationOut.model_validate(n) for n in rows]


@router.post("/{notification_id}/read")
async def mark_read(notification_id: UUID, acting: ActingFor) -> NotificationOut:
    found = await acting.session.scalar(
        select(Notification).where(
            Notification.id == notification_id, *_visible_to(acting)
        )
    )
    if found is None:
        raise HTTPException(404, "No such notification.")
    if found.read_at is None:
        found.read_at = func.now()
        await acting.session.flush()
        await acting.session.refresh(found)
    return NotificationOut.model_validate(found)


@router.post("/read")
async def mark_all_read(acting: ActingFor) -> ReadOut:
    result = await acting.session.execute(
        update(Notification)
        .where(*_visible_to(acting), Notification.read_at.is_(None))
        .values(read_at=func.now())
    )
    return ReadOut(read=result.rowcount)  # type: ignore[attr-defined]
