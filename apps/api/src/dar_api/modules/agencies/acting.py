"""The agency a request acts for: named by the X-Agency-Id header, checked against membership."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agencies.auth import CurrentUser
from dar_api.modules.agencies.models import Member, MemberRole
from dar_api.modules.audit.log import record


@dataclass(frozen=True)
class Acting:
    session: AsyncSession
    user_id: str
    agency_id: UUID
    role: MemberRole

    def audit(self, action: str, entity_id: UUID, changes: dict[str, object]) -> None:
        record(
            self.session,
            agency_id=self.agency_id,
            actor_id=self.user_id,
            action=action,
            entity_id=entity_id,
            changes=changes,
        )


async def acting(
    user_id: CurrentUser, x_agency_id: Annotated[UUID, Header()]
) -> AsyncIterator[Acting]:
    async with scoped_session(user_id=user_id, agency_id=x_agency_id) as session:
        role = await session.scalar(
            select(Member.role).where(
                Member.agency_id == x_agency_id, Member.user_id == user_id
            )
        )
        if role is None:
            # Not "forbidden": a stranger must not learn that the agency exists.
            raise HTTPException(404, "No such agency.")
        yield Acting(session, user_id, x_agency_id, role)


ActingFor = Annotated[Acting, Depends(acting)]
