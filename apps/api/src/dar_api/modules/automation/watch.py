"""Alerts on what is going cold: enquiries nobody answered, listings nobody visits."""

from datetime import datetime, timedelta

from sqlalchemy import exists, or_, select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.automation.texts import tnd
from dar_api.modules.conversations.models import Conversation, ConversationStatus
from dar_api.modules.customers.models import Customer
from dar_api.modules.properties.models import Property, PropertyStatus
from dar_api.modules.settings.router import settings_of
from dar_api.modules.viewings.models import Viewing

# An enquiry older than this is history, not an alert.
LOOK_BACK = timedelta(days=7)


def unanswered(
    last_in: datetime | None, last_out: datetime | None, now: datetime, minutes: int
) -> bool:
    """Pure: the customer wrote last, and has waited at least the agency's threshold."""
    return (
        last_in is not None
        and (last_out is None or last_out < last_in)
        and now - last_in >= timedelta(minutes=minutes)
    )


def stale(since: datetime, now: datetime, days: int, viewed: bool) -> bool:
    """Pure: available for the agency's threshold without a single viewing booked."""
    return not viewed and now - since >= timedelta(days=days)


async def unanswered_enquiries(run: JobRun) -> None:
    agency = run.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        minutes = (await settings_of(s, agency)).unanswered_minutes
        rows = (
            await s.execute(
                select(Conversation, Customer.full_name)
                .join(
                    Customer,
                    (Customer.id == Conversation.customer_id)
                    & (Customer.agency_id == agency),
                )
                .where(
                    Conversation.agency_id == agency,
                    Conversation.status == ConversationStatus.OPEN,
                    Conversation.last_inbound_at
                    <= run.now - timedelta(minutes=minutes),
                    Conversation.last_inbound_at >= run.now - LOOK_BACK,
                    or_(
                        Conversation.last_outbound_at.is_(None),
                        Conversation.last_outbound_at < Conversation.last_inbound_at,
                    ),
                )
            )
        ).all()
        for conversation, name in rows:
            last_in = conversation.last_inbound_at
            if last_in is None or not unanswered(
                last_in, conversation.last_outbound_at, run.now, minutes
            ):
                continue
            waited = int((run.now - last_in).total_seconds() // 60)
            await notify(
                s,
                agency,
                kind=NotificationKind.UNANSWERED,
                title=f"{name} is waiting for an answer",
                body=f"Their last message has had no reply for {waited} minutes.",
                key=f"unanswered:{conversation.id}:{last_in.isoformat()}",
                link=f"/inbox/{conversation.id}",
                user_id=conversation.assigned_to,
            )


async def stale_listings(run: JobRun) -> None:
    agency = run.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        days = (await settings_of(s, agency)).stale_listing_days
        viewed = exists().where(
            Viewing.agency_id == agency,
            Viewing.property_id == Property.id,
            Viewing.created_at >= Property.status_changed_at,
        )
        rows = await s.scalars(
            select(Property).where(
                Property.agency_id == agency,
                Property.status == PropertyStatus.AVAILABLE,
                Property.status_changed_at <= run.now - timedelta(days=days),
                ~viewed,
            )
        )
        for prop in rows:
            if not stale(prop.status_changed_at, run.now, days, viewed=False):
                continue
            listed = (run.now - prop.status_changed_at).days
            await notify(
                s,
                agency,
                kind=NotificationKind.STALE_LISTING,
                title=f"No viewing for {prop.reference} in {listed} days",
                body=f"Listed at {tnd(prop.price)} TND with no viewing booked. A new price, "
                "fresh photos or a rewritten description may help.",
                key=f"stale:{prop.id}:{prop.status_changed_at.isoformat()}",
                link=f"/properties/{prop.id}",
                user_id=prop.agent_id,
            )
