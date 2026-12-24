"""voice transcripts and worker schedules

Revision ID: c830284f3925
Revises: db47c787f3e1
Create Date: 2026-12-24 10:00:00.000000

"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c830284f3925"
down_revision: str | Sequence[str] | None = "db47c787f3e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("messages", sa.Column("transcript", sa.Text(), nullable=True))
    # asyncpg runs one statement per call; statements end with a semicolon at the end of a line.
    for statement in re.split(r";\s*$", UPGRADE, flags=re.M):
        if statement.strip():
            op.execute(statement)
    op.execute(erase_customer_text(", transcript = NULL"))


# The transcript is derived, not what the customer sent, so the app role may write it. Postgres
# cannot drop an enum value, so downgrade leaves these; IF NOT EXISTS lets the next upgrade run.
UPGRADE = """
ALTER TYPE ai_run_purpose ADD VALUE IF NOT EXISTS 'transcribe';
ALTER TYPE job_kind ADD VALUE IF NOT EXISTS 'retention';
ALTER TYPE job_kind ADD VALUE IF NOT EXISTS 'portal_sync';
GRANT UPDATE (transcript) ON messages TO dar_app;
"""


def erase_customer_text(also_blank: str) -> str:
    """The erasure function of db47c787f3e1; a transcript holds the customer's words too."""
    return f"""
CREATE OR REPLACE FUNCTION erase_customer_text(p_customer uuid) RETURNS void
  LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
  IF app_agency() IS NULL THEN
    RAISE EXCEPTION 'erase_customer_text needs an agency';
  END IF;
  UPDATE inbound_events e SET payload = '{{"erased": true}}'::jsonb
    FROM messages m JOIN conversations c ON c.id = m.conversation_id
    WHERE c.customer_id = p_customer AND e.agency_id = app_agency()
      AND m.agency_id = app_agency() AND c.agency_id = app_agency()
      AND e.provider_message_id = m.provider_message_id;
  UPDATE messages m SET body = NULL, media = NULL{also_blank}
    FROM conversations c
    WHERE c.id = m.conversation_id AND c.customer_id = p_customer
      AND m.agency_id = app_agency() AND c.agency_id = app_agency();
  UPDATE audit_log SET changes = '{{"erased": true}}'::jsonb
    WHERE agency_id = app_agency() AND entity_id = p_customer;
END $$
"""


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(erase_customer_text(""))
    # The enum values stay, so rows using them go: the code before this revision cannot read them.
    op.execute("DELETE FROM jobs WHERE kind IN ('retention', 'portal_sync')")
    op.execute("DELETE FROM ai_runs WHERE purpose = 'transcribe'")
    op.drop_column("messages", "transcript")
