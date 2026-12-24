"""The retention engine: leads that never became a deal are erased once the agency's period passes.

Anyone tied to a sale, a lease, a payment or an AML record is out of scope: those rows follow
their own legal periods (AML 10 years) and are never purged by this job.
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Exists, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.tenancy import scoped_session
from dar_api.modules.compliance.erasure import erase_customer
from dar_api.modules.compliance.models import KycRecord, Suspicion
from dar_api.modules.conversations.models import Conversation
from dar_api.modules.customers.models import Customer
from dar_api.modules.finance.models import Sale
from dar_api.modules.rentals.models import Lease, Payment
from dar_api.modules.settings.router import settings_of

# A users row made by the migration, so the job's erasures name it in the audit log.
RETENTION_USER_ID = "dar-retention"


def past_retention(
    leads: Iterable[tuple[UUID, datetime]], days: int, now: datetime
) -> list[UUID]:
    """The leads whose last activity is older than the period."""
    cutoff = now - timedelta(days=days)
    return [customer_id for customer_id, last_active in leads if last_active < cutoff]


async def _leads(session: AsyncSession, agency_id: UUID) -> list[tuple[UUID, datetime]]:
    def tied(model: Any, *columns: ColumnElement[bool]) -> Exists:
        return exists().where(model.agency_id == agency_id, or_(*columns))

    last_message = (
        select(func.max(Conversation.last_message_at))
        .where(
            Conversation.agency_id == agency_id, Conversation.customer_id == Customer.id
        )
        .scalar_subquery()
    )
    rows = await session.execute(
        select(Customer.id, func.greatest(Customer.updated_at, last_message)).where(
            Customer.agency_id == agency_id,
            Customer.erased_at.is_(None),
            ~tied(Sale, Sale.buyer_id == Customer.id, Sale.seller_id == Customer.id),
            ~tied(Lease, Lease.tenant_id == Customer.id, Lease.owner_id == Customer.id),
            ~tied(Payment, Payment.payer_id == Customer.id),
            ~tied(KycRecord, KycRecord.customer_id == Customer.id),
            ~tied(Suspicion, Suspicion.customer_id == Customer.id),
        )
    )
    return [(customer_id, last) for customer_id, last in rows]


async def run_retention(agency_id: UUID, now: datetime) -> list[UUID]:
    """Erases the agency's leads past its period, in one transaction; returns who was erased."""
    # TODO: the worker's daily retention schedule calls this for each agency.
    async with scoped_session(user_id=RETENTION_USER_ID, agency_id=agency_id) as s:
        days = (await settings_of(s, agency_id)).lead_retention_days
        due = past_retention(await _leads(s, agency_id), days, now)
        for customer_id in due:
            customer = await s.scalar(
                select(Customer).where(
                    Customer.agency_id == agency_id, Customer.id == customer_id
                )
            )
            assert customer is not None  # just listed in this transaction
            await erase_customer(s, agency_id, customer, RETENTION_USER_ID)
    return due
