"""Voice notes and images: fetched from Meta and read by the cheap Gemini model, so a turn reads them
as text. Never OpenAI here: it is kept for writing Derja replies alone, which is what its budget buys."""

import logging
from dataclasses import dataclass
from uuid import UUID

from pydantic_ai import Agent, BinaryContent
from sqlalchemy import select, update

from dar_api.core.sealing import unseal
from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, RunPurpose
from dar_api.modules.agent.providers import Models
from dar_api.modules.agent.runs import RunRefs, run_recorded
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.conversations.models import (
    ChannelConnection,
    Conversation,
    Message,
    MessageKind,
)
from dar_api.modules.conversations.transport import Transport

log = logging.getLogger("dar.media")

TRANSCRIBE = """\
Transcribe this WhatsApp voice note a customer sent to a Tunisian real estate agency, word for word,
in the language spoken: Tunisian Derja in Latin letters as Tunisians text it (3, 7, 9 for ع, ح, ق),
French, Arabic or English, mixed as the speaker mixes them. Write the transcript only, no comment.
No speech at all: an empty answer.
"""

DESCRIBE = """\
A customer sent this image on WhatsApp to a Tunisian real estate agency. Describe what it shows, in
a few short factual sentences in English, for the agent answering them. A screenshot of a listing:
its reference, price, area, rooms, place and site, exactly as written. A photo of a property: the
kind of place, its rooms and state. A document (an identity card, a passport, a payslip, a contract,
a bank statement): name only its kind, as in "an identity document" or "a payslip", and never copy a
name, number, amount or date from it. Describe only what is visible, no guess and no comment.
Nothing recognisable at all: an empty answer.
"""


@dataclass(frozen=True)
class Reader:
    agent: Agent[None, str]
    purpose: RunPurpose
    notification: NotificationKind
    title: str
    # Takes the error, so staff know why Dar could not read it.
    body: str


READERS = {
    MessageKind.AUDIO: Reader(
        Agent(output_type=str, instructions=TRANSCRIBE, retries=2),
        RunPurpose.TRANSCRIBE,
        NotificationKind.VOICE_NOTE,
        "A voice note needs listening to",
        "Dar could not transcribe a customer's voice note ({}). Please listen to it and answer.",
    ),
    MessageKind.IMAGE: Reader(
        Agent(output_type=str, instructions=DESCRIBE, retries=2),
        RunPurpose.DESCRIBE_IMAGE,
        NotificationKind.IMAGE,
        "An image needs looking at",
        "Dar could not read a customer's image ({}). Please look at it and answer.",
    ),
}


class Unread(Exception):
    """Gemini found nothing in the attachment."""


def bare_mime(meta_mime: str) -> str:
    """Meta says "audio/ogg; codecs=opus"; Gemini takes the bare type."""
    return meta_mime.split(";")[0].strip()


async def read_media(
    agency_id: UUID, message_id: UUID, models: Models, transport: Transport
) -> bool:
    """False when a voice note or image could not be read: the message stays and staff are told."""
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        message, conversation, connection = (
            await s.execute(
                select(Message, Conversation, ChannelConnection)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .join(
                    ChannelConnection,
                    ChannelConnection.id == Conversation.connection_id,
                )
                .where(Message.agency_id == agency_id, Message.id == message_id)
            )
        ).one()
    reader = READERS.get(message.kind)
    if reader is None or message.transcript:
        return True
    try:
        data, mime = await transport.fetch_media(
            media_id=str((message.media or {})["id"]),
            token=unseal(connection.access_token_sealed),
        )
        run = await run_recorded(
            reader.agent,
            [BinaryContent(data, media_type=bare_mime(mime))],
            # The extractor is the cheap Gemini model, and it takes audio and images.
            model=models.extractor,
            purpose=reader.purpose,
            refs=RunRefs(agency_id, conversation.id, message_id),
            deps=None,
        )
        read = run.output.strip()
        if not read:
            raise Unread(f"nothing found in the {message.kind}")
    except Exception as error:
        log.exception("%s %s not read", message.kind, message_id)
        async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
            await notify(
                s,
                agency_id,
                kind=reader.notification,
                title=reader.title,
                body=reader.body.format(error),
                key=f"{message.kind}:{message_id}",
                link=f"/inbox/{conversation.id}",
            )
        return False
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        await s.execute(
            update(Message)
            .where(Message.agency_id == agency_id, Message.id == message_id)
            .values(transcript=read)
        )
    return True
