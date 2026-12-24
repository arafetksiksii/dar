"""Voice notes: fetched from Meta and transcribed by the cheap Gemini model, so a turn reads them as
text. Never OpenAI here: it is kept for writing Derja replies alone, which is what its budget buys."""

import logging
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

log = logging.getLogger("dar.voice")

RULES = """\
Transcribe this WhatsApp voice note a customer sent to a Tunisian real estate agency, word for word,
in the language spoken: Tunisian Derja in Latin letters as Tunisians text it (3, 7, 9 for ع, ح, ق),
French, Arabic or English, mixed as the speaker mixes them. Write the transcript only, no comment.
No speech at all: an empty answer.
"""

transcriber = Agent(output_type=str, instructions=RULES, retries=2)


class NoSpeech(Exception):
    """Gemini heard nothing to transcribe."""


def audio_mime(meta_mime: str) -> str:
    """Meta says "audio/ogg; codecs=opus"; Gemini takes the bare type."""
    return meta_mime.split(";")[0].strip()


async def transcribe(
    agency_id: UUID, message_id: UUID, models: Models, transport: Transport
) -> bool:
    """False when a voice note could not be transcribed: the message stays and staff are told."""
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
    if message.kind is not MessageKind.AUDIO or message.transcript:
        return True
    try:
        data, mime = await transport.fetch_media(
            media_id=str((message.media or {})["id"]),
            token=unseal(connection.access_token_sealed),
        )
        run = await run_recorded(
            transcriber,
            [BinaryContent(data, media_type=audio_mime(mime))],
            # The extractor is the cheap Gemini model, and it takes audio.
            model=models.extractor,
            purpose=RunPurpose.TRANSCRIBE,
            refs=RunRefs(agency_id, conversation.id, message_id),
            deps=None,
        )
        heard = run.output.strip()
        if not heard:
            raise NoSpeech("no speech in the voice note")
    except Exception as error:
        log.exception("voice note %s not transcribed", message_id)
        async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
            await notify(
                s,
                agency_id,
                kind=NotificationKind.VOICE_NOTE,
                title="A voice note needs listening to",
                body=f"Dar could not transcribe a customer's voice note ({error}). "
                "Please listen to it and answer.",
                key=f"voice:{message_id}",
                link=f"/inbox/{conversation.id}",
            )
        return False
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        await s.execute(
            update(Message)
            .where(Message.agency_id == agency_id, Message.id == message_id)
            .values(transcript=heard)
        )
    return True
