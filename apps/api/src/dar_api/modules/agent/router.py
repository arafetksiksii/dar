"""The dashboard's view of the agent: approvals to decide, autonomy rules, and model spend."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert

from dar_api.modules.agencies.acting import ActingFor
from dar_api.modules.agencies.models import MemberRole
from dar_api.modules.agent.models import (
    ActionType,
    AiRun,
    Approval,
    ApprovalStatus,
    Autonomy,
    Policy,
    RunPurpose,
    RunStatus,
)
from dar_api.modules.agent.policy import levels_for
from dar_api.modules.conversations.guard import Outgoing, SendRefused, send
from dar_api.modules.conversations.transport import current_transport

router = APIRouter(tags=["agent"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    conversation_id: UUID
    turn_id: UUID | None
    level: Autonomy
    reason: str
    payload: dict[str, Any]
    status: ApprovalStatus
    decided_by: str | None
    decided_at: datetime | None
    sent_message_id: UUID | None
    created_at: datetime


class DecisionIn(BaseModel):
    """Approve sends the payload as it is; approve with text sends the member's text instead."""

    decision: Literal["approve", "reject"]
    text: str | None = Field(default=None, min_length=1, max_length=4096)

    @model_validator(mode="after")
    def text_only_on_approve(self) -> "DecisionIn":
        if self.text is not None and self.decision == "reject":
            raise ValueError("A rejection carries no text.")
        return self


class PolicyOut(BaseModel):
    action: ActionType
    level: Autonomy


class PolicyIn(BaseModel):
    level: Autonomy


class UsageOut(BaseModel):
    purpose: RunPurpose
    runs: int
    errors: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


@router.get("/approvals")
async def list_approvals(
    acting: ActingFor,
    status: ApprovalStatus | None = ApprovalStatus.PENDING,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ApprovalOut]:
    query = select(Approval).where(Approval.agency_id == acting.agency_id)
    if status is not None:
        query = query.where(Approval.status == status)
    rows = await acting.session.scalars(
        query.order_by(Approval.created_at.desc()).limit(limit)
    )
    return [ApprovalOut.model_validate(a) for a in rows]


@router.post("/approvals/{approval_id}/decision")
async def decide(approval_id: UUID, body: DecisionIn, acting: ActingFor) -> ApprovalOut:
    approval = await acting.session.scalar(
        select(Approval)
        .where(Approval.agency_id == acting.agency_id, Approval.id == approval_id)
        .with_for_update()  # two members deciding at once take turns; the second sees it decided
    )
    if approval is None:
        raise HTTPException(404, "No such approval.")
    if approval.status is not ApprovalStatus.PENDING:
        raise HTTPException(409, "This approval is already decided.")
    if body.decision == "approve":
        text = body.text or str(approval.payload["text"])
        edited = body.text is not None and body.text != approval.payload["text"]
        # Outside the window only the approved template can go; the member's own words cannot.
        template = approval.payload.get("template") if body.text is None else None
        # Text the agent wrote is still the agent's once a member approves it unchanged.
        outgoing = (
            Outgoing(template=template)
            if template
            else Outgoing(text=text, by_agent=not edited)
        )
        await _send(acting, approval, outgoing)
        approval.status = ApprovalStatus.EDITED if edited else ApprovalStatus.APPROVED
        if edited:
            approval.payload = {**approval.payload, "sent_text": text}
    else:
        approval.status = ApprovalStatus.REJECTED
    approval.decided_by = acting.user_id
    approval.decided_at = datetime.now(UTC)
    await acting.session.flush()
    acting.audit(f"approval.{approval.status}", approval.id, {"text": body.text})
    return ApprovalOut.model_validate(approval)


async def _send(acting: ActingFor, approval: Approval, outgoing: Outgoing) -> None:
    # Keyed on the approval: approving again after a crash finds the first send, never a second.
    try:
        message = await send(
            agency_id=acting.agency_id,
            actor_id=acting.user_id,
            conversation_id=approval.conversation_id,
            idempotency_key=f"approval:{approval.id}",
            outgoing=outgoing,
            transport=current_transport(),
        )
    except SendRefused as refused:
        raise HTTPException(409, str(refused)) from refused
    approval.sent_message_id = message.id


@router.get("/policies")
async def list_policies(acting: ActingFor) -> list[PolicyOut]:
    levels = await levels_for(acting.session, acting.agency_id)
    return [PolicyOut(action=a, level=levels[a]) for a in ActionType]


@router.put("/policies/{action}")
async def set_policy(
    action: ActionType, body: PolicyIn, acting: ActingFor
) -> PolicyOut:
    if acting.role not in ADMINS:
        raise HTTPException(
            403, "Only an owner or a manager can change the agent's rules."
        )
    policy_id = await acting.session.scalar(
        insert(Policy)
        .values(
            agency_id=acting.agency_id,
            action=action,
            level=body.level,
            updated_by=acting.user_id,
        )
        .on_conflict_do_update(
            constraint="uq_agent_policies_agency_id_action",
            set_={
                "level": body.level,
                "updated_by": acting.user_id,
                "updated_at": func.now(),
            },
        )
        .returning(Policy.id)
    )
    assert policy_id is not None
    acting.audit("policy.changed", policy_id, {"action": action, "level": body.level})
    return PolicyOut(action=action, level=body.level)


@router.get("/ai-runs/usage")
async def usage(
    acting: ActingFor,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> list[UsageOut]:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await acting.session.execute(
        select(
            AiRun.purpose,
            func.count(),
            func.count(case((AiRun.status == RunStatus.ERROR, 1))),
            func.coalesce(func.sum(AiRun.input_tokens), 0),
            func.coalesce(func.sum(AiRun.output_tokens), 0),
            func.coalesce(func.sum(AiRun.cost_usd), 0),
        )
        .where(AiRun.agency_id == acting.agency_id, AiRun.created_at >= since)
        .group_by(AiRun.purpose)
        .order_by(AiRun.purpose)
    )
    return [
        UsageOut(
            purpose=p, runs=n, errors=e, input_tokens=i, output_tokens=o, cost_usd=c
        )
        for p, n, e, i, o, c in rows
    ]
