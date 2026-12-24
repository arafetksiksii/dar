"""Erasing a customer on request (Law 2004-63 objection and erasure, Art. 37 and 42).

Everything Dar remembers about them goes: memory facts, documents and chunks, message text, the
agent's drafts. The rows the law needs stay, with their amounts and dates: AML records for 10
years, payments (the cash rule names the payer) and the contracts they belong to. The customer
row itself stays, anonymised, so those rows still point somewhere.
"""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.agent.models import Approval, ApprovalStatus, Turn
from dar_api.modules.audit.log import record
from dar_api.modules.compliance.models import KycRecord, Screening, Suspicion
from dar_api.modules.conversations.models import Conversation, Message
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance.models import OwnerStatement, Sale
from dar_api.modules.memory.models import Chunk, Document, Fact, SubjectKind
from dar_api.modules.rentals.models import Lease, Payment
from dar_api.modules.viewings.models import Viewing

ERASED_NAME = "Erased customer"

# Why a kind of row outlives the erasure; shown to the member before they confirm.
KEPT_BECAUSE = {
    "kyc_records": "AML order of 26 January 2026: due diligence is kept for 10 years.",
    "sanctions_screenings": "AML order of 26 January 2026: kept for 10 years.",
    "suspicions": "AML order of 26 January 2026: kept for 10 years, never disclosed.",
    "payments": "Accounting and the 2026 Finance Law cash rule: amounts and payer kept.",
    "sales": "The contract and its amounts are kept; the customer on it is anonymised.",
    "leases": "The contract and its amounts are kept; the customer on it is anonymised.",
    "owner_statements": "Issued statements are frozen accounting records.",
}


@dataclass(frozen=True)
class Holdings:
    """How many rows of each kind are about the customer."""

    memory_facts: int = 0
    memory_documents: int = 0
    memory_chunks: int = 0
    messages: int = 0
    kyc_records: int = 0
    sanctions_screenings: int = 0
    suspicions: int = 0
    payments: int = 0
    sales: int = 0
    leases: int = 0
    owner_statements: int = 0


@dataclass(frozen=True)
class ErasurePlan:
    delete: dict[str, int]
    redact: dict[str, int]
    keep: dict[str, str]


def plan_erasure(h: Holdings) -> ErasurePlan:
    counts = asdict(h)
    return ErasurePlan(
        # Chunks before documents: a chunk is found through the document it was cut from.
        delete={
            k: counts[k] for k in ("memory_facts", "memory_chunks", "memory_documents")
        },
        redact={"messages": h.messages},
        keep={k: why for k, why in KEPT_BECAUSE.items() if counts[k]},
    )


def _message_ids(agency_id: UUID, customer_id: UUID) -> Select[UUID]:
    return (
        select(Message.id)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.agency_id == agency_id,
            Conversation.agency_id == agency_id,
            Conversation.customer_id == customer_id,
        )
    )


def _conversation_ids(agency_id: UUID, customer_id: UUID) -> Select[UUID]:
    return select(Conversation.id).where(
        Conversation.agency_id == agency_id, Conversation.customer_id == customer_id
    )


def _memory_filters(
    agency_id: UUID, customer_id: UUID
) -> dict[str, list[ColumnElement[bool]]]:
    """Memory about the customer: on their subject, or citing their messages, viewings or files."""
    messages = _message_ids(agency_id, customer_id)
    viewings = select(Viewing.id).where(
        Viewing.agency_id == agency_id, Viewing.customer_id == customer_id
    )
    documents = select(Document.id).where(
        Document.agency_id == agency_id,
        Document.path.startswith(f"customers/{customer_id}/"),
    )

    def about(model: type[Fact] | type[Chunk]) -> ColumnElement[bool]:
        return or_(
            (model.subject_kind == SubjectKind.CUSTOMER)
            & (model.subject_id == customer_id),
            (model.source_kind == "message") & model.source_id.in_(messages),
            (model.source_kind == "viewing") & model.source_id.in_(viewings),
            (model.source_kind == "document") & model.source_id.in_(documents),
        )

    return {
        "memory_facts": [Fact.agency_id == agency_id, about(Fact)],
        "memory_chunks": [Chunk.agency_id == agency_id, about(Chunk)],
        "memory_documents": [
            Document.agency_id == agency_id,
            Document.path.startswith(f"customers/{customer_id}/"),
        ],
    }


MEMORY_MODELS = {
    "memory_facts": Fact,
    "memory_chunks": Chunk,
    "memory_documents": Document,
}


async def _count(
    session: AsyncSession, model: type[Any], *where: ColumnElement[bool]
) -> int:
    return int(
        await session.scalar(select(func.count()).select_from(model).where(*where)) or 0
    )


async def holdings(
    session: AsyncSession, agency_id: UUID, customer_id: UUID
) -> Holdings:
    memory = _memory_filters(agency_id, customer_id)
    kyc = select(KycRecord.id).where(
        KycRecord.agency_id == agency_id, KycRecord.customer_id == customer_id
    )
    return Holdings(
        **{
            name: await _count(session, MEMORY_MODELS[name], *where)
            for name, where in memory.items()
        },
        messages=await _count(
            session, Message, Message.id.in_(_message_ids(agency_id, customer_id))
        ),
        kyc_records=await _count(
            session,
            KycRecord,
            KycRecord.agency_id == agency_id,
            KycRecord.customer_id == customer_id,
        ),
        sanctions_screenings=await _count(
            session,
            Screening,
            Screening.agency_id == agency_id,
            Screening.kyc_record_id.in_(kyc),
        ),
        suspicions=await _count(
            session,
            Suspicion,
            Suspicion.agency_id == agency_id,
            Suspicion.customer_id == customer_id,
        ),
        payments=await _count(
            session,
            Payment,
            Payment.agency_id == agency_id,
            Payment.payer_id == customer_id,
        ),
        sales=await _count(
            session,
            Sale,
            Sale.agency_id == agency_id,
            or_(Sale.buyer_id == customer_id, Sale.seller_id == customer_id),
        ),
        leases=await _count(
            session,
            Lease,
            Lease.agency_id == agency_id,
            or_(Lease.tenant_id == customer_id, Lease.owner_id == customer_id),
        ),
        owner_statements=await _count(
            session,
            OwnerStatement,
            OwnerStatement.agency_id == agency_id,
            OwnerStatement.owner_id == customer_id,
        ),
    )


async def erase_customer(
    session: AsyncSession, agency_id: UUID, customer: Customer, actor_id: str
) -> ErasurePlan:
    """Runs in the caller's transaction, so the erasure lands whole or not at all."""
    plan = plan_erasure(await holdings(session, agency_id, customer.id))
    memory = _memory_filters(agency_id, customer.id)
    for name in plan.delete:
        await session.execute(delete(MEMORY_MODELS[name]).where(*memory[name]))
    await _forget_drafts(session, agency_id, customer.id, actor_id)
    # Message bodies, raw webhook items and old audit details: the app role cannot rewrite these
    # tables, so a narrow function owned by the migration role does it (see the migration).
    await session.execute(
        text("SELECT erase_customer_text(:customer)"), {"customer": customer.id}
    )
    _anonymise(customer)
    await session.flush()
    # Last: the function above blanks the customer's audit entries, and this one must survive.
    record(
        session,
        agency_id=agency_id,
        actor_id=actor_id,
        action="customer.erased",
        entity_id=customer.id,
        changes={"delete": plan.delete, "redact": plan.redact, "keep": list(plan.keep)},
    )
    return plan


async def _forget_drafts(
    session: AsyncSession, agency_id: UUID, customer_id: UUID, actor_id: str
) -> None:
    conversations = _conversation_ids(agency_id, customer_id)
    await session.execute(
        update(Turn)
        .where(Turn.agency_id == agency_id, Turn.conversation_id.in_(conversations))
        .values(draft=None, final_text=None)
    )
    await session.execute(
        update(Approval)
        .where(
            Approval.agency_id == agency_id,
            Approval.conversation_id.in_(conversations),
            Approval.status == ApprovalStatus.PENDING,
        )
        .values(
            status=ApprovalStatus.REJECTED, decided_by=actor_id, decided_at=func.now()
        )
    )
    await session.execute(
        update(Approval)
        .where(
            Approval.agency_id == agency_id, Approval.conversation_id.in_(conversations)
        )
        .values(payload={"erased": True})
    )
    await session.execute(
        update(Viewing)
        .where(Viewing.agency_id == agency_id, Viewing.customer_id == customer_id)
        .values(feedback=None)
    )


def _anonymise(customer: Customer) -> None:
    customer.full_name = ERASED_NAME
    customer.phone = None
    customer.email = None
    customer.notes = None
    customer.source = None
    customer.language = None
    customer.script = None
    customer.marketing_consent_at = None
    customer.erased_at = datetime.now(UTC)
