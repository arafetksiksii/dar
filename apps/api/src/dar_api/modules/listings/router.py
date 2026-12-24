"""The dashboard's listings API: photos, publications, generated copy, the calendar, connections."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, func, select

from dar_api.core.config import get_settings
from dar_api.core.lookup import owned
from dar_api.core.sealing import seal
from dar_api.modules.agencies.acting import Acting, ActingFor
from dar_api.modules.agencies.models import MemberRole
from dar_api.modules.agent.models import Autonomy
from dar_api.modules.agent.providers import NotConfigured
from dar_api.modules.listings import calendar, content, publishing
from dar_api.modules.listings.destinations import (
    RULES,
    Adapter,
    Kind,
    current_adapters,
    text_problems,
)
from dar_api.modules.listings.feeds import new_feed_token
from dar_api.modules.listings.images import MAX_UPLOAD_BYTES, SIZES, NotAnImage, prepare
from dar_api.modules.listings.models import (
    ContentStatus,
    Destination,
    ListingContent,
    Photo,
    PostStatus,
    Publication,
    PublicationStatus,
    PublishingConnection,
    ScheduledPost,
)
from dar_api.modules.listings.publishing import PublishBlocked, photo_url
from dar_api.modules.listings.storage import Storage, current_storage
from dar_api.modules.properties.models import Property

router = APIRouter(tags=["listings"])

ADMINS = {MemberRole.OWNER, MemberRole.MANAGER}
StorageDep = Annotated[Storage, Depends(current_storage)]
AdaptersDep = Annotated[dict[Destination, Adapter], Depends(current_adapters)]


async def _property(acting: Acting, property_id: UUID) -> Property:
    return await owned(
        acting.session, Property, property_id, acting.agency_id, "property"
    )


def _admin(acting: Acting) -> None:
    if acting.role not in ADMINS:
        raise HTTPException(
            403, "Only an owner or a manager manages publishing connections."
        )


# Photos


class PhotoOut(BaseModel):
    id: UUID
    property_id: UUID
    position: int
    width: int
    height: int
    caption: str | None
    urls: dict[str, str]
    created_at: datetime


def _photo_out(photo: Photo, storage: Storage) -> PhotoOut:
    urls = {size: photo_url(storage, photo, size) for size in SIZES}
    urls["original"] = storage.public_url(f"{photo.storage_key}/{photo.original_name}")
    return PhotoOut(
        id=photo.id,
        property_id=photo.property_id,
        position=photo.position,
        width=photo.width,
        height=photo.height,
        caption=photo.caption,
        urls=urls,
        created_at=photo.created_at,
    )


async def _photos(acting: Acting, property_id: UUID) -> list[Photo]:
    rows = await acting.session.scalars(
        select(Photo)
        .where(Photo.agency_id == acting.agency_id, Photo.property_id == property_id)
        .order_by(Photo.position, Photo.id)
    )
    return list(rows)


@router.post("/properties/{property_id}/photos", status_code=201)
async def upload_photo(
    property_id: UUID,
    acting: ActingFor,
    storage: StorageDep,
    file: Annotated[UploadFile, File()],
    caption: Annotated[str | None, Form(max_length=300)] = None,
) -> PhotoOut:
    await _property(acting, property_id)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "A photo may be 20 MB at most.")
    try:
        prepared = prepare(data)
    except NotAnImage as error:
        raise HTTPException(422, str(error)) from error
    key = f"agencies/{acting.agency_id}/properties/{property_id}/{uuid.uuid4().hex}"
    original = f"original.{prepared.original_ext}"
    await storage.put(f"{key}/{original}", data, prepared.original_type)
    for size, jpeg in prepared.sizes.items():
        await storage.put(f"{key}/{size}.jpg", jpeg, "image/jpeg")
    last = await acting.session.scalar(
        select(func.max(Photo.position)).where(
            Photo.agency_id == acting.agency_id, Photo.property_id == property_id
        )
    )
    photo = Photo(
        agency_id=acting.agency_id,
        property_id=property_id,
        storage_key=key,
        original_name=original,
        position=(last or 0) + 1,
        width=prepared.width,
        height=prepared.height,
        caption=caption,
    )
    acting.session.add(photo)
    await acting.session.flush()
    await acting.session.refresh(photo)
    acting.audit("photo.added", photo.id, {"property_id": str(property_id)})
    return _photo_out(photo, storage)


@router.get("/properties/{property_id}/photos")
async def list_photos(
    property_id: UUID, acting: ActingFor, storage: StorageDep
) -> list[PhotoOut]:
    await _property(acting, property_id)
    return [_photo_out(p, storage) for p in await _photos(acting, property_id)]


class PhotoChanges(BaseModel):
    caption: str | None = Field(default=None, max_length=300)


@router.patch("/properties/{property_id}/photos/{photo_id}")
async def change_photo(
    property_id: UUID,
    photo_id: UUID,
    body: PhotoChanges,
    acting: ActingFor,
    storage: StorageDep,
) -> PhotoOut:
    photo = await owned(acting.session, Photo, photo_id, acting.agency_id, "photo")
    if photo.property_id != property_id:
        raise HTTPException(404, "No such photo.")
    photo.caption = body.caption
    await acting.session.flush()
    acting.audit("photo.changed", photo.id, body.model_dump())
    return _photo_out(photo, storage)


class PhotoOrder(BaseModel):
    photo_ids: list[UUID] = Field(min_length=1, max_length=200)


@router.put("/properties/{property_id}/photos/order")
async def order_photos(
    property_id: UUID, body: PhotoOrder, acting: ActingFor, storage: StorageDep
) -> list[PhotoOut]:
    await _property(acting, property_id)
    photos = {p.id: p for p in await _photos(acting, property_id)}
    if len(body.photo_ids) != len(photos) or set(body.photo_ids) != set(photos):
        raise HTTPException(422, "Send every photo of the property exactly once.")
    for position, photo_id in enumerate(body.photo_ids, start=1):
        photos[photo_id].position = position
    await acting.session.flush()
    acting.audit(
        "photo.ordered", property_id, {"photo_ids": [str(i) for i in body.photo_ids]}
    )
    return [_photo_out(photos[i], storage) for i in body.photo_ids]


@router.delete("/properties/{property_id}/photos/{photo_id}", status_code=204)
async def delete_photo(
    property_id: UUID, photo_id: UUID, acting: ActingFor, storage: StorageDep
) -> None:
    photo = await owned(acting.session, Photo, photo_id, acting.agency_id, "photo")
    if photo.property_id != property_id:
        raise HTTPException(404, "No such photo.")
    keys = [f"{photo.storage_key}/{s}.jpg" for s in SIZES]
    keys.append(f"{photo.storage_key}/{photo.original_name}")
    await acting.session.execute(
        delete(Photo).where(Photo.agency_id == acting.agency_id, Photo.id == photo_id)
    )
    acting.audit("photo.deleted", photo_id, {"property_id": str(property_id)})
    await acting.session.flush()
    # ponytail: files go before the commit; a failed commit leaves a row with no files.
    await storage.delete(keys)


# Publications


class PublicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    destination: Destination
    status: PublicationStatus
    external_id: str | None
    external_url: str | None
    last_synced_at: datetime | None
    error: str | None
    manual_task: dict[str, Any] | None
    updated_at: datetime


class OutcomeOut(BaseModel):
    destination: Destination
    step: str
    status: PublicationStatus


@router.get("/properties/{property_id}/publications")
async def property_publications(
    property_id: UUID, acting: ActingFor
) -> list[PublicationOut]:
    await _property(acting, property_id)
    rows = await acting.session.scalars(
        select(Publication)
        .where(
            Publication.agency_id == acting.agency_id,
            Publication.property_id == property_id,
        )
        .order_by(Publication.destination)
    )
    return [PublicationOut.model_validate(p) for p in rows]


@router.get("/publications")
async def list_publications(
    acting: ActingFor,
    destination: Destination | None = None,
    status: PublicationStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[PublicationOut]:
    query = select(Publication).where(Publication.agency_id == acting.agency_id)
    if destination:
        query = query.where(Publication.destination == destination)
    if status:
        query = query.where(Publication.status == status)
    rows = await acting.session.scalars(
        query.order_by(Publication.updated_at.desc()).limit(limit)
    )
    return [PublicationOut.model_validate(p) for p in rows]


# Declared before the {destination} routes, which would otherwise claim "sync".
@router.post("/properties/{property_id}/publications/sync")
async def sync_property(
    property_id: UUID, acting: ActingFor, storage: StorageDep, adapters: AdaptersDep
) -> list[OutcomeOut]:
    await _property(acting, property_id)
    outcomes = await publishing.sync_property(
        agency_id=acting.agency_id,
        actor=acting.user_id,
        property_id=property_id,
        storage=storage,
        adapters=adapters,
    )
    return [
        OutcomeOut(destination=o.destination, step=o.step, status=o.status)
        for o in outcomes
    ]


@router.post("/properties/{property_id}/publications/{destination}")
async def publish(
    property_id: UUID,
    destination: Destination,
    acting: ActingFor,
    storage: StorageDep,
    adapters: AdaptersDep,
) -> PublicationOut:
    await _property(acting, property_id)
    try:
        pub = await publishing.publish(
            agency_id=acting.agency_id,
            actor=acting.user_id,
            property_id=property_id,
            destination=destination,
            storage=storage,
            adapters=adapters,
        )
    except PublishBlocked as blocked:
        raise HTTPException(409, str(blocked)) from blocked
    return PublicationOut.model_validate(pub)


@router.post("/properties/{property_id}/publications/{destination}/withdraw")
async def withdraw(
    property_id: UUID,
    destination: Destination,
    acting: ActingFor,
    storage: StorageDep,
    adapters: AdaptersDep,
) -> PublicationOut:
    await _property(acting, property_id)
    try:
        pub = await publishing.withdraw(
            agency_id=acting.agency_id,
            actor=acting.user_id,
            property_id=property_id,
            destination=destination,
            storage=storage,
            adapters=adapters,
        )
    except PublishBlocked as blocked:
        raise HTTPException(409, str(blocked)) from blocked
    return PublicationOut.model_validate(pub)


# TODO: the worker branch calls this on a schedule for each agency; until then the dashboard does.
@router.post("/publications/sync")
async def sync_all(
    acting: ActingFor, storage: StorageDep, adapters: AdaptersDep
) -> list[OutcomeOut]:
    """Syncs every property with a publication that is live, queued or waiting on a person."""
    property_ids = await acting.session.scalars(
        select(Publication.property_id)
        .where(
            Publication.agency_id == acting.agency_id,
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
    outcomes = []
    for property_id in property_ids.all():
        outcomes += await publishing.sync_property(
            agency_id=acting.agency_id,
            actor=acting.user_id,
            property_id=property_id,
            storage=storage,
            adapters=adapters,
        )
    return [
        OutcomeOut(destination=o.destination, step=o.step, status=o.status)
        for o in outcomes
    ]


class Resolution(BaseModel):
    status: Literal[
        PublicationStatus.PUBLISHED,
        PublicationStatus.WITHDRAWN,
        PublicationStatus.FAILED,
    ]
    external_url: AnyHttpUrl | None = None
    external_id: str | None = Field(default=None, max_length=200)


@router.post("/publications/{publication_id}/resolve")
async def resolve(
    publication_id: UUID, body: Resolution, acting: ActingFor
) -> PublicationOut:
    pub = await owned(
        acting.session, Publication, publication_id, acting.agency_id, "publication"
    )
    try:
        await publishing.resolve(
            acting.session,
            acting.agency_id,
            pub,
            body.status,
            str(body.external_url) if body.external_url else None,
            body.external_id,
        )
    except PublishBlocked as blocked:
        raise HTTPException(409, str(blocked)) from blocked
    await acting.session.flush()
    await acting.session.refresh(pub)
    acting.audit("publication.resolved", pub.id, body.model_dump(mode="json"))
    return PublicationOut.model_validate(pub)


# Generated copy


class ContentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    destination: Destination
    language: str
    script: str | None
    body: str
    draft: str | None
    status: ContentStatus
    level: Autonomy
    checks: dict[str, Any]
    decided_by: str | None
    decided_at: datetime | None
    created_at: datetime


class ContentRequest(BaseModel):
    destinations: list[Destination] = Field(min_length=1, max_length=len(Destination))


@router.post("/properties/{property_id}/content", status_code=201)
async def generate_content(
    property_id: UUID, body: ContentRequest, acting: ActingFor, storage: StorageDep
) -> list[ContentOut]:
    await _property(acting, property_id)
    try:
        rows = await content.generate(
            agency_id=acting.agency_id,
            actor=acting.user_id,
            property_id=property_id,
            destinations=list(dict.fromkeys(body.destinations)),
            storage=storage,
        )
    except NotConfigured as error:
        raise HTTPException(503, str(error)) from error
    return [ContentOut.model_validate(r) for r in rows]


@router.get("/properties/{property_id}/content")
async def list_content(
    property_id: UUID,
    acting: ActingFor,
    destination: Destination | None = None,
    status: ContentStatus | None = None,
) -> list[ContentOut]:
    await _property(acting, property_id)
    query = select(ListingContent).where(
        ListingContent.agency_id == acting.agency_id,
        ListingContent.property_id == property_id,
    )
    if destination:
        query = query.where(ListingContent.destination == destination)
    if status:
        query = query.where(ListingContent.status == status)
    rows = await acting.session.scalars(
        query.order_by(ListingContent.created_at.desc())
    )
    return [ContentOut.model_validate(r) for r in rows]


class ContentDecision(BaseModel):
    """Approve as written, approve with the member's own text, or reject."""

    decision: Literal["approve", "reject"]
    text: str | None = Field(default=None, min_length=1, max_length=63_206)

    @model_validator(mode="after")
    def text_only_on_approve(self) -> "ContentDecision":
        if self.text is not None and self.decision == "reject":
            raise ValueError("A rejection carries no text.")
        return self


@router.post("/listing-content/{content_id}/decision")
async def decide_content(
    content_id: UUID, body: ContentDecision, acting: ActingFor
) -> ContentOut:
    row = await acting.session.scalar(
        select(ListingContent)
        .where(
            ListingContent.agency_id == acting.agency_id,
            ListingContent.id == content_id,
        )
        .with_for_update()
    )
    if row is None:
        raise HTTPException(404, "No such content.")
    if row.status is not ContentStatus.PENDING:
        raise HTTPException(409, "This content is already decided.")
    if body.decision == "approve":
        text = body.text or row.body
        if problems := text_problems(row.destination, text):
            raise HTTPException(422, f"Fix the text first: {'; '.join(problems)}.")
        if text != row.body:
            row.checks = {**row.checks, "edited_from": row.body}
            row.body = text
        row.status = ContentStatus.APPROVED
    else:
        row.status = ContentStatus.REJECTED
    row.decided_by, row.decided_at = acting.user_id, datetime.now(UTC)
    await acting.session.flush()
    acting.audit(f"content.{row.status}", row.id, {"text": body.text})
    return ContentOut.model_validate(row)


# Calendar


class PostIn(BaseModel):
    property_id: UUID
    destination: Destination
    content_id: UUID | None = None
    run_at: datetime

    @model_validator(mode="after")
    def aware(self) -> "PostIn":
        if self.run_at.tzinfo is None:
            raise ValueError("run_at needs a time zone offset.")
        return self


class PostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    property_id: UUID
    destination: Destination
    content_id: UUID | None
    run_at: datetime
    status: PostStatus
    error: str | None
    created_by: str


@router.post("/calendar", status_code=201)
async def schedule_post(body: PostIn, acting: ActingFor) -> PostOut:
    await _property(acting, body.property_id)
    if body.content_id:
        found = await owned(
            acting.session, ListingContent, body.content_id, acting.agency_id, "content"
        )
        if (found.property_id, found.destination) != (
            body.property_id,
            body.destination,
        ):
            raise HTTPException(
                422, "This content was written for another listing or destination."
            )
    post = ScheduledPost(
        agency_id=acting.agency_id, created_by=acting.user_id, **body.model_dump()
    )
    acting.session.add(post)
    await acting.session.flush()
    await acting.session.refresh(post)
    acting.audit("post.scheduled", post.id, body.model_dump(mode="json"))
    return PostOut.model_validate(post)


@router.get("/calendar")
async def list_calendar(
    acting: ActingFor,
    start: datetime | None = None,
    end: datetime | None = None,
    status: PostStatus | None = None,
) -> list[PostOut]:
    query = select(ScheduledPost).where(ScheduledPost.agency_id == acting.agency_id)
    if start:
        query = query.where(ScheduledPost.run_at >= start)
    if end:
        query = query.where(ScheduledPost.run_at < end)
    if status:
        query = query.where(ScheduledPost.status == status)
    rows = await acting.session.scalars(query.order_by(ScheduledPost.run_at).limit(500))
    return [PostOut.model_validate(p) for p in rows]


@router.post("/calendar/{post_id}/cancel")
async def cancel_post(post_id: UUID, acting: ActingFor) -> PostOut:
    post = await owned(acting.session, ScheduledPost, post_id, acting.agency_id, "post")
    if post.status is not PostStatus.SCHEDULED:
        raise HTTPException(409, "Only a scheduled post can be cancelled.")
    post.status = PostStatus.CANCELLED
    await acting.session.flush()
    acting.audit("post.cancelled", post.id, {})
    return PostOut.model_validate(post)


class RanOut(BaseModel):
    post_id: UUID
    status: PostStatus
    error: str | None


# TODO: the worker branch calls this every few minutes for each agency.
@router.post("/calendar/run-due")
async def run_due(
    acting: ActingFor, storage: StorageDep, adapters: AdaptersDep
) -> list[RanOut]:
    ran = await calendar.run_due(
        agency_id=acting.agency_id, storage=storage, adapters=adapters
    )
    return [RanOut(post_id=r.post_id, status=r.status, error=r.error) for r in ran]


# Connections


class ConnectionIn(BaseModel):
    """Tayara: user id and app token. Facebook: Page id and Page token. Instagram: the
    professional account id and its Page token. Mubawab and website: nothing (a feed token)."""

    account_id: str | None = Field(default=None, min_length=1, max_length=64)
    token: str | None = Field(default=None, min_length=8, max_length=2000)
    # Tayara: {"subcategory_ids": {"rent": ..., "sale": ...}, "phone": ..., "adparams": {...}}
    settings: dict[str, Any] = Field(default_factory=dict)


class ConnectionOut(BaseModel):
    destination: Destination
    account_id: str | None
    connected: bool
    settings: dict[str, Any]
    # Only in the answer that made the token: it is never shown again.
    feed_url: str | None = None


def _connection_out(
    row: PublishingConnection, feed_url: str | None = None
) -> ConnectionOut:
    return ConnectionOut(
        destination=row.destination,
        account_id=row.account_id,
        connected=bool(row.secret_sealed or row.feed_token_hash),
        settings=row.settings,
        feed_url=feed_url,
    )


FEED_PATHS = {Destination.MUBAWAB: "mubawab.xml", Destination.WEBSITE: "website.json"}


@router.get("/publishing/connections")
async def list_connections(acting: ActingFor) -> list[ConnectionOut]:
    rows = await acting.session.scalars(
        select(PublishingConnection)
        .where(PublishingConnection.agency_id == acting.agency_id)
        .order_by(PublishingConnection.destination)
    )
    return [_connection_out(r) for r in rows]


@router.put("/publishing/connections/{destination}")
async def connect(
    destination: Destination, body: ConnectionIn, acting: ActingFor
) -> ConnectionOut:
    _admin(acting)
    kind = RULES[destination].kind
    if kind is Kind.MANUAL:
        raise HTTPException(
            422, f"{RULES[destination].label} is posted by hand; nothing to connect."
        )
    if kind is Kind.API and not (body.account_id and body.token):
        raise HTTPException(422, "Send the account id and its token.")
    row = await acting.session.scalar(
        select(PublishingConnection).where(
            PublishingConnection.agency_id == acting.agency_id,
            PublishingConnection.destination == destination,
        )
    )
    if row is None:
        row = PublishingConnection(
            agency_id=acting.agency_id,
            destination=destination,
            connected_by=acting.user_id,
        )
        acting.session.add(row)
    row.connected_by, row.settings = acting.user_id, body.settings
    feed_url = None
    if kind is Kind.FEED:
        # Every call makes a new token, so a leaked feed URL is cut off by connecting again.
        token, row.feed_token_hash = new_feed_token()
        base = get_settings().public_api_url.rstrip("/")
        feed_url = (
            f"{base}/feeds/{acting.agency_id}/{FEED_PATHS[destination]}?token={token}"
        )
    else:
        assert body.token is not None
        row.account_id, row.secret_sealed = body.account_id, seal(body.token)
    await acting.session.flush()
    acting.audit(
        "connection.saved",
        row.id,
        {"destination": destination, "account_id": row.account_id},
    )
    return _connection_out(row, feed_url)


@router.delete("/publishing/connections/{destination}", status_code=204)
async def disconnect(destination: Destination, acting: ActingFor) -> None:
    _admin(acting)
    row_id = await acting.session.scalar(
        delete(PublishingConnection)
        .where(
            PublishingConnection.agency_id == acting.agency_id,
            PublishingConnection.destination == destination,
        )
        .returning(PublishingConnection.id)
    )
    if row_id is None:
        raise HTTPException(404, "No such connection.")
    acting.audit("connection.removed", row_id, {"destination": destination})
