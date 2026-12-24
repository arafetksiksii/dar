"""The feeds Mubawab and agency websites pull, built from the canonical listings only.

TODO: confirm the Mubawab field mapping with Mubawab when the partner agreement gives its feed
spec; until then the XML follows Dar's own element names below.
"""

import hashlib
import hmac
import secrets
import xml.etree.ElementTree as ET
from typing import Any

from dar_api.modules.listings.destinations import Listing


def new_feed_token() -> tuple[str, str]:
    """A token for the feed URL and the hash kept in its place."""
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, stored_hash: str | None) -> bool:
    return stored_hash is not None and hmac.compare_digest(
        token_hash(token), stored_hash
    )


def listing_dict(listing: Listing) -> dict[str, Any]:
    return {
        "reference": listing.reference,
        "transaction": listing.deal,
        "type": listing.kind,
        "price": f"{listing.price.normalize():f}",
        "currency": "TND",
        "price_period": "month" if listing.deal == "rent" else None,
        "city": listing.city,
        "area": listing.area,
        "rooms": listing.rooms,
        "bathrooms": listing.bathrooms,
        "surface_m2": listing.surface_m2,
        "floor": listing.floor,
        "title": listing.title,
        "description": listing.text,
        "features": listing.features,
        "photos": [p.url for p in listing.photos],
    }


def _add(parent: ET.Element, tag: str, value: object) -> None:
    if value is None:
        return
    ET.SubElement(parent, tag).text = str(value)


def listings_xml(listings: list[Listing]) -> bytes:
    """Pure: one <listing> per published property; empty values are left out, not sent blank."""
    root = ET.Element("listings")
    for listing in listings:
        item = ET.SubElement(root, "listing")
        for key, value in listing_dict(listing).items():
            if key == "features":
                features = ET.SubElement(item, "features")
                for feature in value:
                    _add(features, "feature", feature)
            elif key == "photos":
                photos = ET.SubElement(item, "photos")
                for order, url in enumerate(value, start=1):
                    ET.SubElement(photos, "photo", order=str(order)).text = url
            else:
                _add(item, key, value)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
