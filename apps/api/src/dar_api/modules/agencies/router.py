from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from dar_api.core.tenancy import scope, scoped_session
from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.agencies.auth import CurrentUser
from dar_api.modules.agencies.models import Agency, Member, MemberRole, User
from dar_api.modules.audit.log import record

router = APIRouter(tags=["agencies"])


class NewAgency(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class AgencyOut(BaseModel):
    id: UUID
    name: str
    role: MemberRole


class MemberOut(BaseModel):
    user_id: str
    email: str | None
    role: MemberRole


@router.post("/agencies", status_code=201)
async def create_agency(body: NewAgency, user_id: CurrentUser) -> AgencyOut:
    async with scoped_session(user_id=user_id, agency_id=None) as session:
        agency = Agency(name=body.name, created_by=user_id)
        session.add(agency)
        await session.flush()
        # Act for the new agency so its first membership passes row-level security.
        await scope(session, user_id=user_id, agency_id=agency.id)
        session.add(Member(agency_id=agency.id, user_id=user_id, role=MemberRole.OWNER))
        record(
            session,
            agency_id=agency.id,
            actor_id=user_id,
            action="agency.created",
            entity_id=agency.id,
            changes={"name": body.name},
        )
    return AgencyOut(id=agency.id, name=agency.name, role=MemberRole.OWNER)


@router.get("/me/agencies")
async def my_agencies(user_id: CurrentUser) -> list[AgencyOut]:
    async with scoped_session(user_id=user_id, agency_id=None) as session:
        rows = await session.execute(
            select(Agency.id, Agency.name, Member.role)
            .join(Member, Member.agency_id == Agency.id)
            .where(Member.user_id == user_id)
            .order_by(Agency.name)
        )
        return [AgencyOut(id=i, name=n, role=r) for i, n, r in rows]


@router.get("/members")
async def list_members(acting: ActingFor) -> list[MemberOut]:
    rows = await acting.session.execute(
        select(Member.user_id, User.email, Member.role)
        .join(User, User.id == Member.user_id)
        .where(Member.agency_id == acting.agency_id)
        .order_by(Member.created_at)
    )
    return [MemberOut(user_id=u, email=e, role=r) for u, e, r in rows]
