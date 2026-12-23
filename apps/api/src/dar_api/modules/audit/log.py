from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.audit.models import AuditEntry


def record(
    session: AsyncSession,
    *,
    agency_id: UUID,
    actor_id: str,
    action: str,
    entity_id: UUID,
    changes: dict[str, Any] | None = None,
) -> None:
    """Adds the entry to the caller's transaction, so it commits or rolls back with the change."""
    session.add(
        AuditEntry(
            agency_id=agency_id,
            actor_id=actor_id,
            action=action,
            entity_id=entity_id,
            changes=changes or {},
        )
    )
