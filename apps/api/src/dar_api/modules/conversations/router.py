from collections.abc import Sequence
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError

from dar_api.core.sealing import seal
from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.agencies.models import Member, MemberRole
from dar_api.modules.agent.models import AGENT_USER_ID
from dar_api.modules.compliance.models import ConsentPurpose
from dar_api.modules.conversations.guard import Outgoing, SendRefused, send
from dar_api.modules.conversations.models import (
    Channel,
    ChannelConnection,
    Conversation,
    ConversationStatus,
    Direction,
    Message,
    MessageKind,
    MessageStatus,
    WebhookStatus,
)
from dar_api.modules.conversations.transport import current_transport
from dar_api.modules.customers.models import Customer

router = APIRouter(tags=["conversations"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}
PREVIEW_CHARS = 120
Author = Literal["customer", "member", "agent"]
MetaId = Annotated[str, Field(pattern=r"^\d{5,32}$")]


class NewWhatsAppNumber(BaseModel):
    phone_number_id: MetaId
    waba_id: MetaId
    display_phone: str = Field(min_length=6, max_length=32)
    access_token: str = Field(min_length=20, max_length=1000)


class ConnectionOut(BaseModel):
    """No token, sealed or not: it never leaves the server."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel: Channel
    phone_number_id: str
    display_phone: str
    waba_id: str
    webhook_status: WebhookStatus
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    connection_id: UUID
    channel: Channel
    status: ConversationStatus
    assigned_to: str | None
    last_message_at: datetime | None
    last_inbound_at: datetime | None
    last_outbound_at: datetime | None
    created_at: datetime
    ai_disclosed_at: datetime | None = None
    customer_name: str | None = None
    # The newest message, shortened, for the inbox list; a media message shows as "[image]".
    last_message_preview: str | None = None
    last_message_preview_at: datetime | None = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    direction: Direction
    kind: MessageKind
    body: str | None
    transcript: str | None
    media: dict[str, Any] | None
    status: MessageStatus
    error: str | None
    author_id: str | None
    sent_at: datetime | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def author(self) -> Author:
        if self.direction is Direction.IN:
            return "customer"
        return "agent" if self.author_id == AGENT_USER_ID else "member"

    @computed_field  # type: ignore[prop-decorator]
    @property
    def author_member_id(self) -> str | None:
        return self.author_id if self.author == "member" else None


class Template(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    language: str = Field(min_length=2, max_length=15)  # "fr", "ar", "en_US"
    components: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    # Meta's category for the template. Unlabelled counts as marketing, so it needs consent.
    category: Literal["marketing", "utility", "authentication"] = "marketing"

    def outgoing(self) -> Outgoing:
        marketing = self.category == "marketing"
        return Outgoing(
            template=self.model_dump(exclude={"category"}),
            purpose=ConsentPurpose.MARKETING if marketing else ConsentPurpose.SERVICE,
        )


class Reply(BaseModel):
    """Text inside the 24-hour window, or a template at any time. The key makes retries safe."""

    idempotency_key: str = Field(min_length=8, max_length=128)
    text: str | None = Field(default=None, min_length=1, max_length=4096)
    template: Template | None = None

    @model_validator(mode="after")
    def one_of(self) -> "Reply":
        if (self.text is None) == (self.template is None):
            raise ValueError("Send either text or a template.")
        return self


class ConversationChanges(BaseModel):
    status: ConversationStatus | None = None
    assigned_to: str | None = None


def _require_admin(acting: ActingFor) -> None:
    if acting.role not in ADMINS:
        raise HTTPException(403, "Only an owner or a manager can do this.")


@router.post("/channels/whatsapp", status_code=201)
async def connect_whatsapp(body: NewWhatsAppNumber, acting: ActingFor) -> ConnectionOut:
    # TODO: replace the pasted token with Meta Embedded Signup once Dar is an approved Tech Provider.
    _require_admin(acting)
    connection = ChannelConnection(
        agency_id=acting.agency_id,
        channel=Channel.WHATSAPP,
        phone_number_id=body.phone_number_id,
        waba_id=body.waba_id,
        display_phone=body.display_phone,
        access_token_sealed=seal(body.access_token),
        connected_by=acting.user_id,
    )
    acting.session.add(connection)
    try:
        await acting.session.flush()
    except IntegrityError as error:
        raise HTTPException(
            409, "This WhatsApp number is already connected."
        ) from error
    await acting.session.refresh(connection)
    acting.audit(
        "channel.connected",
        connection.id,
        body.model_dump(exclude={"access_token"}),
    )
    return ConnectionOut.model_validate(connection)


@router.get("/channels")
async def list_channels(acting: ActingFor) -> list[ConnectionOut]:
    rows = await acting.session.scalars(
        select(ChannelConnection)
        .where(ChannelConnection.agency_id == acting.agency_id)
        .order_by(ChannelConnection.created_at)
    )
    return [ConnectionOut.model_validate(c) for c in rows]


async def _inbox_rows(
    acting: ActingFor, conversations: Sequence[Conversation]
) -> list[ConversationOut]:
    """Adds the customer's name and the newest message to each conversation, in two queries."""
    ids = [c.id for c in conversations]
    named = await acting.session.execute(
        select(Customer.id, Customer.full_name).where(
            Customer.agency_id == acting.agency_id,
            Customer.id.in_({c.customer_id for c in conversations}),
        )
    )
    names = {customer_id: name for customer_id, name in named}
    latest = {
        m.conversation_id: m
        for m in await acting.session.scalars(
            select(Message)
            .where(
                Message.agency_id == acting.agency_id, Message.conversation_id.in_(ids)
            )
            .ext(distinct_on(Message.conversation_id))
            .order_by(Message.conversation_id, Message.created_at.desc())
        )
    }
    rows = []
    for c in conversations:
        out = ConversationOut.model_validate(c)
        out.customer_name = names.get(c.customer_id)
        if m := latest.get(c.id):
            out.last_message_preview = _preview(m)
            out.last_message_preview_at = m.sent_at or m.created_at
        rows.append(out)
    return rows


def _preview(m: Message) -> str:
    said = m.transcript or m.body
    if not said:
        return f"[{m.kind}]"
    return said if len(said) <= PREVIEW_CHARS else said[: PREVIEW_CHARS - 1] + "…"


@router.get("/conversations")
async def list_conversations(
    acting: ActingFor,
    open: bool | None = None,
    mine: bool = False,
    unanswered: bool = False,
    customer_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ConversationOut]:
    query = select(Conversation).where(Conversation.agency_id == acting.agency_id)
    if customer_id:
        query = query.where(Conversation.customer_id == customer_id)
    if open is not None:
        wanted = ConversationStatus.OPEN if open else ConversationStatus.CLOSED
        query = query.where(Conversation.status == wanted)
    if mine:
        query = query.where(Conversation.assigned_to == acting.user_id)
    if unanswered:
        query = query.where(
            Conversation.last_inbound_at.is_not(None),
            or_(
                Conversation.last_outbound_at.is_(None),
                Conversation.last_outbound_at < Conversation.last_inbound_at,
            ),
        )
    rows = await acting.session.scalars(
        query.order_by(Conversation.last_message_at.desc().nulls_last()).limit(limit)
    )
    return await _inbox_rows(acting, rows.all())


async def _conversation(acting: ActingFor, conversation_id: UUID) -> Conversation:
    found = await acting.session.scalar(
        select(Conversation).where(
            Conversation.agency_id == acting.agency_id,
            Conversation.id == conversation_id,
        )
    )
    if found is None:
        raise HTTPException(404, "No such conversation.")
    return found


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: UUID, acting: ActingFor) -> ConversationOut:
    (row,) = await _inbox_rows(acting, [await _conversation(acting, conversation_id)])
    return row


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID,
    acting: ActingFor,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[MessageOut]:
    await _conversation(acting, conversation_id)
    rows = await acting.session.scalars(
        select(Message)
        .where(
            Message.agency_id == acting.agency_id,
            Message.conversation_id == conversation_id,
        )
        .order_by(Message.created_at.desc())
        .limit(limit)
    )
    # Newest first from the database, oldest first for reading.
    return [MessageOut.model_validate(m) for m in reversed(rows.all())]


@router.post("/conversations/{conversation_id}/messages", status_code=201)
async def reply(conversation_id: UUID, body: Reply, acting: ActingFor) -> MessageOut:
    await _conversation(acting, conversation_id)
    try:
        message = await send(
            agency_id=acting.agency_id,
            actor_id=acting.user_id,
            conversation_id=conversation_id,
            idempotency_key=body.idempotency_key,
            outgoing=body.template.outgoing()
            if body.template
            else Outgoing(text=body.text),
            transport=current_transport(),
        )
    except SendRefused as refused:
        raise HTTPException(409, str(refused)) from refused
    return MessageOut.model_validate(message)


@router.patch("/conversations/{conversation_id}")
async def change_conversation(
    conversation_id: UUID, body: ConversationChanges, acting: ActingFor
) -> ConversationOut:
    conversation = await _conversation(acting, conversation_id)
    changes = body.model_dump(exclude_unset=True)
    if "status" in changes and changes["status"] is None:
        raise HTTPException(422, "The status cannot be empty.")
    if changes.get("assigned_to") and not await _is_member(
        acting, changes["assigned_to"]
    ):
        raise HTTPException(422, "Only a member of this agency can be assigned.")
    for field, value in changes.items():
        setattr(conversation, field, value)
    try:
        await acting.session.flush()
    except IntegrityError as error:
        # Reopening while a newer conversation with the customer is already open.
        raise HTTPException(
            409, "This customer already has an open conversation."
        ) from error
    await acting.session.refresh(conversation)
    acting.audit(
        "conversation.changed",
        conversation.id,
        body.model_dump(mode="json", exclude_unset=True),
    )
    (row,) = await _inbox_rows(acting, [conversation])
    return row


async def _is_member(acting: ActingFor, user_id: str) -> bool:
    found = await acting.session.scalar(
        select(Member.user_id).where(
            Member.agency_id == acting.agency_id, Member.user_id == user_id
        )
    )
    return found is not None
