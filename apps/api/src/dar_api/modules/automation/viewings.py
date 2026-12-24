"""The day before a viewing the customer is reminded (and asked to confirm); staff hear of visits
still unconfirmed close to their start."""

from datetime import datetime, time, timedelta

from sqlalchemy import select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID, ActionType
from dar_api.modules.automation.jobs import JobRun
from dar_api.modules.automation.models import NotificationKind
from dar_api.modules.automation.notifications import notify
from dar_api.modules.automation.outreach import deliver, tell_staff_if_undelivered
from dar_api.modules.automation.texts import viewing_message
from dar_api.modules.properties.models import Property
from dar_api.modules.settings.router import settings_of, zone_of
from dar_api.modules.viewings.models import Viewing, ViewingStatus

BOOKED = (ViewingStatus.SCHEDULED, ViewingStatus.CONFIRMED)


def asks_to_confirm(status: ViewingStatus) -> bool:
    return status is ViewingStatus.SCHEDULED


def unconfirmed(
    status: ViewingStatus, starts_at: datetime, now: datetime, hours: int
) -> bool:
    """Pure: still not confirmed, and starting within the agency's warning time."""
    return status is ViewingStatus.SCHEDULED and now < starts_at <= now + timedelta(
        hours=hours
    )


async def viewing_reminders(run: JobRun) -> None:
    agency = run.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        zone = zone_of(await settings_of(s, agency))
        tomorrow = run.now.astimezone(zone).date() + timedelta(days=1)
        start = datetime.combine(tomorrow, time(), zone)
        rows = (
            await s.execute(
                select(Viewing, Property.reference)
                .join(
                    Property,
                    (Property.id == Viewing.property_id)
                    & (Property.agency_id == agency),
                )
                .where(
                    Viewing.agency_id == agency,
                    Viewing.status.in_(BOOKED),
                    Viewing.starts_at >= start,
                    Viewing.starts_at < start + timedelta(days=1),
                )
            )
        ).all()
    for viewing, ref in rows:
        key = f"viewing:{viewing.id}:reminder"
        confirm = asks_to_confirm(viewing.status)
        delivery = await deliver(
            run,
            customer_id=viewing.customer_id,
            action=ActionType.REMINDER,
            key=key,
            message=viewing_message(
                ref, viewing.starts_at.astimezone(zone), confirm=confirm
            ),
            reason=f"viewing of {ref} tomorrow",
        )
        await tell_staff_if_undelivered(
            run, delivery, key=key, what=f"viewing reminder for {ref}", link=None
        )


async def unconfirmed_viewings(run: JobRun) -> None:
    agency = run.agency_id
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency) as s:
        settings = await settings_of(s, agency)
        hours, zone = settings.viewing_confirm_hours, zone_of(settings)
        rows = (
            await s.execute(
                select(Viewing, Property.reference)
                .join(
                    Property,
                    (Property.id == Viewing.property_id)
                    & (Property.agency_id == agency),
                )
                .where(
                    Viewing.agency_id == agency,
                    Viewing.status == ViewingStatus.SCHEDULED,
                    Viewing.starts_at > run.now,
                    Viewing.starts_at <= run.now + timedelta(hours=hours),
                )
            )
        ).all()
        for viewing, ref in rows:
            if not unconfirmed(viewing.status, viewing.starts_at, run.now, hours):
                continue
            await notify(
                s,
                agency,
                kind=NotificationKind.VIEWING_UNCONFIRMED,
                title=f"Unconfirmed viewing: {ref}",
                body=f"The visit at {viewing.starts_at.astimezone(zone):%d/%m %H:%M} is not "
                "confirmed yet. Call the customer, or confirm or cancel it.",
                key=f"viewing:{viewing.id}:unconfirmed",
                link=f"/viewings/{viewing.id}",
                user_id=viewing.agent_id,
            )
