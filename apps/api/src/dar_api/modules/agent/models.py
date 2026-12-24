"""The operator's records: every model call, each turn, the agency's autonomy rules and approvals."""

import enum
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from dar_api.core.models import (
    AgencyOwned,
    Base,
    CreatedMixin,
    IdMixin,
    UpdatedMixin,
    pg_enum,
)

# A users row made by the migration, so messages and facts the agent writes name it as author.
AGENT_USER_ID = "dar-agent"


class RunPurpose(enum.StrEnum):
    OPERATOR = "operator"
    DERJA = "derja"
    EXTRACT_FACTS = "extract_facts"
    LISTING_CONTENT = "listing_content"
    TRANSCRIBE = "transcribe"
    DESCRIBE_IMAGE = "describe_image"


class RunStatus(enum.StrEnum):
    OK = "ok"
    ERROR = "error"


class Autonomy(enum.StrEnum):
    """Ordered from most to least freedom; the strictest level an action touches wins."""

    ACT = "act"
    ASK = "ask"
    HUMAN = "human"


class ActionType(enum.StrEnum):
    REPLY = "reply"  # answering an inbound enquiry with facts from the database
    UNSOURCED_FACT = (
        "unsourced_fact"  # a price or other figure no tool returned this turn
    )
    COMMITMENT = (
        "commitment"  # a promise on the agency's behalf: a hold, a discount, terms
    )
    OUTSIDE_WINDOW = "outside_window"  # the customer last wrote more than 24 hours ago
    # Messages Dar starts on its own, from the worker rather than a customer's message.
    REMINDER = "reminder"  # rent due or overdue, a viewing tomorrow
    RENEWAL_QUESTION = "renewal_question"  # asking a tenant whether they renew
    LEAD_RECOVERY = (
        "lead_recovery"  # offering a new or cheaper listing to a past enquirer
    )
    PUBLISH = (
        "publish"  # listing copy and posts going out to portals and social accounts
    )


class ApprovalStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    EDITED = "edited"  # approved with the member's own text
    REJECTED = "rejected"


class TurnStatus(enum.StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SENT = "sent"
    AWAITING_APPROVAL = "awaiting_approval"
    HANDED_OFF = "handed_off"
    SKIPPED = "skipped"  # a newer message arrived; its turn answers both
    FAILED = "failed"


class AiRun(Base, IdMixin, AgencyOwned, CreatedMixin):
    """One model call, kept for cost and debugging. The app role may only add rows."""

    __tablename__ = "ai_runs"
    __table_args__ = (Index("ix_ai_runs_agency_usage", "agency_id", "created_at"),)

    purpose: Mapped[RunPurpose] = mapped_column(pg_enum(RunPurpose, "ai_run_purpose"))
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    # USD; null when the price list does not know the model.
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int] = mapped_column(Integer)
    status: Mapped[RunStatus] = mapped_column(pg_enum(RunStatus, "ai_run_status"))
    error: Mapped[str | None] = mapped_column(Text)
    conversation_id: Mapped[UUID | None]
    message_id: Mapped[UUID | None]


class Policy(Base, IdMixin, AgencyOwned, UpdatedMixin):
    """An agency's override of one action's default autonomy; no row means the default."""

    __tablename__ = "agent_policies"
    __table_args__ = (UniqueConstraint("agency_id", "action"),)

    action: Mapped[ActionType] = mapped_column(pg_enum(ActionType, "agent_action"))
    level: Mapped[Autonomy] = mapped_column(pg_enum(Autonomy, "autonomy"))
    updated_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class Approval(Base, IdMixin, AgencyOwned, CreatedMixin):
    """The exact message the agent wants to send, waiting for a member to approve, edit or reject."""

    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_agency_status", "agency_id", "status"),)

    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"))
    turn_id: Mapped[UUID | None] = mapped_column(ForeignKey("agent_turns.id"))
    level: Mapped[Autonomy] = mapped_column(pg_enum(Autonomy, "autonomy"))
    # Why it waits: the actions that asked for a person, or the hand-off reason.
    reason: Mapped[str] = mapped_column(Text)
    # {"text": ...}: approving sends exactly this, nothing the model says later.
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[ApprovalStatus] = mapped_column(
        pg_enum(ApprovalStatus, "approval_status"),
        server_default=ApprovalStatus.PENDING,
    )
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_message_id: Mapped[UUID | None] = mapped_column(ForeignKey("messages.id"))


class Turn(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """One agent turn per inbound message: the unique key is what makes a retry run it once."""

    __tablename__ = "agent_turns"
    __table_args__ = (UniqueConstraint("agency_id", "inbound_message_id"),)

    inbound_message_id: Mapped[UUID] = mapped_column(ForeignKey("messages.id"))
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"))
    status: Mapped[TurnStatus] = mapped_column(
        pg_enum(TurnStatus, "turn_status"), server_default=TurnStatus.PENDING
    )
    attempts: Mapped[int] = mapped_column(Integer, server_default="0")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    language: Mapped[str | None] = mapped_column(String(16))
    draft: Mapped[str | None] = mapped_column(Text)
    # The text that went out or waits for approval (the Derja text for Derja customers).
    final_text: Mapped[str | None] = mapped_column(Text)
    # Fact-check mismatches per attempt, the actions touched and the level they led to.
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    outbound_message_id: Mapped[UUID | None] = mapped_column(ForeignKey("messages.id"))
    error: Mapped[str | None] = mapped_column(Text)
    # Set once the memory writer has indexed the turn, so a re-run never indexes it twice.
    remembered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
