"""image descriptions and content calendar

Revision ID: 10e7721fcd90
Revises: c830284f3925
Create Date: 2026-12-24 14:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "10e7721fcd90"
down_revision: str | Sequence[str] | None = "c830284f3925"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Postgres cannot drop an enum value, so downgrade leaves these; IF NOT EXISTS lets the next
    # upgrade run.
    op.execute("ALTER TYPE ai_run_purpose ADD VALUE IF NOT EXISTS 'describe_image'")
    op.execute("ALTER TYPE job_kind ADD VALUE IF NOT EXISTS 'content_calendar'")


def downgrade() -> None:
    """Downgrade schema."""
    # The enum values stay, so rows using them go: the code before this revision cannot read them.
    op.execute("DELETE FROM jobs WHERE kind = 'content_calendar'")
    op.execute("DELETE FROM ai_runs WHERE purpose = 'describe_image'")
    # The code before this revision reads a transcript in place of the body, hiding the caption.
    op.execute("UPDATE messages SET transcript = NULL WHERE kind = 'image'")
