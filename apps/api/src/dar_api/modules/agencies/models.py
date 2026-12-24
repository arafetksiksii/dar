import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import Base, CreatedMixin, IdMixin, pg_enum


class MemberRole(enum.StrEnum):
    OWNER = "owner"
    MANAGER = "manager"
    AGENT = "agent"


class User(Base, CreatedMixin):
    """A person who signs in. The identity provider owns the account; we keep its id."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str | None] = mapped_column(Text, unique=True)


class Agency(Base, IdMixin, CreatedMixin):
    __tablename__ = "agencies"

    name: Mapped[str] = mapped_column(Text)
    # Lets the creator add themselves as the first owner before any membership exists.
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class Member(Base):
    __tablename__ = "members"

    agency_id: Mapped[UUID] = mapped_column(
        ForeignKey("agencies.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id"), primary_key=True, index=True
    )
    role: Mapped[MemberRole] = mapped_column(pg_enum(MemberRole, "member_role"))
    # The AML order asks for a compliance officer, who reads the suspicion register whatever their role.
    compliance_officer: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
