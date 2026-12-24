"""Messages Dar starts by itself: which conversation, which wording, and whether a person approves.

Free text inside the 24-hour window (Derja through the OpenAI step and its fact check), an approved
template outside it. Every send goes through the send guard under a key the caller derives from
what the message is about, so a job that runs twice sends once.
"""

import enum
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent import policy
from dar_api.modules.agent.derja import to_derja
from dar_api.modules.agent.models import AGENT_USER_ID, ActionType, Approval, Autonomy
from dar_api.modules.agent.runs import RunRefs
from dar_api.modules.audit.log import record
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.compliance.models import ConsentPurpose
from dar_api.modules.conversations.guard import Outgoing, SendRefused, send
from dar_api.modules.conversations.inbound import open_conversation
from dar_api.modules.conversations.meta import window_open
from dar_api.modules.conversations.models import (
    ChannelConnection,
    Conversation,
    ConversationStatus,
    MessageStatus,
)
from dar_api.modules.customers.models import Customer, Language, Script

# The code each approved template is registered under at Meta; Derja templates are Arabic ones.
TEMPLATE_LANGUAGE = {
    Language.FR: "fr",
    Language.EN: "en",
    Language.AR: "ar",
    Language.TN_DERJA: "ar",
}


@dataclass(frozen=True)
class Message:
    template: str  # the approved template's name at Meta
    params: list[str]  # its body parameters, in order
    texts: dict[Language, str]  # free text in French, English and Arabic
    purpose: ConsentPurpose = (
        ConsentPurpose.SERVICE
    )  # marketing needs consent at the guard


class Route(enum.StrEnum):
    TEXT = "text"
    DERJA = "derja"
    TEMPLATE = "template"


class Outcome(enum.StrEnum):
    SENT = "sent"
    AWAITING_APPROVAL = "awaiting_approval"
    UNDELIVERABLE = "undeliverable"


@dataclass(frozen=True)
class Delivery:
    outcome: Outcome
    detail: str | None = None


@dataclass(frozen=True)
class _Target:
    conversation_id: UUID
    language: Language | None
    script: Script | None
    window_open: bool
    level: Autonomy


def route(window: bool, language: Language | None, derja_ready: bool) -> Route:
    """Pure: free text inside the window, Derja only when OpenAI can write it, else a template."""
    if not window:
        return Route.TEMPLATE
    if language is Language.TN_DERJA:
        return Route.DERJA if derja_ready else Route.TEMPLATE
    return Route.TEXT


def wording(message: Message, language: Language | None) -> str:
    """The text in the customer's language; Derja readers see the Arabic, everyone else French."""
    wanted = Language.AR if language is Language.TN_DERJA else language
    return message.texts.get(wanted or Language.FR) or message.texts[Language.FR]


def template_payload(message: Message, language: Language | None) -> dict[str, Any]:
    return {
        "name": message.template,
        "language": {"code": TEMPLATE_LANGUAGE.get(language or Language.FR, "fr")},
        "components": [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": p} for p in message.params],
            }
        ],
    }


async def conversation_for(
    session: AsyncSession, agency_id: UUID, customer_id: UUID
) -> Conversation | None:
    """The customer's open conversation, or a new one on the agency's first number."""
    found = await session.scalar(
        select(Conversation)
        .where(
            Conversation.agency_id == agency_id,
            Conversation.customer_id == customer_id,
            Conversation.status == ConversationStatus.OPEN,
        )
        .order_by(Conversation.last_message_at.desc().nulls_last())
        .limit(1)
    )
    if found is not None:
        return found
    connection_id = await session.scalar(
        select(ChannelConnection.id)
        .where(ChannelConnection.agency_id == agency_id)
        .order_by(ChannelConnection.created_at)
        .limit(1)
    )
    if connection_id is None:
        return None
    opened = await open_conversation(session, agency_id, connection_id, customer_id)
    return await session.scalar(
        select(Conversation).where(
            Conversation.agency_id == agency_id, Conversation.id == opened
        )
    )


async def deliver(
    run: JobRun,
    *,
    customer_id: UUID,
    action: ActionType,
    key: str,
    message: Message,
    reason: str,
) -> Delivery:
    """Sends, or asks a person first when the agency's level for the action says so."""
    target = await _target(run.agency_id, customer_id, action, run.now)
    if target is None:
        return Delivery(Outcome.UNDELIVERABLE, "no phone number or WhatsApp number")
    outgoing, shown = await _compose(run, target, message)
    if target.level is not Autonomy.ACT:
        await _ask(run.agency_id, target, key, shown, outgoing, f"{action}: {reason}")
        return Delivery(Outcome.AWAITING_APPROVAL)
    try:
        sent = await send(
            agency_id=run.agency_id,
            actor_id=AGENT_USER_ID,
            conversation_id=target.conversation_id,
            idempotency_key=key,
            outgoing=outgoing,
            transport=run.transport,
        )
    except SendRefused as refused:
        return Delivery(Outcome.UNDELIVERABLE, str(refused))
    if sent.status is MessageStatus.FAILED:
        return Delivery(Outcome.UNDELIVERABLE, sent.error)
    return Delivery(Outcome.SENT)


async def tell_staff_if_undelivered(
    run: JobRun, delivery: Delivery, *, key: str, what: str, link: str | None
) -> None:
    if delivery.outcome is not Outcome.UNDELIVERABLE:
        return
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=run.agency_id) as s:
        await notify(
            s,
            run.agency_id,
            kind=NotificationKind.UNDELIVERED,
            title=f"Could not send: {what}",
            body=f"Dar could not send this on WhatsApp ({delivery.detail}). "
            "Please contact the customer another way.",
            key=f"undelivered:{key}",
            link=link,
        )


async def _target(
    agency_id: UUID, customer_id: UUID, action: ActionType, now: datetime
) -> _Target | None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        customer = await s.scalar(
            select(Customer).where(
                Customer.agency_id == agency_id, Customer.id == customer_id
            )
        )
        if customer is None or not customer.phone:
            return None
        conversation = await conversation_for(s, agency_id, customer_id)
        if conversation is None:
            return None
        levels = await policy.levels_for(s, agency_id)
    return _Target(
        conversation.id,
        customer.language,
        customer.script,
        window_open(conversation.last_inbound_at, now),
        levels[action],
    )


async def _compose(
    run: JobRun, target: _Target, message: Message
) -> tuple[Outgoing, str]:
    """What goes out, and the text a person approving it reads."""
    derja = run.models.derja if run.models else None
    chosen = route(target.window_open, target.language, derja is not None)
    if chosen is Route.TEXT:
        text = wording(message, target.language)
        return Outgoing(text=text, purpose=message.purpose), text
    if chosen is Route.DERJA and derja is not None:
        refs = RunRefs(run.agency_id, target.conversation_id)
        script = target.script or Script.ARABIC
        translated = await to_derja(derja, message.texts[Language.FR], script, refs)
        if translated.text is not None:
            return Outgoing(
                text=translated.text, purpose=message.purpose, by_agent=True
            ), translated.text
    # ponytail: a Derja text failing its check falls back to the template, not to a person.
    template = template_payload(message, target.language)
    return Outgoing(template=template, purpose=message.purpose), wording(
        message, target.language
    )


async def _ask(
    agency_id: UUID,
    target: _Target,
    key: str,
    shown: str,
    outgoing: Outgoing,
    reason: str,
) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        asked = await s.scalar(
            select(Approval.id).where(
                Approval.agency_id == agency_id, Approval.payload["key"].astext == key
            )
        )
        if asked is not None:
            return
        payload: dict[str, Any] = {"text": shown, "key": key}
        if outgoing.template:
            payload["template"] = outgoing.template
        approval = Approval(
            agency_id=agency_id,
            conversation_id=target.conversation_id,
            level=target.level,
            reason=reason[:2000],
            payload=payload,
        )
        s.add(approval)
        await s.flush()
        record(
            s,
            agency_id=agency_id,
            actor_id=AGENT_USER_ID,
            action="approval.requested",
            entity_id=approval.id,
            changes={"level": target.level, "reason": reason, "key": key},
        )
