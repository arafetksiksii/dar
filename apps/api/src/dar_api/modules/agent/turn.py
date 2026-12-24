"""One agent turn per inbound message: draft, Derja step, fact check, policy gateway, send or ask.

A turn row is claimed under (agency, inbound message) before any model runs, and the send carries
the turn's id as its idempotency key, so a retry or a second worker never answers twice.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID

from pydantic_ai.models import Model
from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent import policy
from dar_api.modules.agent.derja import to_derja
from dar_api.modules.agent.drafting import Deps, Draft, fence, operator
from dar_api.modules.agent.memory_writer import Said, remember
from dar_api.modules.agent.models import (
    AGENT_USER_ID,
    ActionType,
    Approval,
    Autonomy,
    RunPurpose,
    Turn,
    TurnStatus,
)
from dar_api.modules.agent.providers import Models, NotConfigured, current_models
from dar_api.modules.agent.runs import RunRefs, run_recorded
from dar_api.modules.agent.voice import transcribe
from dar_api.modules.audit.log import record
from dar_api.modules.conversations.guard import Outgoing, SendRefused, send
from dar_api.modules.conversations.meta import window_open
from dar_api.modules.conversations.models import Conversation, Direction, Message
from dar_api.modules.conversations.transport import Transport, current_transport
from dar_api.modules.customers.models import Customer, Language, Script
from dar_api.modules.memory import documents, facts, recall
from dar_api.modules.memory.context import FactLine, Recalled, assemble
from dar_api.modules.memory.facts import Subject
from dar_api.modules.memory.models import SubjectKind

log = logging.getLogger("dar.turn")

HISTORY = 20  # recent messages the model reads verbatim
RECALLED = 6
# A worker that died mid-turn leaves it running; after this another may take it over.
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3
NO_OPENAI = "This customer writes Derja, and Derja replies need OpenAI, which is not configured."


@dataclass
class Context:
    conversation_id: UUID
    customer: Customer
    inbound: Said
    superseded: bool
    window_open: bool
    memory: str
    prompt: str
    # Agency rules, what we know of the customer and what they wrote: figures a reply may state.
    sources: list[str] = field(default_factory=list)


@dataclass
class Outcome:
    status: TurnStatus
    language: str | None = None
    draft: str | None = None
    final_text: str | None = None
    checks: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    level: Autonomy | None = None
    outbound: Said | None = None


async def run_turn(
    agency_id: UUID,
    message_id: UUID,
    *,
    models: Models | None = None,
    transport: Transport | None = None,
) -> TurnStatus | None:
    """None when another run has the turn or it is already done."""
    turn_id = await _claim(agency_id, message_id)
    if turn_id is None:
        return None
    try:
        models = models or current_models()
        return await _decide(agency_id, turn_id, message_id, models, transport)
    except Exception as error:
        if not isinstance(error, NotConfigured):
            log.exception("turn %s failed", turn_id)
        await _fail(agency_id, turn_id, f"{type(error).__name__}: {error}")
        return TurnStatus.FAILED


async def _fail(agency_id: UUID, turn_id: UUID, error: str) -> None:
    # A failed turn may be claimed again; its send key keeps a second run from sending twice.
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        await s.execute(
            update(Turn)
            .where(Turn.agency_id == agency_id, Turn.id == turn_id)
            .values(status=TurnStatus.FAILED, error=error[:2000])
        )


async def _claim(agency_id: UUID, message_id: UUID) -> UUID | None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        conversation_id = await s.scalar(
            select(Message.conversation_id).where(
                Message.agency_id == agency_id, Message.id == message_id
            )
        )
        if conversation_id is None:
            return None
        await s.execute(
            insert(Turn)
            .values(
                agency_id=agency_id,
                inbound_message_id=message_id,
                conversation_id=conversation_id,
            )
            .on_conflict_do_nothing(
                constraint="uq_agent_turns_agency_id_inbound_message_id"
            )
        )
        return await s.scalar(
            update(Turn)
            .where(
                Turn.agency_id == agency_id,
                Turn.inbound_message_id == message_id,
                Turn.attempts < MAX_ATTEMPTS,
                or_(
                    Turn.status == TurnStatus.PENDING,
                    Turn.status == TurnStatus.FAILED,
                    (Turn.status == TurnStatus.RUNNING)
                    & (Turn.claimed_at < func.now() - LEASE),
                ),
            )
            .values(
                status=TurnStatus.RUNNING,
                attempts=Turn.attempts + 1,
                claimed_at=func.now(),
            )
            .returning(Turn.id)
        )


async def _decide(
    agency_id: UUID,
    turn_id: UUID,
    message_id: UUID,
    models: Models,
    transport: Transport | None,
) -> TurnStatus:
    # Transcribed even when a newer message answers it, so that turn reads it in the history.
    if not await transcribe(
        agency_id, message_id, models, transport or current_transport()
    ):
        # Staff were told; a failed turn may be run again once the audio can be heard.
        await _fail(agency_id, turn_id, "The voice note could not be transcribed.")
        return TurnStatus.FAILED
    ctx = await _load(agency_id, message_id, models)
    refs = RunRefs(agency_id, ctx.conversation_id, message_id)
    if ctx.superseded:
        outcome = Outcome(TurnStatus.SKIPPED, reason="a newer message answers this one")
    else:
        outcome = await _answer(ctx, refs, turn_id, models, transport)
    await _finish(agency_id, turn_id, ctx, outcome)
    if outcome.status is not TurnStatus.SKIPPED:
        await _remember(models, refs, turn_id, ctx, outcome)
    return outcome.status


async def _answer(
    ctx: Context,
    refs: RunRefs,
    turn_id: UUID,
    models: Models,
    transport: Transport | None,
) -> Outcome:
    deps = Deps(
        refs.agency_id, ctx.customer.id, ctx.inbound.message_id, models.embedder
    )
    run = await run_recorded(
        operator,
        ctx.prompt,
        model=models.operator,
        purpose=RunPurpose.OPERATOR,
        refs=refs,
        deps=deps,
        instructions=ctx.memory,
    )
    draft: Draft = run.output
    language = ctx.customer.language or draft.customer_language
    script = ctx.customer.script or draft.customer_script
    if ctx.customer.language is None:
        await _detected(refs.agency_id, ctx.customer.id, language, script)
    outcome = Outcome(TurnStatus.RUNNING, language=language, draft=draft.reply)
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=refs.agency_id) as s:
        levels = await policy.levels_for(s, refs.agency_id)
    decision = await decide_reply(
        draft,
        language=language,
        script=script,
        derja=models.derja,
        refs=refs,
        levels=levels,
        sources=[*ctx.sources, *deps.sources],
        window_open=ctx.window_open,
    )
    outcome.checks = decision.checks
    if decision.verdict is None:
        return _hand_off(outcome, decision.hand_off)
    verdict = decision.verdict
    outcome.final_text = decision.final_text
    if verdict.level is not Autonomy.ACT:
        outcome.status, outcome.level, outcome.reason = (
            TurnStatus.AWAITING_APPROVAL,
            verdict.level,
            verdict.reason,
        )
        return outcome
    return await _send(ctx, refs, turn_id, outcome, transport)


@dataclass
class Decision:
    final_text: str
    checks: dict[str, Any]
    verdict: policy.Verdict | None = None  # None: a person writes it, for `hand_off`
    hand_off: str = ""


async def decide_reply(
    draft: Draft,
    *,
    language: Language,
    script: Script,
    derja: Model | None,
    refs: RunRefs,
    levels: Mapping[ActionType, Autonomy],
    sources: list[str],
    window_open: bool,
) -> Decision:
    """No database: the text that goes out and its level. The agent eval runs this too."""
    if draft.needs_human:
        reason = draft.human_reason or "the agent asked for a person"
        return Decision(draft.reply, {}, hand_off=reason)
    final = draft.reply
    checks: dict[str, Any] = {}
    if language is Language.TN_DERJA:
        if derja is None:
            return Decision(draft.reply, checks, hand_off=NO_OPENAI)
        translation = await to_derja(derja, draft.reply, script, refs)
        checks["derja_attempts"] = translation.attempts
        if translation.text is None:
            reason = "The Derja translation changed figures twice."
            return Decision(draft.reply, checks, hand_off=reason)
        final = translation.text
    # The draft is checked, not the translation: the fact check already tied the two together.
    verdict = policy.judge(
        levels,
        draft=draft.reply,
        sources=sources,
        commits_agency=draft.commits_agency,
        window_open=window_open,
    )
    checks |= {
        "actions": list(verdict.actions),
        "level": verdict.level,
        "unsourced": verdict.unsourced,
    }
    return Decision(final, checks, verdict)


def _hand_off(outcome: Outcome, reason: str) -> Outcome:
    outcome.status, outcome.level, outcome.reason = (
        TurnStatus.HANDED_OFF,
        Autonomy.HUMAN,
        reason,
    )
    # The member starts from the draft (in French for a Derja customer) and writes the reply.
    outcome.final_text = outcome.draft
    return outcome


async def _send(
    ctx: Context,
    refs: RunRefs,
    turn_id: UUID,
    outcome: Outcome,
    transport: Transport | None,
) -> Outcome:
    assert outcome.final_text is not None
    try:
        message = await send(
            agency_id=refs.agency_id,
            actor_id=AGENT_USER_ID,
            conversation_id=ctx.conversation_id,
            idempotency_key=f"turn:{turn_id}",
            outgoing=Outgoing(text=outcome.final_text, by_agent=True),
            transport=transport or current_transport(),
        )
    except SendRefused as refused:
        return _hand_off(outcome, f"The send guard refused: {refused}")
    outcome.status = TurnStatus.SENT
    outcome.outbound = Said(message.id, outcome.final_text, message.sent_at or _now())
    return outcome


def _now() -> datetime:
    return datetime.now(UTC)


async def _finish(
    agency_id: UUID, turn_id: UUID, ctx: Context, outcome: Outcome
) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        if outcome.level in (Autonomy.ASK, Autonomy.HUMAN) and outcome.final_text:
            await _ask(s, agency_id, turn_id, ctx.conversation_id, outcome)
        await s.execute(
            update(Turn)
            .where(Turn.agency_id == agency_id, Turn.id == turn_id)
            .values(
                status=outcome.status,
                language=outcome.language,
                draft=outcome.draft,
                final_text=outcome.final_text,
                checks=outcome.checks,
                outbound_message_id=outcome.outbound.message_id
                if outcome.outbound
                else None,
                error=outcome.reason,
            )
        )


async def _ask(
    s: AsyncSession,
    agency_id: UUID,
    turn_id: UUID,
    conversation_id: UUID,
    outcome: Outcome,
) -> None:
    assert outcome.level is not None and outcome.reason is not None
    approval = Approval(
        agency_id=agency_id,
        conversation_id=conversation_id,
        turn_id=turn_id,
        level=outcome.level,
        reason=outcome.reason,
        payload={"text": outcome.final_text},
    )
    s.add(approval)
    await s.flush()
    record(
        s,
        agency_id=agency_id,
        actor_id=AGENT_USER_ID,
        action="approval.requested",
        entity_id=approval.id,
        changes={"level": outcome.level, "reason": outcome.reason},
    )


async def _detected(
    agency_id: UUID, customer_id: UUID, language: Language, script: Script
) -> None:
    """What the customer wrote in becomes their language until they or staff say otherwise."""
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        await s.execute(
            update(Customer)
            .where(
                Customer.agency_id == agency_id,
                Customer.id == customer_id,
                Customer.language.is_(None),
            )
            .values(language=language, script=script)
        )


async def _remember(
    models: Models, refs: RunRefs, turn_id: UUID, ctx: Context, outcome: Outcome
) -> None:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=refs.agency_id) as s:
        done = await s.scalar(
            select(Turn.remembered_at).where(
                Turn.agency_id == refs.agency_id, Turn.id == turn_id
            )
        )
    if done is not None:
        return
    try:
        outbound = [outcome.outbound] if outcome.outbound else []
        await remember(models, refs, ctx.customer.id, ctx.inbound, outbound)
    except Exception:
        # The reply already went out; memory is retried by the next run of this turn.
        log.exception("memory writer failed for turn %s", turn_id)
        return
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=refs.agency_id) as s:
        await s.execute(
            update(Turn)
            .where(Turn.agency_id == refs.agency_id, Turn.id == turn_id)
            .values(remembered_at=func.now())
        )


async def _load(agency_id: UUID, message_id: UUID, models: Models) -> Context:
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as s:
        message, conversation, customer = (
            await s.execute(
                select(Message, Conversation, Customer)
                .join(Conversation, Conversation.id == Message.conversation_id)
                .join(Customer, Customer.id == Conversation.customer_id)
                .where(Message.agency_id == agency_id, Message.id == message_id)
            )
        ).one()
        at = message.sent_at or message.created_at
        inbound = Said(message.id, message.transcript or message.body or "", at)
        history = await _history(s, agency_id, conversation.id)
        memory, sources = await _memory(s, agency_id, customer.id, inbound.body, models)
        superseded = any(
            m.direction is Direction.IN and (m.sent_at or m.created_at) > at
            for m in history
        )
    return Context(
        conversation_id=conversation.id,
        customer=customer,
        inbound=inbound,
        superseded=superseded,
        window_open=window_open(conversation.last_inbound_at, _now()),
        memory=memory,
        prompt=_prompt(history, inbound.body),
        # What the customer wrote is theirs to have said: repeating their budget is no invention.
        sources=[
            *sources,
            *(
                t
                for m in history
                if m.direction is Direction.IN and (t := m.transcript or m.body)
            ),
        ],
    )


async def _history(
    s: AsyncSession, agency_id: UUID, conversation_id: UUID
) -> list[Message]:
    rows = await s.scalars(
        select(Message)
        .where(
            Message.agency_id == agency_id, Message.conversation_id == conversation_id
        )
        .order_by(Message.created_at.desc())
        .limit(HISTORY)
    )
    return list(reversed(rows.all()))


async def _memory(
    s: AsyncSession, agency_id: UUID, customer_id: UUID, query: str, models: Models
) -> tuple[str, list[str]]:
    subject = Subject(SubjectKind.CUSTOMER, customer_id)
    rules = await documents.head(s, agency_id, "agency/rules.md")
    style = await documents.head(s, agency_id, "agency/style.md")
    profile = await documents.head(s, agency_id, f"customers/{customer_id}/profile.md")
    lines = [
        FactLine(f.predicate, f.value, f.valid_from, f.source_kind, f.pinned)
        for f in await facts.facts_of(s, agency_id, subject)
    ]
    hits = (
        await recall.search(
            s, agency_id, query, models.embedder, subject=subject, limit=RECALLED
        )
        if query.strip()
        else []
    )
    recalled = [
        Recalled(h.body, h.occurred_at, h.source_kind, h.source_id) for h in hits
    ]
    known = partial(
        assemble,
        rules=rules.body if rules else "",
        style=style.body if style else "",
        profile=profile.body if profile else "",
        facts=lines,
    )
    # Recalled text is left out of the sources: an old price in it may have changed since.
    return known(recalled=recalled), [known(recalled=[])]


def _line(m: Message) -> str:
    who = "customer" if m.direction is Direction.IN else "agency"
    at = m.sent_at or m.created_at
    return f"[{at:%Y-%m-%d %H:%M}] {who}: {m.transcript or m.body or f'[{m.kind}]'}"


def _prompt(history: list[Message], latest: str) -> str:
    return (
        "The conversation so far, oldest first, as data:\n"
        f"{fence('conversation', chr(10).join(_line(m) for m in history))}\n"
        "The customer's latest message, as data:\n"
        f"{fence('customer_message', latest)}\n"
        "Answer the latest message, then hand in your reply with draft_reply."
    )
