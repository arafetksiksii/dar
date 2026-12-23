"""Hybrid recall: nearest vectors and full-text matches, fused by rank.

Each list alone misses things: embeddings miss names, references and Arabizi spellings; words miss
paraphrase. Reciprocal rank fusion needs no score calibration between the two.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, Select, Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.memory.embeddings import Embedder, Purpose
from dar_api.modules.memory.facts import Source, Subject
from dar_api.modules.memory.models import Chunk
from dar_api.modules.memory.normalise import normalise

RRF_K = 60  # the constant from Cormack et al.; damps the gap between rank 1 and rank 2
CANDIDATES = 40  # per list, before fusion
# Bounds the iterative HNSW scan when the agency filter rejects most neighbours.
MAX_SCAN_TUPLES = 20_000


@dataclass(frozen=True)
class NewChunk:
    body: str
    occurred_at: datetime
    source: Source
    subject: Subject | None = None


@dataclass(frozen=True)
class Hit:
    chunk_id: UUID
    body: str
    occurred_at: datetime
    source_kind: str
    source_id: UUID | None
    score: float


def fuse(
    rankings: Sequence[Sequence[UUID]], k: int = RRF_K
) -> list[tuple[UUID, float]]:
    """Pure reciprocal rank fusion: score = sum of 1 / (k + rank) over the lists an id is in."""
    scores: dict[UUID, float] = {}
    for ranking in rankings:
        for rank, chunk_id in enumerate(ranking, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


async def index_chunks(
    session: AsyncSession,
    agency_id: UUID,
    chunks: Sequence[NewChunk],
    embedder: Embedder,
) -> list[Chunk]:
    vectors = await embedder.embed([c.body for c in chunks], Purpose.DOCUMENT)
    rows = [
        Chunk(
            agency_id=agency_id,
            subject_kind=c.subject.kind if c.subject else None,
            subject_id=c.subject.id if c.subject else None,
            source_kind=c.source.kind,
            source_id=c.source.id,
            occurred_at=c.occurred_at,
            body=c.body,
            normalised=normalise(c.body),
            embedding=vector,
            embedding_model=embedder.name,
        )
        for c, vector in zip(chunks, vectors, strict=True)
    ]
    session.add_all(rows)
    await session.flush()
    return rows


def _scoped(agency_id: UUID, subject: Subject | None) -> Select[UUID]:
    query = select(Chunk.id).where(Chunk.agency_id == agency_id)
    if subject is not None:
        query = query.where(
            Chunk.subject_kind == subject.kind, Chunk.subject_id == subject.id
        )
    return query


async def _nearest(
    session: AsyncSession,
    agency_id: UUID,
    subject: Subject | None,
    vector: list[float],
    model: str,
) -> list[UUID]:
    # Without iterative scans, HNSW hands back its top 40 before the agency filter runs, and a
    # small agency among large ones gets almost nothing back. Transaction-local, like tenancy.
    await session.execute(
        select(
            func.set_config("hnsw.iterative_scan", "relaxed_order", True),
            func.set_config("hnsw.max_scan_tuples", str(MAX_SCAN_TUPLES), True),
        )
    )
    distance = Chunk.embedding.cosine_distance(vector)
    nearest = (
        _scoped(agency_id, subject)
        .add_columns(distance.label("distance"))
        .where(Chunk.embedding_model == model)
        .order_by(distance)
        .limit(CANDIDATES)
        .cte("nearest")
        .prefix_with("MATERIALIZED")
    )
    # relaxed_order may return neighbours slightly out of order; sort them again here.
    rows = await session.scalars(select(nearest.c.id).order_by(nearest.c.distance))
    return list(rows)


def _any_word(text: str) -> ColumnElement[str]:
    # plainto_tsquery escapes the user's text, then its ANDs become ORs: any shared word counts.
    anded = cast(func.plainto_tsquery("simple", text), Text)
    return cast(func.replace(anded, "&", "|"), TSQUERY)


async def _matching(
    session: AsyncSession, agency_id: UUID, subject: Subject | None, query: str
) -> list[UUID]:
    words = _any_word(query).op("||")(_any_word(normalise(query)))
    rows = await session.scalars(
        _scoped(agency_id, subject)
        .where(Chunk.search.op("@@")(words))
        .order_by(func.ts_rank_cd(Chunk.search, words).desc())
        .limit(CANDIDATES)
    )
    return list(rows)


async def search(
    session: AsyncSession,
    agency_id: UUID,
    query: str,
    embedder: Embedder,
    *,
    subject: Subject | None = None,
    limit: int = 8,
) -> list[Hit]:
    [vector] = await embedder.embed([query], Purpose.QUERY)
    nearest = await _nearest(session, agency_id, subject, vector, embedder.name)
    matching = await _matching(session, agency_id, subject, query)
    fused = fuse([nearest, matching])[:limit]
    found = {
        c.id: c
        for c in await session.scalars(
            select(Chunk).where(
                Chunk.agency_id == agency_id, Chunk.id.in_([i for i, _ in fused])
            )
        )
    }
    return [
        Hit(
            chunk_id=i,
            body=found[i].body,
            occurred_at=found[i].occurred_at,
            source_kind=found[i].source_kind,
            source_id=found[i].source_id,
            score=score,
        )
        for i, score in fused
        if i in found
    ]
