from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import AgencyOwned, Base, CreatedMixin, IdMixin


class AuditEntry(Base, IdMixin, AgencyOwned, CreatedMixin):
    """Who changed what and when (Law 2004-63 Art. 19). The app role may only add rows."""

    __tablename__ = "audit_log"

    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(Text)  # "property.created"
    entity_id: Mapped[UUID]
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
