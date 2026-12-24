"""The inbound door: store each webhook item first, then apply it to the ledger.

A stored item that is not yet applied (processed_at is null) is applied again on Meta's retry, and a
status that arrives before its message has its provider id is applied once the send guard records it.
"""

import logging
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scope, scoped_session
from dar_api.modules.compliance.consent import Change, record_consent
from dar_api.modules.compliance.models import ConsentAction, ConsentPurpose
from dar_api.modules.compliance.stop import is_stop
from dar_api.modules.conversations.meta import (
    WebhookItem,
    inbound_content,
    provider_time,
    status_advances,
    status_error,
)
from dar_api.modules.conversations.models import (
    Channel,
    ChannelConnection,
    Conversation,
    ConversationStatus,
    Direction,
    InboundEvent,
    Message,
    MessageKind,
    MessageStatus,
    WebhookStatus,
)
from dar_api.modules.customers.models import Customer

log = logging.getLogger("dar.inbound")

# Stands in for a signed-in user in app.user_id; Meta is the one acting.
WEBHOOK_ACTOR = "whatsapp-webhook"


async def receive(items: list[WebhookItem]) -> list[tuple[UUID, UUID]]:
    """(agency, message) for each new customer text, voice note or image, committed, for the agent."""
    new: list[tuple[UUID, UUID]] = []
    by_number: dict[str, list[WebhookItem]] = defaultdict(list)
    for item in items:
        by_number[item.phone_number_id].append(item)
    for number, group in by_number.items():
        stored = await _store(number, group)
        if stored is None:
            log.warning("webhook for unknown phone_number_id %s ignored", number)
            continue
        agency_id, connection_id = stored
        for item in group:
            if message_id := await apply_event(
                agency_id, connection_id, item.event_key
            ):
                new.append((agency_id, message_id))
    return new


async def _store(number: str, items: list[WebhookItem]) -> tuple[UUID, UUID] | None:
    """Commits the raw items before anything else, so nothing Meta sent is lost to a later error."""
    async with scoped_session(user_id=WEBHOOK_ACTOR, agency_id=None) as session:
        # channel_agency() is the one narrow read across agencies (see the migration).
        agency_id = await session.scalar(select(func.channel_agency(number)))
        if agency_id is None:
            return None
        await scope(session, user_id=WEBHOOK_ACTOR, agency_id=agency_id)
        connection = await session.scalar(
            select(ChannelConnection).where(
                ChannelConnection.agency_id == agency_id,
                ChannelConnection.phone_number_id == number,
            )
        )
        assert connection is not None  # the function just found it
        if connection.webhook_status is WebhookStatus.PENDING:
            connection.webhook_status = WebhookStatus.ACTIVE
        await session.execute(
            insert(InboundEvent)
            .values(
                [
                    {
                        "agency_id": agency_id,
                        "event_key": i.event_key,
                        "kind": i.kind,
                        "provider_message_id": i.provider_message_id,
                        "payload": i.payload,
                        "connection_id": connection.id,
                    }
                    for i in items
                ]
            )
            .on_conflict_do_nothing(constraint="uq_inbound_events_agency_id_event_key")
        )
        return agency_id, connection.id


async def apply_event(
    agency_id: UUID, connection_id: UUID, event_key: str
) -> UUID | None:
    try:
        async with scoped_session(
            user_id=WEBHOOK_ACTOR, agency_id=agency_id
        ) as session:
            return await _apply(session, agency_id, connection_id, event_key)
    except Exception as error:
        # The raw item is kept, so the error is recorded beside it for a later re-apply.
        log.exception("inbound event %s failed", event_key)
        async with scoped_session(
            user_id=WEBHOOK_ACTOR, agency_id=agency_id
        ) as session:
            await session.execute(
                update(InboundEvent)
                .where(
                    InboundEvent.agency_id == agency_id,
                    InboundEvent.event_key == event_key,
                )
                .values(error=str(error)[:2000])
            )
        return None


async def _apply(
    session: AsyncSession, agency_id: UUID, connection_id: UUID, event_key: str
) -> UUID | None:
    """The new message's id, when this event added one the agent answers."""
    event = await session.scalar(
        select(InboundEvent)
        .where(InboundEvent.agency_id == agency_id, InboundEvent.event_key == event_key)
        .with_for_update()
    )
    if event is None or event.processed_at is not None:
        return None
    new: UUID | None = None
    if event.kind == "message":
        new = await _apply_message(session, agency_id, connection_id, event.payload)
    elif not await _apply_status(session, agency_id, event.payload):
        event.error = "message not recorded yet"
        return None
    event.processed_at = func.now()
    event.error = None
    return new


async def apply_waiting_statuses(
    session: AsyncSession, agency_id: UUID, provider_message_id: str
) -> None:
    """Called by the send guard once a message has its provider id."""
    waiting = await session.scalars(
        select(InboundEvent)
        .where(
            InboundEvent.agency_id == agency_id,
            InboundEvent.provider_message_id == provider_message_id,
            InboundEvent.kind == "status",
            InboundEvent.processed_at.is_(None),
        )
        .order_by(InboundEvent.received_at)
        .with_for_update()
    )
    for event in waiting:
        if await _apply_status(session, agency_id, event.payload):
            event.processed_at = func.now()
            event.error = None


async def _apply_message(
    session: AsyncSession, agency_id: UUID, connection_id: UUID, payload: dict[str, Any]
) -> UUID | None:
    phone = f"+{payload['from']}"
    customer_id = await _customer_for(
        session, agency_id, phone, payload.get("profile_name")
    )
    conversation_id = await open_conversation(
        session, agency_id, connection_id, customer_id
    )
    content = inbound_content(payload)
    at = provider_time(payload["timestamp"])
    inserted = await session.scalar(
        insert(Message)
        .values(
            agency_id=agency_id,
            conversation_id=conversation_id,
            direction=Direction.IN,
            kind=content.kind,
            body=content.body,
            media=content.media,
            provider_message_id=payload["id"],
            status=MessageStatus.RECEIVED,
            sent_at=at,
        )
        .on_conflict_do_nothing(constraint="uq_messages_agency_id_provider_message_id")
        .returning(Message.id)
    )
    if inserted is None:
        return None
    await session.execute(
        update(Conversation)
        .where(Conversation.agency_id == agency_id, Conversation.id == conversation_id)
        .values(
            last_message_at=func.greatest(Conversation.last_message_at, at),
            last_inbound_at=func.greatest(Conversation.last_inbound_at, at),
        )
    )
    if content.kind is MessageKind.TEXT and content.body and is_stop(content.body):
        # Meta's timestamp has whole seconds, so it could sort before a grant in the same second.
        received = datetime.now(UTC)
        await _opt_out(
            session, agency_id, customer_id, inserted, payload["id"], received
        )
    # A voice note or an image is answered too: its turn reads it first.
    answered = content.kind in (MessageKind.AUDIO, MessageKind.IMAGE) or (
        content.kind is MessageKind.TEXT and bool(content.body)
    )
    return inserted if answered else None


async def _opt_out(
    session: AsyncSession,
    agency_id: UUID,
    customer_id: UUID,
    message_id: UUID,
    wamid: str,
    at: datetime,
) -> None:
    """A STOP withdraws marketing consent at once (Law 2004-63 Art. 42); service replies go on."""
    await record_consent(
        session,
        agency_id,
        customer_id,
        Change(
            ConsentPurpose.MARKETING,
            ConsentAction.WITHDRAWN,
            channel=Channel.WHATSAPP,
            evidence=f"WhatsApp message {wamid}",
            at=at,
            message_id=message_id,
        ),
    )


async def _customer_for(
    session: AsyncSession, agency_id: UUID, phone: str, name: str | None
) -> UUID:
    await session.execute(
        insert(Customer)
        .values(
            agency_id=agency_id, full_name=name or phone, phone=phone, source="whatsapp"
        )
        .on_conflict_do_nothing(index_elements=[Customer.agency_id, Customer.phone])
    )
    found = await session.scalar(
        select(Customer.id).where(
            Customer.agency_id == agency_id, Customer.phone == phone
        )
    )
    assert found is not None
    return found


async def open_conversation(
    session: AsyncSession, agency_id: UUID, connection_id: UUID, customer_id: UUID
) -> UUID:
    await session.execute(
        insert(Conversation)
        .values(
            agency_id=agency_id,
            connection_id=connection_id,
            customer_id=customer_id,
            channel=Channel.WHATSAPP,
        )
        .on_conflict_do_nothing(
            index_elements=["agency_id", "connection_id", "customer_id"],
            index_where=text("status = 'open'"),
        )
    )
    found = await session.scalar(
        select(Conversation.id).where(
            Conversation.agency_id == agency_id,
            Conversation.connection_id == connection_id,
            Conversation.customer_id == customer_id,
            Conversation.status == ConversationStatus.OPEN,
        )
    )
    assert found is not None
    return found


async def _apply_status(
    session: AsyncSession, agency_id: UUID, payload: dict[str, Any]
) -> bool:
    """False when the message is not in the ledger yet, so the status waits for it."""
    message = await session.scalar(
        select(Message).where(
            Message.agency_id == agency_id, Message.provider_message_id == payload["id"]
        )
    )
    if message is None:
        return False
    try:
        new = MessageStatus(payload["status"])
    except ValueError:
        return True  # a status we do not track ("deleted"): nothing to change
    if status_advances(message.status, new):
        message.status = new
        if new is MessageStatus.FAILED:
            message.error = status_error(payload)
    return True
