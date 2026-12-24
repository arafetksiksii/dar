"""What each destination needs when a property changes, decided in code from its capabilities.

Where a destination cannot update or withdraw, a person gets a task, so nothing stays published
by mistake after a sale or a new lease.
"""

import enum
import hashlib
import json

from dar_api.modules.listings.destinations import RULES, Capability, Listing
from dar_api.modules.listings.models import Destination, PublicationStatus
from dar_api.modules.properties.models import PropertyStatus

# A property in any of these must not be advertised.
OFF_MARKET = {
    PropertyStatus.DRAFT,
    PropertyStatus.RENTED,
    PropertyStatus.SOLD,
    PropertyStatus.WITHDRAWN,
}


class Step(enum.StrEnum):
    NOTHING = "nothing"
    UPDATE = "update"
    WITHDRAW = "withdraw"
    # Never went live (a draft, a failure, an unposted manual task): just closed here.
    CANCEL = "cancel"
    MANUAL_UPDATE = "manual_update"
    MANUAL_WITHDRAW = "manual_withdraw"


def digest(listing: Listing) -> str:
    """Pure: changes whenever anything a destination shows changes (price, status, photos, text)."""
    shown = {
        "price": f"{listing.price.normalize():f}",
        "status": listing.status,
        "photos": [p.url for p in listing.photos],
        "text": listing.text,
        "title": listing.title,
    }
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()


def decide(
    destination: Destination,
    status: PublicationStatus,
    property_status: PropertyStatus,
    changed: bool,
) -> Step:
    """Pure: the one step this publication needs now."""
    can = RULES[destination].can
    if property_status in OFF_MARKET:
        if status is PublicationStatus.PUBLISHED:
            return Step.WITHDRAW if Capability.WITHDRAW in can else Step.MANUAL_WITHDRAW
        if status in (
            PublicationStatus.DRAFT,
            PublicationStatus.FAILED,
            PublicationStatus.MANUAL_REQUIRED,
        ):
            return Step.CANCEL
        # Queued: its outcome is unknown, a person resolves it first.
        return Step.NOTHING
    if status is PublicationStatus.PUBLISHED and changed:
        return Step.UPDATE if Capability.UPDATE in can else Step.MANUAL_UPDATE
    return Step.NOTHING


def _price(listing: Listing) -> str:
    suffix = " per month" if listing.deal == "rent" else ""
    return f"{listing.price.normalize():f} TND{suffix}"


def manual_task(
    destination: Destination, kind: str, listing: Listing, url: str | None
) -> dict[str, object]:
    """Pure: what a person does by hand on a destination with no API for it."""
    rule = RULES[destination]
    where = f"the ad at {url}" if url else f"the ad for {listing.reference}"
    photos = [p.url for p in listing.photos[: rule.max_photos]]
    if kind == "post":
        checklist = [
            f"Open {rule.site or rule.label} and sign in with the agency's account.",
            f"Start a new {listing.deal} ad for a {listing.kind} in {listing.city}.",
            "Paste the text below as the description.",
            f"Set the price to {_price(listing)}.",
            f"Upload the {len(photos)} photos in this order.",
            "Paste the ad's link back into Dar and mark it done.",
        ]
    elif kind == "update":
        checklist = [
            f"Open {where} on {rule.label}.",
            f"Set the price to {_price(listing)} and replace the text with the one below.",
            "Replace the photos if they differ, then mark it done.",
        ]
    else:
        checklist = [
            f"Open {where} on {rule.label}.",
            f"Delete it or mark it {listing.status}: the property is no longer available.",
            "Mark it done in Dar.",
        ]
    return {
        "kind": kind,
        "text": listing.text,
        "checklist": checklist,
        "photos": photos,
    }
