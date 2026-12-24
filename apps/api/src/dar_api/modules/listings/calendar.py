"""The content calendar: scheduled posts that run once due and once their copy is approved."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.agent.models import AGENT_USER_ID
from dar_api.modules.listings.destinations import Adapter
from dar_api.modules.listings.models import (
    ContentStatus,
    Destination,
    ListingContent,
    PostStatus,
    PublicationStatus,
    ScheduledPost,
)
from dar_api.modules.listings.publishing import PublishBlocked, publish
from dar_api.modules.listings.storage import Storage

DUE_BATCH = 50


@dataclass(frozen=True)
class Ran:
    post_id: UUID
    status: PostStatus
    error: str | None


def waiting_on_approval(
    post: ScheduledPost, content_status: ContentStatus | None
) -> bool:
    """Pure: a post naming its copy waits until that copy is approved; a rejected one fails."""
    return post.content_id is not None and content_status is ContentStatus.PENDING


async def run_due(
    *,
    agency_id: UUID,
    storage: Storage,
    adapters: dict[Destination, Adapter],
    now: datetime | None = None,
) -> list[Ran]:
    """Publishes every due post whose copy is approved; Dar acts here, so the agent is the actor."""
    now = now or datetime.now(UTC)
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as session:
        rows = await session.execute(
            select(ScheduledPost, ListingContent.status)
            .outerjoin(
                ListingContent,
                (ListingContent.id == ScheduledPost.content_id)
                & (ListingContent.agency_id == agency_id),
            )
            .where(
                ScheduledPost.agency_id == agency_id,
                ScheduledPost.status == PostStatus.SCHEDULED,
                ScheduledPost.run_at <= now,
            )
            .order_by(ScheduledPost.run_at)
            .limit(DUE_BATCH)
        )
        due = [
            (post, status)
            for post, status in rows
            if not waiting_on_approval(post, status)
        ]
    return [
        await _run(agency_id, post, status, storage, adapters) for post, status in due
    ]


async def _run(
    agency_id: UUID,
    post: ScheduledPost,
    content_status: ContentStatus | None,
    storage: Storage,
    adapters: dict[Destination, Adapter],
) -> Ran:
    error: str | None = None
    if content_status is ContentStatus.REJECTED:
        error = "Its copy was rejected."
    else:
        try:
            pub = await publish(
                agency_id=agency_id,
                actor=AGENT_USER_ID,
                property_id=post.property_id,
                destination=post.destination,
                storage=storage,
                adapters=adapters,
                content_id=post.content_id,
            )
            if pub.status is PublicationStatus.FAILED:
                error = pub.error
        except PublishBlocked as blocked:
            error = str(blocked)
    status = PostStatus.FAILED if error else PostStatus.DONE
    async with scoped_session(user_id=AGENT_USER_ID, agency_id=agency_id) as session:
        found = await session.scalar(
            select(ScheduledPost).where(
                ScheduledPost.agency_id == agency_id, ScheduledPost.id == post.id
            )
        )
        assert found is not None
        found.status, found.error = status, error
    return Ran(post.id, status, error)
