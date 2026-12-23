"""The send guard: every outbound WhatsApp message goes through `send`, and nothing else calls a transport.

The message row is committed as queued, under its idempotency key, before the transport is called,
so a retry or a crash mid-send finds the row and never sends a second time.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.sealing import unseal
from dar_api.core.tenancy import scoped_session
from dar_api.modules.audit.log import record
from dar_api.modules.conversations.inbound import apply_waiting_statuses
from dar_api.modules.conversations.meta import window_open
from dar_api.modules.conversations.models import (
    ChannelConnection,
    Conversation,
    Direction,
    Message,
    MessageKind,
    MessageStatus,
)
from dar_api.modules.conversations.transport import (
    Transport,
    TransportRefused,
    TransportUnknown,
)
from dar_api.modules.customers.models import Customer


class SendRefused(Exception):
    """The guard will not send this; the message says why, for the member to read."""


@dataclass(frozen=True)
class Outgoing:
    """Free-form text, or an approved template (name, language code, components)."""

    text: str | None = None
    template: dict[str, Any] | None = None

    @property
    def kind(self) -> MessageKind:
        return MessageKind.TEMPLATE if self.template else MessageKind.TEXT


@dataclass(frozen=True)
class _Prepared:
    message_id: UUID
    phone_number_id: str
    token: str
    payload: dict[str, Any]


async def send(
    *,
    agency_id: UUID,
    actor_id: str,
    conversation_id: UUID,
    idempotency_key: str,
    outgoing: Outgoing,
    transport: Transport,
) -> Message:
    prepared = await _queue(
        agency_id, actor_id, conversation_id, idempotency_key, outgoing
    )
    if isinstance(prepared, Message):
        return prepared  # already queued or sent under this key: never twice
    try:
        wamid = await transport.send(
            phone_number_id=prepared.phone_number_id,
            token=prepared.token,
            payload=prepared.payload,
        )
    except TransportRefused as error:
        return await _settle(
            agency_id, prepared.message_id, MessageStatus.FAILED, error=str(error)
        )
    except TransportUnknown as error:
        return await _settle(
            agency_id, prepared.message_id, MessageStatus.UNKNOWN, error=str(error)
        )
    return await _settle(
        agency_id, prepared.message_id, MessageStatus.SENT, wamid=wamid
    )


async def _queue(
    agency_id: UUID,
    actor_id: str,
    conversation_id: UUID,
    key: str,
    outgoing: Outgoing,
) -> _Prepared | Message:
    async with scoped_session(user_id=actor_id, agency_id=agency_id) as session:
        if existing := await _by_key(session, agency_id, key):
            return existing
        conversation, connection, phone = await _recipient(
            session, agency_id, conversation_id
        )
        last_in = await _last_inbound_at(session, agency_id, conversation)
        if outgoing.kind is MessageKind.TEXT and not window_open(
            last_in, datetime.now(UTC)
        ):
            raise SendRefused(
                "The customer last wrote more than 24 hours ago, so WhatsApp only allows "
                "an approved template until they write again."
            )
        message_id = await session.scalar(
            insert(Message)
            .values(
                agency_id=agency_id,
                conversation_id=conversation.id,
                direction=Direction.OUT,
                kind=outgoing.kind,
                body=outgoing.text,
                media=outgoing.template,
                status=MessageStatus.QUEUED,
                idempotency_key=key,
                author_id=actor_id,
            )
            .on_conflict_do_nothing(constraint="uq_messages_agency_id_idempotency_key")
            .returning(Message.id)
        )
        if message_id is None:  # a concurrent request with the same key won the insert
            found = await _by_key(session, agency_id, key)
            assert found is not None
            return found
        record(
            session,
            agency_id=agency_id,
            actor_id=actor_id,
            action="message.queued",
            entity_id=message_id,
            changes={"conversation_id": str(conversation.id), "kind": outgoing.kind},
        )
        return _Prepared(
            message_id,
            connection.phone_number_id,
            unseal(connection.access_token_sealed),
            _payload(phone, outgoing),
        )


async def _by_key(session: AsyncSession, agency_id: UUID, key: str) -> Message | None:
    return await session.scalar(
        select(Message).where(
            Message.agency_id == agency_id, Message.idempotency_key == key
        )
    )


async def _recipient(
    session: AsyncSession, agency_id: UUID, conversation_id: UUID
) -> tuple[Conversation, ChannelConnection, str]:
    row = (
        await session.execute(
            select(Conversation, ChannelConnection, Customer.phone)
            .join(ChannelConnection, ChannelConnection.id == Conversation.connection_id)
            .join(Customer, Customer.id == Conversation.customer_id)
            .where(
                Conversation.agency_id == agency_id, Conversation.id == conversation_id
            )
        )
    ).one_or_none()
    if row is None:
        raise SendRefused("No such conversation.")
    conversation, connection, phone = row
    if not phone:
        raise SendRefused("This customer has no phone number to send to.")
    return conversation, connection, phone


async def _last_inbound_at(
    session: AsyncSession, agency_id: UUID, conversation: Conversation
) -> datetime | None:
    """The window belongs to the customer and the number, across every conversation they had."""
    return await session.scalar(
        select(func.max(Message.sent_at))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.agency_id == agency_id,
            Message.direction == Direction.IN,
            Conversation.agency_id == agency_id,
            Conversation.customer_id == conversation.customer_id,
            Conversation.connection_id == conversation.connection_id,
        )
    )


def _payload(phone: str, outgoing: Outgoing) -> dict[str, Any]:
    base = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": phone.lstrip("+"),
    }
    if outgoing.template:
        return {**base, "type": "template", "template": outgoing.template}
    return {
        **base,
        "type": "text",
        "text": {"preview_url": False, "body": outgoing.text},
    }


async def _settle(
    agency_id: UUID,
    message_id: UUID,
    status: MessageStatus,
    *,
    wamid: str | None = None,
    error: str | None = None,
) -> Message:
    async with scoped_session(user_id="send-guard", agency_id=agency_id) as session:
        now = datetime.now(UTC)
        message = await session.scalar(
            select(Message).where(
                Message.agency_id == agency_id, Message.id == message_id
            )
        )
        assert message is not None
        message.status = status
        message.error = error
        if wamid:
            message.provider_message_id = wamid
            message.sent_at = now
            await session.execute(
                update(Conversation)
                .where(
                    Conversation.agency_id == agency_id,
                    Conversation.id == message.conversation_id,
                )
                .values(last_message_at=now, last_outbound_at=now)
            )
            await session.flush()
            # Meta may have called back before we stored the id; those statuses apply now.
            await apply_waiting_statuses(session, agency_id, wamid)
        return message
