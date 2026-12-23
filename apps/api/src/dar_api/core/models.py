import enum
from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Enum, ForeignKey, MetaData, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

# Fixed constraint names keep Alembic migrations stable and readable across machines.
NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


class IdMixin:
    # uuidv7 is time-ordered, so new rows land at the end of the index instead of at random pages.
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("uuidv7()"))


class CreatedMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def pg_enum(enum_cls: type[enum.StrEnum], name: str) -> Enum:
    """Store the enum's values ('rent'), not its Python names ('RENT'), so SQL reads like the code."""
    return Enum(
        enum_cls, name=name, values_callable=lambda members: [m.value for m in members]
    )


class UpdatedMixin:
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgencyOwned:
    """Every row an agency owns carries its id; row-level security filters on it."""

    @declared_attr
    def agency_id(cls) -> Mapped[UUID]:
        return mapped_column(ForeignKey("agencies.id", ondelete="CASCADE"), index=True)
