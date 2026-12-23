"""Every query runs inside one agency's transaction; Postgres row-level security does the filtering.

The two settings are transaction-local (`set_config(..., true)`), so a pooled connection never
carries one agency's id into the next request.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.db import SessionLocal


async def scope(session: AsyncSession, *, user_id: str, agency_id: UUID | None) -> None:
    """Sets who is acting and for which agency, for the rest of the current transaction."""
    await session.execute(
        select(
            func.set_config("app.user_id", user_id, True),
            func.set_config("app.agency_id", str(agency_id) if agency_id else "", True),
        )
    )


@asynccontextmanager
async def scoped_session(
    *, user_id: str, agency_id: UUID | None
) -> AsyncIterator[AsyncSession]:
    """One transaction, committed on success and rolled back on any error."""
    async with SessionLocal() as session, session.begin():
        await scope(session, user_id=user_id, agency_id=agency_id)
        yield session
