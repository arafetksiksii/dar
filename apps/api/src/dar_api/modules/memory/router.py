"""The dashboard's view of memory: read and correct documents and facts, undo, and search."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError

from dar_api.core.config import get_settings
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.memory import documents, facts, recall
from dar_api.modules.memory.documents import Edit, Path
from dar_api.modules.memory.embeddings import Embedder, GeminiEmbedder
from dar_api.modules.memory.facts import Author, Decision, Proposal, Source, Subject
from dar_api.modules.memory.models import AuthorKind, Document, SubjectKind

router = APIRouter(prefix="/memory", tags=["memory"])

Reason = Annotated[str, Field(min_length=1, max_length=500)]
Predicate = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,79}$")]


def get_embedder() -> Embedder:
    key = get_settings().gemini_api_key
    if not key:
        raise HTTPException(503, "Memory search is not configured.")
    return GeminiEmbedder(key)


def _staff(acting: Acting) -> Author:
    return Author(AuthorKind.MEMBER, acting.user_id)


@contextmanager
def _no_conflict() -> Iterator[None]:
    # Two writers on one document version or one current fact collide on a unique index.
    try:
        yield
    except IntegrityError as error:
        raise HTTPException(
            409, "Someone changed this meanwhile; reload it."
        ) from error


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    path: str
    version: int
    body: str
    author_kind: AuthorKind
    author_id: str | None
    reason: str
    created_at: datetime


class DocumentIn(BaseModel):
    path: Path
    body: Annotated[str, Field(max_length=documents.MAX_DOC_CHARS)]
    reason: Reason = "Edited in the dashboard"


class EditsIn(BaseModel):
    edits: list[Edit] = Field(min_length=1, max_length=20)
    reason: Reason = "Edited in the dashboard"


class EditsOut(BaseModel):
    written: list[DocumentOut]
    rejected: list[str]


class RevertIn(BaseModel):
    path: Path
    version: Annotated[int, Field(ge=1)]


def _audit_version(acting: Acting, doc: Document | None) -> None:
    if doc is not None:
        acting.audit(
            "memory.document_changed",
            doc.id,
            {"path": doc.path, "version": doc.version, "reason": doc.reason},
        )


@router.get("/documents")
async def list_documents(
    acting: ActingFor, prefix: Annotated[str, Query(max_length=200)] = ""
) -> list[DocumentOut]:
    heads = await documents.list_heads(acting.session, acting.agency_id, prefix)
    return [DocumentOut.model_validate(d) for d in heads]


@router.get("/document")
async def get_document(acting: ActingFor, path: Path) -> DocumentOut:
    doc = await documents.head(acting.session, acting.agency_id, path)
    if doc is None:
        raise HTTPException(404, "No such document.")
    return DocumentOut.model_validate(doc)


@router.get("/document/versions")
async def list_versions(acting: ActingFor, path: Path) -> list[DocumentOut]:
    rows = await documents.versions(acting.session, acting.agency_id, path)
    return [DocumentOut.model_validate(d) for d in rows]


@router.put("/document")
async def write_document(body: DocumentIn, acting: ActingFor) -> DocumentOut | None:
    """Saves the whole body as the next version; null when nothing changed."""
    with _no_conflict():
        doc = await documents.write_version(
            acting.session,
            acting.agency_id,
            body.path,
            body.body.strip() + "\n",
            author=_staff(acting),
            reason=body.reason,
        )
    _audit_version(acting, doc)
    return DocumentOut.model_validate(doc) if doc else None


@router.post("/document/edits")
async def edit_documents(body: EditsIn, acting: ActingFor) -> EditsOut:
    """The same checked edits the agent makes, authored by a member."""
    with _no_conflict():
        result = await documents.apply_edits(
            acting.session,
            acting.agency_id,
            body.edits,
            author=_staff(acting),
            reason=body.reason,
        )
    for doc in result.written:
        _audit_version(acting, doc)
    return EditsOut(
        written=[DocumentOut.model_validate(d) for d in result.written],
        rejected=[f"{edit.op} {edit.path}: {why}" for edit, why in result.rejected],
    )


@router.post("/document/revert")
async def revert_document(body: RevertIn, acting: ActingFor) -> DocumentOut | None:
    try:
        with _no_conflict():
            doc = await documents.revert(
                acting.session,
                acting.agency_id,
                body.path,
                body.version,
                author=_staff(acting),
            )
    except LookupError as error:
        raise HTTPException(404, "No such version.") from error
    _audit_version(acting, doc)
    return DocumentOut.model_validate(doc) if doc else None


class FactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_kind: SubjectKind
    subject_id: UUID
    predicate: str
    value: Any
    confidence: float
    source_kind: str
    source_id: UUID | None
    author_kind: AuthorKind
    author_id: str | None
    valid_from: datetime
    valid_to: datetime | None
    recorded_at: datetime
    pinned: bool


class CorrectionIn(BaseModel):
    subject_kind: SubjectKind
    subject_id: UUID
    predicate: Predicate
    value: Any


class CorrectionOut(BaseModel):
    decision: Decision
    fact: FactOut | None


@router.get("/facts")
async def list_facts(
    acting: ActingFor,
    subject_kind: SubjectKind,
    subject_id: UUID,
    history: bool = False,
) -> list[FactOut]:
    """Current values, or with history every value each predicate ever had."""
    rows = await facts.facts_of(
        acting.session,
        acting.agency_id,
        Subject(subject_kind, subject_id),
        history=history,
    )
    return [FactOut.model_validate(f) for f in rows]


@router.post("/facts")
async def correct_fact(body: CorrectionIn, acting: ActingFor) -> CorrectionOut:
    """A member's value as of now, pinned so the agent cannot overwrite it."""
    with _no_conflict():
        decision, fact = await facts.record_fact(
            acting.session,
            acting.agency_id,
            Subject(body.subject_kind, body.subject_id),
            body.predicate,
            Proposal(
                value=body.value,
                confidence=1.0,
                valid_from=datetime.now(UTC),
                pinned=True,
            ),
            source=Source("staff", None),
            author=_staff(acting),
        )
    if fact is not None:
        acting.audit(
            "memory.fact_corrected",
            fact.id,
            {"predicate": fact.predicate, "value": fact.value},
        )
    return CorrectionOut(
        decision=decision, fact=FactOut.model_validate(fact) if fact else None
    )


@router.post("/facts/{fact_id}/pin")
async def pin_fact(fact_id: UUID, acting: ActingFor) -> FactOut:
    fact = await facts.pin(acting.session, acting.agency_id, fact_id)
    if fact is None:
        raise HTTPException(404, "No such current fact.")
    await acting.session.flush()
    acting.audit("memory.fact_pinned", fact.id, {"predicate": fact.predicate})
    return FactOut.model_validate(fact)


class HitOut(BaseModel):
    chunk_id: UUID
    body: str
    occurred_at: datetime
    source_kind: str
    source_id: UUID | None
    score: float


@router.get("/search")
async def search_memory(
    acting: ActingFor,
    embedder: Annotated[Embedder, Depends(get_embedder)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    subject_kind: SubjectKind | None = None,
    subject_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 8,
) -> list[HitOut]:
    if (subject_kind is None) != (subject_id is None):
        raise HTTPException(422, "Give both subject_kind and subject_id, or neither.")
    subject = Subject(subject_kind, subject_id) if subject_kind and subject_id else None
    hits = await recall.search(
        acting.session, acting.agency_id, q, embedder, subject=subject, limit=limit
    )
    return [HitOut(**hit.__dict__) for hit in hits]
