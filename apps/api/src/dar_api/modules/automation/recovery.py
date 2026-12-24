"""Finishes work a crash left half done: inbound events stored but never applied, and agent turns
left pending or running past their lease. Both are keyed, so finishing twice changes nothing."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import or_, select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, Turn, TurnStatus
from dar_api.modules.agent.turn import LEASE, MAX_ATTEMPTS, run_turn
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.conversations.inbound import apply_event
from dar_api.modules.conversations.models import InboundEvent

# The webhook applies an event within its own request; give it that long before stepping in.
SETTLE = timedelta(minutes=1)
# Answering a message this old is worse than leaving it to a person.
GIVE_UP = timedelta(hours=24)


async def resume(run: JobRun) -> None:
    events, turns = await _stuck(run)
    for event_key, connection_id in events:
        if message_id := await apply_event(run.agency_id, connection_id, event_key):
            turns.append(message_id)
    for message_id in turns:
        await run_turn(
            run.agency_id, message_id, models=run.models, transport=run.transport
        )


async def _stuck(run: JobRun) -> tuple[list[tuple[str, UUID]], list[UUID]]:
    agency, now = run.agency_id, run.now
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        events = await s.execute(
            select(InboundEvent.event_key, InboundEvent.connection_id).where(
                InboundEvent.agency_id == agency,
                InboundEvent.processed_at.is_(None),
                InboundEvent.connection_id.is_not(None),
                InboundEvent.received_at <= now - SETTLE,
                InboundEvent.received_at >= now - GIVE_UP,
            )
        )
        turns = await s.scalars(
            select(Turn.inbound_message_id).where(
                Turn.agency_id == agency,
                Turn.attempts < MAX_ATTEMPTS,
                Turn.created_at >= now - GIVE_UP,
                or_(
                    (Turn.status == TurnStatus.PENDING)
                    & (Turn.created_at < now - LEASE),
                    (Turn.status == TurnStatus.RUNNING)
                    & (Turn.claimed_at < now - LEASE),
                ),
            )
        )
        found = [(key, conn) for key, conn in events if conn is not None]
        return found, list(turns)
