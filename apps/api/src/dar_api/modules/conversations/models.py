import enum
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import AgencyOwned, Base, CreatedMixin, IdMixin, pg_enum


class Channel(enum.StrEnum):
    WHATSAPP = "whatsapp"


class WebhookStatus(enum.StrEnum):
    PENDING = "pending"  # connected, no event received yet
    ACTIVE = "active"  # Meta has delivered at least one event


class ConversationStatus(enum.StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class Direction(enum.StrEnum):
    IN = "in"
    OUT = "out"


class MessageKind(enum.StrEnum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    DOCUMENT = "document"
    LOCATION = "location"
    TEMPLATE = "template"
    # Stickers, contacts, reactions and anything newer: kept verbatim rather than dropped.
    OTHER = "other"


class MessageStatus(enum.StrEnum):
    QUEUED = "queued"
    # The transport gave no clear answer: reconciled from status callbacks, never resent.
    UNKNOWN = "unknown"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    # Inbound messages arrive already delivered to us.
    RECEIVED = "received"


class ChannelConnection(Base, IdMixin, AgencyOwned, CreatedMixin):
    """An agency's WhatsApp Business number. The token is sealed and never leaves the server."""

    __tablename__ = "channel_connections"

    channel: Mapped[Channel] = mapped_column(pg_enum(Channel, "channel"))
    # Globally unique: Meta routes each number's webhooks to exactly one agency.
    phone_number_id: Mapped[str] = mapped_column(String(32), unique=True)
    display_phone: Mapped[str] = mapped_column(String(32))
    waba_id: Mapped[str] = mapped_column(String(32))
    access_token_sealed: Mapped[str] = mapped_column(Text)
    webhook_status: Mapped[WebhookStatus] = mapped_column(
        pg_enum(WebhookStatus, "webhook_status"), server_default=WebhookStatus.PENDING
    )
    connected_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class Conversation(Base, IdMixin, AgencyOwned, CreatedMixin):
    __tablename__ = "conversations"
    __table_args__ = (
        # One open thread per customer per number, so concurrent inbound messages share it.
        Index(
            "uq_conversations_open",
            "agency_id",
            "connection_id",
            "customer_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
        Index(
            "ix_conversations_agency_inbox", "agency_id", "status", "last_message_at"
        ),
    )

    customer_id: Mapped[UUID] = mapped_column(ForeignKey("customers.id"))
    connection_id: Mapped[UUID] = mapped_column(ForeignKey("channel_connections.id"))
    channel: Mapped[Channel] = mapped_column(pg_enum(Channel, "channel"))
    status: Mapped[ConversationStatus] = mapped_column(
        pg_enum(ConversationStatus, "conversation_status"),
        server_default=ConversationStatus.OPEN,
    )
    assigned_to: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Both kept so "unanswered" is a column comparison, not a scan of messages.
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_outbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the agent first wrote here, saying it is an AI (EU AI Act Art. 50).
    ai_disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base, IdMixin, AgencyOwned, CreatedMixin):
    """The verbatim ledger. The app role may update only the delivery columns and never deletes."""

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("agency_id", "provider_message_id"),
        UniqueConstraint("agency_id", "idempotency_key"),
        Index("ix_messages_agency_conversation", "agency_id", "conversation_id"),
    )

    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"))
    direction: Mapped[Direction] = mapped_column(pg_enum(Direction, "direction"))
    kind: Mapped[MessageKind] = mapped_column(pg_enum(MessageKind, "message_kind"))
    body: Mapped[str | None] = mapped_column(Text)
    # What a voice note says or an image shows, as Gemini read it; body keeps what Meta sent.
    transcript: Mapped[str | None] = mapped_column(Text)
    # Media ids and captions, a location, a template's name and parameters, or the raw item.
    media: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    provider_message_id: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[MessageStatus] = mapped_column(
        pg_enum(MessageStatus, "message_status")
    )
    error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    # The member who sent it; null for the customer's messages.
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    # When the sender sent it (Meta's timestamp inbound): the 24-hour window counts from here.
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def said(self) -> str | None:
        """What the agent reads: a voice note's transcript, or what an image shows and its caption."""
        if self.kind is MessageKind.IMAGE and self.transcript:
            return f"[image: {self.transcript}] {self.body or ''}".strip()
        return self.transcript or self.body


class InboundEvent(Base, IdMixin, AgencyOwned):
    """Each webhook item, stored before it is applied, so Meta's retries are recognised."""

    __tablename__ = "inbound_events"
    __table_args__ = (
        UniqueConstraint("agency_id", "event_key"),
        Index(
            "ix_inbound_events_waiting",
            "agency_id",
            "provider_message_id",
            postgresql_where=text("processed_at IS NULL"),
        ),
    )

    # The message id, or "<message id>:<status>" for a status callback.
    event_key: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(16))  # "message" or "status"
    provider_message_id: Mapped[str] = mapped_column(String(128))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    # The number it arrived on, so the worker can apply an event the webhook left unapplied.
    connection_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("channel_connections.id")
    )
