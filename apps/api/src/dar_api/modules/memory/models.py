"""Memory layers 2 to 4: bi-temporal facts, versioned markdown documents and recall chunks.

A subject (customer, property, agency) and a source (message, call, document) are referenced by
kind and id, not by foreign key, so memory can point at tables other modules own.
"""

import enum
from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import AgencyOwned, Base, CreatedMixin, IdMixin, pg_enum

# gemini-embedding-2 truncated to 768: halfvec keeps a chunk's vector at 1.5 KB.
EMBEDDING_DIMS = 768


class SubjectKind(enum.StrEnum):
    CUSTOMER = "customer"
    PROPERTY = "property"
    AGENCY = "agency"


class AuthorKind(enum.StrEnum):
    MEMBER = "member"
    AGENT = "agent"


class Fact(Base, IdMixin, AgencyOwned):
    """One value of one predicate about one subject, for the time it held true.

    A new value closes the old row (valid_to) instead of replacing it, so the agent can say what
    changed and when.
    """

    __tablename__ = "memory_facts"
    __table_args__ = (
        Index(
            "ix_memory_facts_subject",
            "agency_id",
            "subject_kind",
            "subject_id",
            "predicate",
            "valid_from",
        ),
        # One current value per predicate; two writers racing on it collide here.
        Index(
            "uq_memory_facts_current",
            "agency_id",
            "subject_kind",
            "subject_id",
            "predicate",
            unique=True,
            postgresql_where=text("valid_to IS NULL"),
        ),
    )

    subject_kind: Mapped[SubjectKind] = mapped_column(
        pg_enum(SubjectKind, "memory_subject_kind")
    )
    subject_id: Mapped[UUID]
    predicate: Mapped[str] = mapped_column(String(80))  # "budget_max", "wants_area"
    value: Mapped[Any] = mapped_column(JSONB)
    confidence: Mapped[float] = mapped_column(Float)
    source_kind: Mapped[str] = mapped_column(String(40))  # "message", "staff"
    source_id: Mapped[UUID | None]
    author_kind: Mapped[AuthorKind] = mapped_column(
        pg_enum(AuthorKind, "memory_author_kind")
    )
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    # When it became true in the world, and when it stopped (null: still true).
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When Dar learnt it.
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set by staff: the agent cannot supersede a pinned value.
    pinned: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))


class Document(Base, IdMixin, AgencyOwned, CreatedMixin):
    """One version of one markdown document. A change adds a version; none is rewritten."""

    __tablename__ = "memory_documents"
    __table_args__ = (UniqueConstraint("agency_id", "path", "version"),)

    path: Mapped[str] = mapped_column(String(200))  # "customers/<id>/profile.md"
    version: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)
    author_kind: Mapped[AuthorKind] = mapped_column(
        pg_enum(AuthorKind, "memory_author_kind")
    )
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(500))


class Chunk(Base, IdMixin, AgencyOwned, CreatedMixin):
    """A recallable piece of a message, transcript or document, searchable by meaning and by words."""

    __tablename__ = "memory_chunks"
    __table_args__ = (
        Index("ix_memory_chunks_subject", "agency_id", "subject_kind", "subject_id"),
        Index("ix_memory_chunks_search", "search", postgresql_using="gin"),
        Index(
            "ix_memory_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
        ),
    )

    subject_kind: Mapped[SubjectKind | None] = mapped_column(
        pg_enum(SubjectKind, "memory_subject_kind")
    )
    subject_id: Mapped[UUID | None]
    source_kind: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[UUID | None]
    # When the source was said or written, so a recalled item can be dated.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    body: Mapped[str] = mapped_column(Text)
    # Arabizi and spelling variants folded together (see normalise.py).
    normalised: Mapped[str] = mapped_column(Text)
    # 'simple': no stemmer fits a Derja, Arabic and French mix.
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', body) || to_tsvector('simple', normalised)",
            persisted=True,
        ),
    )
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(EMBEDDING_DIMS))
    # Vectors from two models are not comparable; search only reads its own model's.
    embedding_model: Mapped[str] = mapped_column(String(80))
