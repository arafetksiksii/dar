"""Bi-temporal facts: the rule that decides what a proposed value does, and the writes it leads to."""

import enum
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.memory.models import AuthorKind, Fact, SubjectKind

# Below this the extractor is guessing; a guess never replaces or creates a fact on its own.
MIN_CONFIDENCE = 0.5


class Decision(enum.StrEnum):
    ADD = "add"
    SUPERSEDE = "supersede"
    IGNORE = "ignore"


@dataclass(frozen=True)
class Current:
    value: Any
    valid_from: datetime
    pinned: bool


@dataclass(frozen=True)
class Proposal:
    value: Any
    confidence: float
    valid_from: datetime
    pinned: bool  # staff corrections are pinned


def decide(current: Current | None, proposal: Proposal) -> Decision:
    """Pure: what a proposed value does to the current one. Staff always win over the agent."""
    if not proposal.pinned:
        if proposal.confidence < MIN_CONFIDENCE:
            return Decision.IGNORE
        if current is not None and current.pinned:
            return Decision.IGNORE
    if current is None:
        return Decision.ADD
    # A late-processed older message must not overwrite what was learnt after it.
    if proposal.valid_from < current.valid_from:
        return Decision.IGNORE
    if proposal.value == current.value and (current.pinned or not proposal.pinned):
        return Decision.IGNORE
    return Decision.SUPERSEDE


@dataclass(frozen=True)
class Subject:
    kind: SubjectKind
    id: UUID


@dataclass(frozen=True)
class Source:
    kind: str
    id: UUID | None


@dataclass(frozen=True)
class Author:
    kind: AuthorKind
    id: str | None  # a member's user id; None for the agent


def _subject_filter(agency_id: UUID, subject: Subject) -> tuple[Any, ...]:
    return (
        Fact.agency_id == agency_id,
        Fact.subject_kind == subject.kind,
        Fact.subject_id == subject.id,
    )


async def record_fact(
    session: AsyncSession,
    agency_id: UUID,
    subject: Subject,
    predicate: str,
    proposal: Proposal,
    *,
    source: Source,
    author: Author,
) -> tuple[Decision, Fact | None]:
    """Applies the rule and writes the outcome; returns the new current row, if one was written."""
    old = await session.scalar(
        select(Fact)
        .where(
            *_subject_filter(agency_id, subject),
            Fact.predicate == predicate,
            Fact.valid_to.is_(None),
        )
        .with_for_update()  # two writers on one predicate take turns
    )
    current = Current(old.value, old.valid_from, old.pinned) if old else None
    decision = decide(current, proposal)
    if decision is Decision.IGNORE:
        return decision, None
    if old is not None:
        # Closed before the insert, so the one-current-value index never sees two.
        await session.execute(
            update(Fact)
            .where(Fact.id == old.id, Fact.agency_id == agency_id)
            .values(valid_to=proposal.valid_from)
        )
    fact = Fact(
        agency_id=agency_id,
        subject_kind=subject.kind,
        subject_id=subject.id,
        predicate=predicate,
        value=proposal.value,
        confidence=proposal.confidence,
        source_kind=source.kind,
        source_id=source.id,
        author_kind=author.kind,
        author_id=author.id,
        valid_from=proposal.valid_from,
        pinned=proposal.pinned,
    )
    session.add(fact)
    await session.flush()
    await session.refresh(fact)
    return decision, fact


async def facts_of(
    session: AsyncSession, agency_id: UUID, subject: Subject, *, history: bool = False
) -> Sequence[Fact]:
    query = select(Fact).where(*_subject_filter(agency_id, subject))
    if not history:
        query = query.where(Fact.valid_to.is_(None))
    rows = await session.scalars(
        query.order_by(Fact.predicate, Fact.valid_from.desc(), Fact.recorded_at.desc())
    )
    return rows.all()


async def pin(session: AsyncSession, agency_id: UUID, fact_id: UUID) -> Fact | None:
    """Staff confirm the current value as it is; only a current row can be pinned."""
    fact = await session.scalar(
        select(Fact).where(
            Fact.id == fact_id, Fact.agency_id == agency_id, Fact.valid_to.is_(None)
        )
    )
    if fact is not None:
        fact.pinned = True
    return fact
