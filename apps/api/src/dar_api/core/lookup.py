from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.models import Base


async def owned[T: Base](
    session: AsyncSession, model: type[T], row_id: UUID, agency_id: UUID, what: str
) -> T:
    """One of the agency's rows, or 404: another agency's id must look exactly like a missing one.

    Foreign keys skip row-level security, so every id a request names is looked up here first.
    """
    columns = model.__table__.c
    found = await session.scalar(
        select(model).where(columns.id == row_id, columns.agency_id == agency_id)
    )
    if found is None:
        raise HTTPException(404, f"No such {what}.")
    return found
