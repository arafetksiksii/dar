"""The feeds Mubawab and agency websites pull: public URLs, opened only by the agency's token."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import select

from dar_api.core.tenancy import scoped_session
from dar_api.modules.listings.destinations import Listing
from dar_api.modules.listings.feeds import listing_dict, listings_xml, token_matches
from dar_api.modules.listings.models import (
    Destination,
    Publication,
    PublicationStatus,
    PublishingConnection,
)
from dar_api.modules.listings.publishing import build_listing
from dar_api.modules.listings.storage import Storage, current_storage
from dar_api.modules.properties.models import Property, PropertyStatus

router = APIRouter(prefix="/feeds", tags=["feeds"])

FEED_READER = "feed-reader"
ON_MARKET = [PropertyStatus.AVAILABLE, PropertyStatus.RESERVED]
Token = Annotated[str, Query(min_length=20, max_length=100)]


async def _feed(
    agency_id: UUID, destination: Destination, token: str, storage: Storage
) -> list[Listing]:
    async with scoped_session(user_id=FEED_READER, agency_id=agency_id) as session:
        stored = await session.scalar(
            select(PublishingConnection.feed_token_hash).where(
                PublishingConnection.agency_id == agency_id,
                PublishingConnection.destination == destination,
            )
        )
        # One answer for a wrong token and an unknown agency, so neither can be probed.
        if not token_matches(token, stored):
            raise HTTPException(404, "No such feed.")
        props = await session.scalars(
            select(Property)
            .join(Publication, Publication.property_id == Property.id)
            .where(
                Property.agency_id == agency_id,
                Publication.agency_id == agency_id,
                Publication.destination == destination,
                Publication.status == PublicationStatus.PUBLISHED,
                # A sale not yet synced still drops out of the feed at once.
                Property.status.in_(ON_MARKET),
            )
            .order_by(Property.updated_at.desc())
        )
        return [
            await build_listing(session, agency_id, p, destination, storage)
            for p in props.all()
        ]


def _xml(body: bytes) -> Response:
    return Response(body, media_type="application/xml")


@router.get("/{agency_id}/mubawab.xml")
async def mubawab_feed(
    agency_id: UUID, token: Token, storage: Annotated[Storage, Depends(current_storage)]
) -> Response:
    return _xml(
        listings_xml(await _feed(agency_id, Destination.MUBAWAB, token, storage))
    )


@router.get("/{agency_id}/website.xml")
async def website_xml(
    agency_id: UUID, token: Token, storage: Annotated[Storage, Depends(current_storage)]
) -> Response:
    return _xml(
        listings_xml(await _feed(agency_id, Destination.WEBSITE, token, storage))
    )


@router.get("/{agency_id}/website.json")
async def website_json(
    agency_id: UUID, token: Token, storage: Annotated[Storage, Depends(current_storage)]
) -> list[dict[str, Any]]:
    return [
        listing_dict(x)
        for x in await _feed(agency_id, Destination.WEBSITE, token, storage)
    ]
