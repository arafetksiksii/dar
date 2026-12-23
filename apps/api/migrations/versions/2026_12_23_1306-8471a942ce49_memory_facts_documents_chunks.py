"""memory facts documents chunks

Revision ID: 8471a942ce49
Revises: 9d0f0b72eabd
Create Date: 2026-12-23 13:06:55.037075

"""

import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import HALFVEC
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8471a942ce49"
down_revision: Union[str, Sequence[str], None] = "9d0f0b72eabd"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Two tables share each type, so they are created once here rather than by each create_table.
SUBJECT_KIND = postgresql.ENUM(
    "customer", "property", "agency", name="memory_subject_kind", create_type=False
)
AUTHOR_KIND = postgresql.ENUM(
    "member", "agent", name="memory_author_kind", create_type=False
)


def _common() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("agency_id", sa.Uuid(), nullable=False),
    ]


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    SUBJECT_KIND.create(op.get_bind())
    AUTHOR_KIND.create(op.get_bind())

    op.create_table(
        "memory_facts",
        *_common(),
        sa.Column("subject_kind", SUBJECT_KIND, nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("predicate", sa.String(length=80), nullable=False),
        sa.Column("value", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("source_kind", sa.String(length=40), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("author_kind", AUTHOR_KIND, nullable=False),
        sa.Column("author_id", sa.String(length=64), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "pinned", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["agency_id"],
            ["agencies.id"],
            name=op.f("fk_memory_facts_agency_id_agencies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_id"], ["users.id"], name=op.f("fk_memory_facts_author_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_facts")),
    )
    op.create_index(
        op.f("ix_memory_facts_agency_id"), "memory_facts", ["agency_id"], unique=False
    )
    op.create_index(
        "ix_memory_facts_subject",
        "memory_facts",
        ["agency_id", "subject_kind", "subject_id", "predicate", "valid_from"],
        unique=False,
    )
    op.create_index(
        "uq_memory_facts_current",
        "memory_facts",
        ["agency_id", "subject_kind", "subject_id", "predicate"],
        unique=True,
        postgresql_where=sa.text("valid_to IS NULL"),
    )

    op.create_table(
        "memory_documents",
        *_common(),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_kind", AUTHOR_KIND, nullable=False),
        sa.Column("author_id", sa.String(length=64), nullable=True),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["agency_id"],
            ["agencies.id"],
            name=op.f("fk_memory_documents_agency_id_agencies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["users.id"],
            name=op.f("fk_memory_documents_author_id_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_documents")),
        sa.UniqueConstraint(
            "agency_id",
            "path",
            "version",
            name=op.f("uq_memory_documents_agency_id_path_version"),
        ),
    )
    op.create_index(
        op.f("ix_memory_documents_agency_id"),
        "memory_documents",
        ["agency_id"],
        unique=False,
    )

    op.create_table(
        "memory_chunks",
        *_common(),
        sa.Column("subject_kind", SUBJECT_KIND, nullable=True),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("source_kind", sa.String(length=40), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("normalised", sa.Text(), nullable=False),
        sa.Column(
            "search",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', body) || to_tsvector('simple', normalised)",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("embedding", HALFVEC(dim=768), nullable=False),
        sa.Column("embedding_model", sa.String(length=80), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["agency_id"],
            ["agencies.id"],
            name=op.f("fk_memory_chunks_agency_id_agencies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memory_chunks")),
    )
    op.create_index(
        op.f("ix_memory_chunks_agency_id"), "memory_chunks", ["agency_id"], unique=False
    )
    op.create_index(
        "ix_memory_chunks_subject",
        "memory_chunks",
        ["agency_id", "subject_kind", "subject_id"],
        unique=False,
    )
    op.create_index(
        "ix_memory_chunks_search",
        "memory_chunks",
        ["search"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "ix_memory_chunks_embedding",
        "memory_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "halfvec_cosine_ops"},
    )

    # asyncpg runs one statement per call; statements end with a semicolon at the end of a line.
    for statement in re.split(r";\s*$", ROW_SECURITY, flags=re.M):
        if statement.strip():
            op.execute(statement)


# Same rule as every agency-owned table: Postgres filters by the transaction's agency. Versions
# are never updated, only added; DELETE is kept for erasure.
ROW_SECURITY = """
GRANT SELECT, INSERT, UPDATE, DELETE ON memory_facts TO dar_app;
GRANT SELECT, INSERT, DELETE ON memory_documents, memory_chunks TO dar_app;

-- security_invoker: the view reads as the caller, so row-level security still applies through it.
CREATE VIEW memory_document_heads WITH (security_invoker = true) AS
  SELECT DISTINCT ON (agency_id, path) *
  FROM memory_documents
  ORDER BY agency_id, path, version DESC;
GRANT SELECT ON memory_document_heads TO dar_app;
""" + "".join(
    f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY agency_rows ON {table}
  USING (agency_id = app_agency()) WITH CHECK (agency_id = app_agency());
"""
    for table in ("memory_facts", "memory_documents", "memory_chunks")
)


def downgrade() -> None:
    op.execute("DROP VIEW memory_document_heads")
    op.drop_table("memory_chunks")
    op.drop_table("memory_documents")
    op.drop_table("memory_facts")
    AUTHOR_KIND.drop(op.get_bind())
    SUBJECT_KIND.drop(op.get_bind())
    op.execute("DROP EXTENSION vector")
