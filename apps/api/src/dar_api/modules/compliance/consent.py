"""The consent ledger: every grant and withdrawal is a row, and the customer's marketing consent
date is worked out from the rows, never set on its own."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.compliance.models import (
    ConsentAction,
    ConsentEvent,
    ConsentPurpose,
)
from dar_api.modules.customers.models import Customer


@dataclass(frozen=True)
class Change:
    purpose: ConsentPurpose
    action: ConsentAction
    channel: str
    evidence: str
    at: datetime
    message_id: UUID | None = None
    wording_shown: str | None = None
    recorded_by: str | None = None


def marketing_consent_since(
    events: Iterable[tuple[ConsentPurpose, ConsentAction, datetime]],
) -> datetime | None:
    """When the standing marketing consent was given, or None if the latest word was a withdrawal."""
    marketing = [
        (at, action)
        for purpose, action, at in events
        if purpose is ConsentPurpose.MARKETING
    ]
    if not marketing:
        return None
    at, action = max(marketing, key=lambda e: e[0])
    return at if action is ConsentAction.GRANTED else None


async def record_consent(
    session: AsyncSession, agency_id: UUID, customer_id: UUID, change: Change
) -> ConsentEvent:
    """Adds the event and brings the customer's marketing_consent_at in line with the ledger."""
    event = ConsentEvent(
        agency_id=agency_id,
        customer_id=customer_id,
        purpose=change.purpose,
        action=change.action,
        channel=change.channel,
        evidence=change.evidence,
        message_id=change.message_id,
        wording_shown=change.wording_shown,
        recorded_by=change.recorded_by,
        at=change.at,
    )
    session.add(event)
    await session.flush()
    rows = await session.execute(
        select(ConsentEvent.purpose, ConsentEvent.action, ConsentEvent.at).where(
            ConsentEvent.agency_id == agency_id,
            ConsentEvent.customer_id == customer_id,
        )
    )
    since = marketing_consent_since((p, a, at) for p, a, at in rows)
    await session.execute(
        update(Customer)
        .where(Customer.agency_id == agency_id, Customer.id == customer_id)
        .values(marketing_consent_at=since)
    )
    return event
