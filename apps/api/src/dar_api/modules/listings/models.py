"""Listing media, one publication per destination, generated copy, the content calendar and the
agency's publishing connections."""

import enum
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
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
from dar_api.modules.agent.models import Autonomy
from dar_api.modules.customers.models import Language, Script


class Destination(enum.StrEnum):
    TAYARA = "tayara"
    MUBAWAB = "mubawab"
    WEBSITE = "website"
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    TUNISIE_ANNONCE = "tunisie_annonce"
    MENZILI = "menzili"
    AFARIAT = "afariat"
    FACEBOOK_GROUPS = "facebook_groups"


class PublicationStatus(enum.StrEnum):
    DRAFT = "draft"
    # Handed to the destination with no answer yet, or no clear one: never sent again blindly.
    QUEUED = "queued"
    PUBLISHED = "published"
    FAILED = "failed"
    WITHDRAWN = "withdrawn"
    # A person must post, edit or remove it by hand; manual_task says what.
    MANUAL_REQUIRED = "manual_required"


class ContentStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class PostStatus(enum.StrEnum):
    SCHEDULED = "scheduled"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Photo(Base, IdMixin, AgencyOwned, CreatedMixin):
    """One uploaded photo; its sizes live in storage under storage_key/<size>.jpg."""

    __tablename__ = "property_photos"
    __table_args__ = (
        Index(
            "ix_property_photos_agency_property", "agency_id", "property_id", "position"
        ),
    )

    property_id: Mapped[UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE")
    )
    storage_key: Mapped[str] = mapped_column(String(300))
    # The original's file name in storage ("original.png"), kept untouched.
    original_name: Mapped[str] = mapped_column(String(40))
    position: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    caption: Mapped[str | None] = mapped_column(Text)


class Publication(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """Where one property stands on one destination."""

    __tablename__ = "publications"
    __table_args__ = (
        UniqueConstraint("agency_id", "property_id", "destination"),
        Index(
            "ix_publications_agency_destination", "agency_id", "destination", "status"
        ),
    )

    property_id: Mapped[UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE")
    )
    destination: Mapped[Destination] = mapped_column(
        pg_enum(Destination, "publication_destination")
    )
    status: Mapped[PublicationStatus] = mapped_column(
        pg_enum(PublicationStatus, "publication_status"),
        server_default=PublicationStatus.DRAFT,
    )
    external_id: Mapped[str | None] = mapped_column(String(200))
    external_url: Mapped[str | None] = mapped_column(Text)
    # Digest of what was last published (price, status, photos, text): a change means a sync.
    synced_digest: Mapped[str | None] = mapped_column(String(64))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    # {"kind": "post" | "update" | "withdraw", "text": ..., "checklist": [...], "photos": [...]}
    manual_task: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ListingContent(Base, IdMixin, AgencyOwned, CreatedMixin):
    """Copy written for one destination: a draft until approved by a member or by the policy."""

    __tablename__ = "listing_contents"
    __table_args__ = (
        Index(
            "ix_listing_contents_agency_property",
            "agency_id",
            "property_id",
            "destination",
        ),
    )

    property_id: Mapped[UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE")
    )
    destination: Mapped[Destination] = mapped_column(
        pg_enum(Destination, "publication_destination")
    )
    language: Mapped[Language] = mapped_column(pg_enum(Language, "language"))
    script: Mapped[Script | None] = mapped_column(pg_enum(Script, "script"))
    body: Mapped[str] = mapped_column(Text)
    # The cheap model's text before the Derja step, for staff to compare.
    draft: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ContentStatus] = mapped_column(
        pg_enum(ContentStatus, "content_status"), server_default=ContentStatus.PENDING
    )
    level: Mapped[Autonomy] = mapped_column(pg_enum(Autonomy, "autonomy"))
    # Unsourced figures, Derja attempts and length problems that held it for a person.
    checks: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScheduledPost(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """The content calendar: publish this property to this destination at run_at."""

    __tablename__ = "scheduled_posts"
    __table_args__ = (
        Index("ix_scheduled_posts_agency_due", "agency_id", "status", "run_at"),
    )

    property_id: Mapped[UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE")
    )
    destination: Mapped[Destination] = mapped_column(
        pg_enum(Destination, "publication_destination")
    )
    # Runs only once this content is approved; null publishes the latest approved copy.
    content_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("listing_contents.id", ondelete="SET NULL")
    )
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[PostStatus] = mapped_column(
        pg_enum(PostStatus, "scheduled_post_status"),
        server_default=PostStatus.SCHEDULED,
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))


class PublishingConnection(Base, IdMixin, AgencyOwned, CreatedMixin, UpdatedMixin):
    """An agency's account on one destination. Tokens are sealed; feed tokens only hashed."""

    __tablename__ = "publishing_connections"
    __table_args__ = (UniqueConstraint("agency_id", "destination"),)

    destination: Mapped[Destination] = mapped_column(
        pg_enum(Destination, "publication_destination")
    )
    # Tayara user id, Facebook Page id or Instagram professional account id.
    account_id: Mapped[str | None] = mapped_column(String(64))
    secret_sealed: Mapped[str | None] = mapped_column(Text)
    # sha256 of the feed token: the URL is shown once, and a dump never yields it.
    feed_token_hash: Mapped[str | None] = mapped_column(String(64))
    # Per destination: Tayara's subcategory ids and ad parameter names, the agency's phone.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    connected_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
