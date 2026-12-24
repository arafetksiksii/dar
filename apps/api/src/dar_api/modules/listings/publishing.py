"""Publishing, withdrawing and syncing one property's publications.

Like the WhatsApp send guard, a call to a destination is preceded by a committed `queued` row and
followed by its own settling transaction, so a crash mid-call leaves a row a person can resolve
instead of a second post.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.core.sealing import unseal
from dar_api.core.tenancy import scoped_session
from dar_api.modules.audit.log import record
from dar_api.modules.listings import sync
from dar_api.modules.listings.destinations import (
    RULES,
    Account,
    Adapter,
    Kind,
    Listing,
    PhotoRef,
    Posted,
    PublishRefused,
    PublishUnknown,
    listing_problems,
)
from dar_api.modules.listings.images import SOCIAL
from dar_api.modules.listings.models import (
    ContentStatus,
    Destination,
    ListingContent,
    Photo,
    Publication,
    PublicationStatus,
    PublishingConnection,
)
from dar_api.modules.listings.storage import Storage
from dar_api.modules.listings.sync import Step
from dar_api.modules.properties.models import Property, PropertyStatus


class PublishBlocked(Exception):
    """Dar will not publish this now; the message says why, for the member to read."""


def default_text(prop: Property) -> str:
    """The staff's own words, used until generated copy is approved for a destination."""
    return f"{prop.title}\n\n{prop.description}" if prop.description else prop.title


def photo_url(storage: Storage, photo: Photo, size: str) -> str:
    return storage.public_url(f"{photo.storage_key}/{size}.jpg")


async def build_listing(
    session: AsyncSession,
    agency_id: UUID,
    prop: Property,
    destination: Destination,
    storage: Storage,
    content_id: UUID | None = None,
) -> Listing:
    photos = await session.scalars(
        select(Photo)
        .where(Photo.agency_id == agency_id, Photo.property_id == prop.id)
        .order_by(Photo.position, Photo.id)
    )
    query = select(ListingContent.body).where(
        ListingContent.agency_id == agency_id,
        ListingContent.property_id == prop.id,
        ListingContent.destination == destination,
        ListingContent.status == ContentStatus.APPROVED,
    )
    if content_id is not None:
        query = query.where(ListingContent.id == content_id)
    text = await session.scalar(
        query.order_by(ListingContent.created_at.desc()).limit(1)
    )
    return Listing(
        reference=prop.reference,
        title=prop.title,
        deal=prop.deal,
        kind=prop.kind,
        status=prop.status,
        price=prop.price,
        city=prop.city,
        area=prop.area,
        rooms=prop.rooms,
        bathrooms=prop.bathrooms,
        surface_m2=prop.surface_m2,
        floor=prop.floor,
        features=list(prop.features),
        text=text or default_text(prop),
        photos=[
            PhotoRef(
                photo_url(storage, p, "large"),
                photo_url(storage, p, SOCIAL[0]),
                p.caption,
            )
            for p in photos
        ],
    )


async def account_of(
    session: AsyncSession, agency_id: UUID, destination: Destination
) -> Account | None:
    found = await session.scalar(
        select(PublishingConnection).where(
            PublishingConnection.agency_id == agency_id,
            PublishingConnection.destination == destination,
        )
    )
    if found is None:
        return None
    token = unseal(found.secret_sealed) if found.secret_sealed else None
    return Account(found.account_id, token, found.settings)


@dataclass(frozen=True)
class Remote:
    """One destination call, prepared inside a transaction and made after it commits."""

    publication_id: UUID
    action: Literal["create", "update", "withdraw"]
    destination: Destination
    listing: Listing
    account: Account
    external_id: str | None
    digest: str


@dataclass(frozen=True)
class Outcome:
    destination: Destination
    step: str
    status: PublicationStatus


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(
    session: AsyncSession, agency_id: UUID, actor: str, pub: Publication, step: str
) -> None:
    record(
        session,
        agency_id=agency_id,
        actor_id=actor,
        action=f"publication.{step}",
        entity_id=pub.id,
        changes={"destination": pub.destination, "status": pub.status},
    )


async def _publication(
    session: AsyncSession, agency_id: UUID, property_id: UUID, destination: Destination
) -> Publication:
    await session.execute(
        insert(Publication)
        .values(agency_id=agency_id, property_id=property_id, destination=destination)
        .on_conflict_do_nothing(
            constraint="uq_publications_agency_id_property_id_destination"
        )
    )
    found = await session.scalar(
        select(Publication)
        .where(
            Publication.agency_id == agency_id,
            Publication.property_id == property_id,
            Publication.destination == destination,
        )
        .with_for_update()  # two members publishing at once take turns
    )
    assert found is not None  # just inserted or already there, in this transaction
    return found


async def _property(
    session: AsyncSession, agency_id: UUID, property_id: UUID
) -> Property:
    found = await session.scalar(
        select(Property).where(
            Property.agency_id == agency_id, Property.id == property_id
        )
    )
    if found is None:
        raise PublishBlocked("No such property.")
    return found


def _mark(
    pub: Publication, status: PublicationStatus, error: str | None = None
) -> None:
    pub.status = status
    pub.error = error
    pub.last_synced_at = _now()


async def _first_post(
    session: AsyncSession,
    agency_id: UUID,
    pub: Publication,
    listing: Listing,
) -> Remote | None:
    """Starts a first publication; returns the call to make when the destination has an API."""
    if problems := listing_problems(pub.destination, listing):
        _mark(pub, PublicationStatus.FAILED, "; ".join(problems))
        return None
    digest = sync.digest(listing)
    match RULES[pub.destination].kind:
        case Kind.FEED:
            # The feed is rebuilt on every pull, so listing it is publishing it.
            _mark(pub, PublicationStatus.PUBLISHED)
            pub.synced_digest = digest
        case Kind.MANUAL:
            _mark(pub, PublicationStatus.MANUAL_REQUIRED)
            pub.manual_task = sync.manual_task(
                pub.destination, "post", listing, None
            ) | {"digest": digest}
        case Kind.API:
            account = await account_of(session, agency_id, pub.destination)
            if account is None:
                _mark(
                    pub,
                    PublicationStatus.FAILED,
                    f"{RULES[pub.destination].label} is not connected.",
                )
                return None
            _mark(pub, PublicationStatus.QUEUED)
            return Remote(
                pub.id, "create", pub.destination, listing, account, None, digest
            )
    return None


async def _apply(
    session: AsyncSession,
    agency_id: UUID,
    pub: Publication,
    step: Step,
    listing: Listing,
) -> Remote | None:
    """Carries out one sync step here; returns the call to make when it needs the destination."""
    digest = sync.digest(listing)
    kind = RULES[pub.destination].kind
    match step:
        case Step.NOTHING:
            return None
        case Step.CANCEL:
            _mark(pub, PublicationStatus.WITHDRAWN)
            pub.manual_task = None
        case Step.MANUAL_UPDATE | Step.MANUAL_WITHDRAW:
            task = "update" if step is Step.MANUAL_UPDATE else "withdraw"
            _mark(pub, PublicationStatus.MANUAL_REQUIRED)
            pub.manual_task = sync.manual_task(
                pub.destination, task, listing, pub.external_url
            ) | {"digest": digest}
        case Step.UPDATE | Step.WITHDRAW if kind is Kind.FEED:
            # The next pull carries the change; there is nobody to call.
            live = step is Step.UPDATE
            _mark(
                pub,
                PublicationStatus.PUBLISHED if live else PublicationStatus.WITHDRAWN,
            )
            pub.synced_digest = digest
        case Step.UPDATE | Step.WITHDRAW:
            account = await account_of(session, agency_id, pub.destination)
            if account is None or pub.external_id is None:
                # Disconnected since it went live: a person takes it from here.
                return await _apply(
                    session,
                    agency_id,
                    pub,
                    Step.MANUAL_UPDATE if step is Step.UPDATE else Step.MANUAL_WITHDRAW,
                    listing,
                )
            _mark(pub, PublicationStatus.QUEUED)
            action: Literal["update", "withdraw"] = (
                "update" if step is Step.UPDATE else "withdraw"
            )
            return Remote(
                pub.id,
                action,
                pub.destination,
                listing,
                account,
                pub.external_id,
                digest,
            )
    return None


async def publish(
    *,
    agency_id: UUID,
    actor: str,
    property_id: UUID,
    destination: Destination,
    storage: Storage,
    adapters: dict[Destination, Adapter],
    content_id: UUID | None = None,
) -> Publication:
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        prop = await _property(session, agency_id, property_id)
        if prop.status in sync.OFF_MARKET:
            raise PublishBlocked(f"A {prop.status} property is not published.")
        pub = await _publication(session, agency_id, property_id, destination)
        listing = await build_listing(
            session, agency_id, prop, destination, storage, content_id
        )
        if pub.status is PublicationStatus.QUEUED:
            raise PublishBlocked(
                "A call to this destination has no answer yet; resolve it first."
            )
        if pub.status is PublicationStatus.PUBLISHED:
            step = sync.decide(
                destination,
                pub.status,
                prop.status,
                sync.digest(listing) != pub.synced_digest,
            )
            remote = await _apply(session, agency_id, pub, step, listing)
        else:
            remote = await _first_post(session, agency_id, pub, listing)
        _audit(session, agency_id, actor, pub, "publish")
        pub_id = pub.id
    if remote:
        await _call(agency_id, actor, remote, adapters)
    return await _reload(agency_id, actor, pub_id)


async def withdraw(
    *,
    agency_id: UUID,
    actor: str,
    property_id: UUID,
    destination: Destination,
    storage: Storage,
    adapters: dict[Destination, Adapter],
) -> Publication:
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        prop = await _property(session, agency_id, property_id)
        pub = await _publication(session, agency_id, property_id, destination)
        listing = await build_listing(session, agency_id, prop, destination, storage)
        # A member's withdrawal is decided as if the property had left the market.
        step = sync.decide(
            destination, pub.status, PropertyStatus.WITHDRAWN, changed=False
        )
        remote = await _apply(session, agency_id, pub, step, listing)
        _audit(session, agency_id, actor, pub, "withdraw")
        pub_id = pub.id
    if remote:
        await _call(agency_id, actor, remote, adapters)
    return await _reload(agency_id, actor, pub_id)


async def sync_property(
    *,
    agency_id: UUID,
    actor: str,
    property_id: UUID,
    storage: Storage,
    adapters: dict[Destination, Adapter],
) -> list[Outcome]:
    """Brings every publication of the property in line with it: update, withdraw or a task."""
    remotes: list[Remote] = []
    steps: dict[UUID, tuple[Destination, Step]] = {}
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        prop = await _property(session, agency_id, property_id)
        pubs = await session.scalars(
            select(Publication)
            .where(
                Publication.agency_id == agency_id,
                Publication.property_id == property_id,
            )
            .with_for_update()
        )
        for pub in pubs.all():
            listing = await build_listing(
                session, agency_id, prop, pub.destination, storage
            )
            changed = sync.digest(listing) != pub.synced_digest
            step = sync.decide(pub.destination, pub.status, prop.status, changed)
            steps[pub.id] = (pub.destination, step)
            if step is Step.NOTHING:
                continue
            if remote := await _apply(session, agency_id, pub, step, listing):
                remotes.append(remote)
            _audit(session, agency_id, actor, pub, f"sync.{step}")
    for remote in remotes:
        await _call(agency_id, actor, remote, adapters)
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        rows = await session.scalars(
            select(Publication).where(
                Publication.agency_id == agency_id, Publication.id.in_(list(steps))
            )
        )
        return [Outcome(p.destination, steps[p.id][1], p.status) for p in rows]


async def sync_agency(
    *,
    agency_id: UUID,
    actor: str,
    storage: Storage,
    adapters: dict[Destination, Adapter],
) -> list[Outcome]:
    """Syncs every property with a publication that is live, queued or waiting on a person."""
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        property_ids = (
            await session.scalars(
                select(Publication.property_id)
                .where(
                    Publication.agency_id == agency_id,
                    Publication.status.in_(
                        [
                            PublicationStatus.PUBLISHED,
                            PublicationStatus.DRAFT,
                            PublicationStatus.FAILED,
                            PublicationStatus.MANUAL_REQUIRED,
                        ]
                    ),
                )
                .distinct()
            )
        ).all()
    outcomes: list[Outcome] = []
    for property_id in property_ids:
        outcomes += await sync_property(
            agency_id=agency_id,
            actor=actor,
            property_id=property_id,
            storage=storage,
            adapters=adapters,
        )
    return outcomes


async def _call(
    agency_id: UUID, actor: str, remote: Remote, adapters: dict[Destination, Adapter]
) -> None:
    adapter = adapters[remote.destination]
    posted: Posted | None = None
    error: Exception | None = None
    try:
        match remote.action:
            case "create":
                posted = await adapter.create(remote.listing, remote.account)
            case "update":
                assert remote.external_id is not None
                await adapter.update(remote.external_id, remote.listing, remote.account)
            case _:
                assert remote.external_id is not None
                await adapter.withdraw(remote.external_id, remote.account)
    except (PublishRefused, PublishUnknown) as failed:
        error = failed
    await _settle(agency_id, actor, remote, posted, error)


async def _settle(
    agency_id: UUID,
    actor: str,
    remote: Remote,
    posted: Posted | None,
    error: Exception | None,
) -> None:
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        pub = await session.scalar(
            select(Publication).where(
                Publication.agency_id == agency_id,
                Publication.id == remote.publication_id,
            )
        )
        assert pub is not None
        if isinstance(error, PublishUnknown):
            # It may be live: stays queued until a person checks the destination.
            _mark(pub, PublicationStatus.QUEUED, str(error))
        elif isinstance(error, PublishRefused):
            _refused(pub, remote, str(error))
        else:
            _succeeded(pub, remote, posted)
        _audit(session, agency_id, actor, pub, "settled")


def _refused(pub: Publication, remote: Remote, error: str) -> None:
    match remote.action:
        case "create":
            _mark(pub, PublicationStatus.FAILED, error)
        case "update":
            # Still live with the old details; the next sync tries again.
            _mark(pub, PublicationStatus.PUBLISHED, error)
        case _:
            # It must not stay up by mistake: a person removes it.
            _mark(pub, PublicationStatus.MANUAL_REQUIRED, error)
            pub.manual_task = sync.manual_task(
                pub.destination, "withdraw", remote.listing, pub.external_url
            ) | {"digest": remote.digest}


def _succeeded(pub: Publication, remote: Remote, posted: Posted | None) -> None:
    if remote.action == "withdraw":
        _mark(pub, PublicationStatus.WITHDRAWN)
        return
    if posted is not None:
        pub.external_id, pub.external_url = posted.external_id, posted.url
    _mark(pub, PublicationStatus.PUBLISHED)
    pub.synced_digest = remote.digest
    pub.manual_task = None


async def _reload(agency_id: UUID, actor: str, pub_id: UUID) -> Publication:
    async with scoped_session(user_id=actor, agency_id=agency_id) as session:
        found = await session.scalar(
            select(Publication).where(
                Publication.agency_id == agency_id, Publication.id == pub_id
            )
        )
        assert found is not None
        return found


async def resolve(
    session: AsyncSession,
    agency_id: UUID,
    pub: Publication,
    status: PublicationStatus,
    external_url: str | None,
    external_id: str | None,
) -> None:
    """A person reports what happened on a manual task or a call with no clear answer."""
    if pub.status not in (PublicationStatus.MANUAL_REQUIRED, PublicationStatus.QUEUED):
        raise PublishBlocked(
            "Only a manual task or a call with no answer is resolved by hand."
        )
    if status is PublicationStatus.PUBLISHED:
        pub.synced_digest = (pub.manual_task or {}).get("digest", pub.synced_digest)
        pub.external_url = external_url or pub.external_url
        pub.external_id = external_id or pub.external_id
    _mark(pub, status)
    pub.manual_task = None
