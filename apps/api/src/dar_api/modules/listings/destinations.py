"""Every destination behind one shape: what it can do, its text and photo rules, and its adapter.

Portal and Meta details stay here; nothing else in Dar knows a destination's fields. Only
production calls a real destination; everywhere else the fakes below record what would have gone.
"""

import enum
import re
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from typing import Any, Protocol

import httpx

from dar_api.core.config import get_settings
from dar_api.modules.listings.models import Destination
from dar_api.modules.properties.models import Deal

TIMEOUT_S = 30.0


class Kind(enum.StrEnum):
    API = "api"  # Dar calls the destination
    FEED = "feed"  # the destination pulls Dar's feed URL
    MANUAL = "manual"  # a person posts the text Dar prepared


class Capability(enum.StrEnum):
    CREATE = "create"
    UPDATE = "update"
    WITHDRAW = "withdraw"


ALL = frozenset(Capability)


@dataclass(frozen=True)
class Rule:
    label: str
    kind: Kind
    can: frozenset[Capability]
    max_chars: int
    min_photos: int = 0
    max_photos: int = 20
    max_hashtags: int | None = None
    site: str | None = None


# Limits marked "ours" are conservative guesses until the destination publishes or confirms one.
RULES: dict[Destination, Rule] = {
    # docs.api.tayara.tn: categories, image upload and POST /postad only; no edit, delete or leads.
    Destination.TAYARA: Rule(
        "Tayara",
        Kind.API,
        frozenset({Capability.CREATE}),
        4000,
        max_photos=10,
        site="https://www.tayara.tn",
    ),
    # Mubawab pulls an XML feed from professionals; its spec is negotiated (limits ours).
    Destination.MUBAWAB: Rule("Mubawab", Kind.FEED, ALL, 4000, max_photos=20),
    Destination.WEBSITE: Rule("Agency website", Kind.FEED, ALL, 10_000, max_photos=50),
    # Graph API: a Page post can be edited and deleted; 63,206 characters is Facebook's cap.
    Destination.FACEBOOK: Rule("Facebook Page", Kind.API, ALL, 63_206, max_photos=10),
    # Graph API: 2,200 characters, 30 hashtags, carousels of 2 to 10; no caption edit, but
    # media can be deleted (IG Media Deleting API, December 2025).
    Destination.INSTAGRAM: Rule(
        "Instagram",
        Kind.API,
        frozenset({Capability.CREATE, Capability.WITHDRAW}),
        2200,
        min_photos=1,
        max_photos=10,
        max_hashtags=30,
    ),
    Destination.TUNISIE_ANNONCE: Rule(
        "Tunisie Annonce",
        Kind.MANUAL,
        frozenset(),
        3000,
        max_photos=8,
        site="http://www.tunisie-annonce.com",
    ),
    Destination.MENZILI: Rule(
        "Menzili",
        Kind.MANUAL,
        frozenset(),
        3000,
        max_photos=10,
        site="https://www.menzili.tn",
    ),
    Destination.AFARIAT: Rule(
        "Afariat",
        Kind.MANUAL,
        frozenset(),
        3000,
        max_photos=10,
        site="https://afariat.com",
    ),
    Destination.FACEBOOK_GROUPS: Rule(
        "Facebook Groups",
        Kind.MANUAL,
        frozenset(),
        63_206,
        max_photos=10,
        site="https://www.facebook.com/groups",
    ),
}

_HASHTAG = re.compile(r"(?<!\w)#\w+")


def text_problems(destination: Destination, text: str) -> list[str]:
    """Pure: why this text cannot go to this destination as it is (empty when it can)."""
    rule = RULES[destination]
    problems = []
    if not text.strip():
        problems.append("the text is empty")
    if len(text) > rule.max_chars:
        problems.append(f"{len(text)} characters, {rule.label} takes {rule.max_chars}")
    tags = len(_HASHTAG.findall(text))
    if rule.max_hashtags is not None and tags > rule.max_hashtags:
        problems.append(f"{tags} hashtags, {rule.label} takes {rule.max_hashtags}")
    return problems


@dataclass(frozen=True)
class PhotoRef:
    url: str  # the large size, for portals and Facebook
    social_url: str  # the 4:5 crop Instagram accepts
    caption: str | None = None


@dataclass(frozen=True)
class Listing:
    """The canonical listing as one destination receives it: verified facts plus its copy."""

    reference: str
    title: str
    deal: Deal
    kind: str
    status: str
    price: Decimal
    city: str
    area: str | None
    rooms: int | None
    bathrooms: int | None
    surface_m2: int | None
    floor: int | None
    features: list[str]
    text: str
    photos: list[PhotoRef] = field(default_factory=list)


def listing_problems(destination: Destination, listing: Listing) -> list[str]:
    rule = RULES[destination]
    problems = text_problems(destination, listing.text)
    if len(listing.photos) < rule.min_photos:
        problems.append(f"{rule.label} needs at least {rule.min_photos} photo")
    return problems


@dataclass(frozen=True)
class Account:
    account_id: str | None
    token: str | None
    settings: dict[str, Any]


@dataclass(frozen=True)
class Posted:
    external_id: str
    url: str | None


class PublishRefused(Exception):
    """The destination definitely did not take it: safe to call it failed and retry later."""


class PublishUnknown(Exception):
    """No clear answer (timeout, 5xx): it may be live, so it is never posted again blindly."""


class Adapter(Protocol):
    async def create(self, listing: Listing, account: Account) -> Posted: ...

    async def update(
        self, external_id: str, listing: Listing, account: Account
    ) -> None: ...

    async def withdraw(self, external_id: str, account: Account) -> None: ...


async def _call(
    method: str,
    url: str,
    token: str | None,
    body: Any = None,
    who: str = "the destination",
) -> Any:
    if not token:
        raise PublishRefused(f"{who} is not connected.")
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            response = await client.request(
                method, url, json=body, headers={"Authorization": f"Bearer {token}"}
            )
    except httpx.ConnectError as error:
        raise PublishRefused(f"Could not reach {who}: {error}") from error
    except httpx.HTTPError as error:
        raise PublishUnknown(f"No answer from {who}: {error}") from error
    if response.status_code >= 500:
        raise PublishUnknown(
            f"{who} answered {response.status_code}: {response.text[:300]}"
        )
    if response.status_code >= 400:
        raise PublishRefused(
            f"{who} refused ({response.status_code}): {response.text[:300]}"
        )
    return response.json() if response.content else None


class TayaraAdapter:
    """docs.api.tayara.tn: bearer app token, image import from URLs, then POST /postad."""

    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")

    async def create(self, listing: Listing, account: Account) -> Posted:
        subcategory = account.settings.get("subcategory_ids", {}).get(listing.deal)
        if not subcategory or not account.account_id:
            raise PublishRefused(
                "Tayara needs the agency's user id and a subcategory for this deal type."
            )
        urls = [p.url for p in listing.photos]
        images = (
            await _call(
                "POST", f"{self.base}/upload-from-url", account.token, urls, "Tayara"
            )
            if urls
            else []
        )
        params = account.settings.get("adparams", {})
        values = [
            {"name": name, "value": str(getattr(listing, ours))}
            for ours, name in params.items()
            if getattr(listing, ours, None) is not None
        ]
        body = {
            "userid": account.account_id,
            "title": listing.title,
            "subcategoryid": subcategory,
            "description": listing.text,
            "images": images,
            "price": float(listing.price),
            "adparamvalues": values,
            "userphonenumber": account.settings.get("phone", ""),
            "producttype": 0,
        }
        created = await _call(
            "POST", f"{self.base}/postad", account.token, body, "Tayara"
        )
        ad_id = str(created["id"])
        # The response carries no link; this is the public item path Tayara uses today.
        return Posted(ad_id, f"https://www.tayara.tn/item/{ad_id}")

    async def update(
        self, external_id: str, listing: Listing, account: Account
    ) -> None:
        raise PublishRefused("Tayara has no edit endpoint.")

    async def withdraw(self, external_id: str, account: Account) -> None:
        raise PublishRefused("Tayara has no delete endpoint.")


class FacebookPageAdapter:
    """A Page post: photos uploaded unpublished, then one feed post that attaches them."""

    def __init__(self, graph_version: str) -> None:
        self.base = f"https://graph.facebook.com/{graph_version}"

    async def create(self, listing: Listing, account: Account) -> Posted:
        page = account.account_id
        media = []
        for photo in listing.photos[: RULES[Destination.FACEBOOK].max_photos]:
            uploaded = await _call(
                "POST",
                f"{self.base}/{page}/photos",
                account.token,
                {"url": photo.url, "published": False},
                "Facebook",
            )
            media.append({"media_fbid": uploaded["id"]})
        post = await _call(
            "POST",
            f"{self.base}/{page}/feed",
            account.token,
            {"message": listing.text, "attached_media": media},
            "Facebook",
        )
        return Posted(str(post["id"]), f"https://www.facebook.com/{post['id']}")

    async def update(
        self, external_id: str, listing: Listing, account: Account
    ) -> None:
        await _call(
            "POST",
            f"{self.base}/{external_id}",
            account.token,
            {"message": listing.text},
            "Facebook",
        )

    async def withdraw(self, external_id: str, account: Account) -> None:
        await _call(
            "DELETE", f"{self.base}/{external_id}", account.token, None, "Facebook"
        )


class InstagramAdapter:
    """Content publishing: a container per photo, a carousel container, then media_publish."""

    def __init__(self, graph_version: str) -> None:
        self.base = f"https://graph.facebook.com/{graph_version}"

    async def _container(self, account: Account, body: dict[str, Any]) -> str:
        made = await _call(
            "POST",
            f"{self.base}/{account.account_id}/media",
            account.token,
            body,
            "Instagram",
        )
        return str(made["id"])

    async def create(self, listing: Listing, account: Account) -> Posted:
        photos = listing.photos[: RULES[Destination.INSTAGRAM].max_photos]
        # ponytail: images are ready at once in practice; poll status_code=FINISHED if Meta
        # starts answering "media not ready" on publish.
        if len(photos) == 1:
            creation = await self._container(
                account, {"image_url": photos[0].social_url, "caption": listing.text}
            )
        else:
            children = [
                await self._container(
                    account, {"image_url": p.social_url, "is_carousel_item": True}
                )
                for p in photos
            ]
            creation = await self._container(
                account,
                {
                    "media_type": "CAROUSEL",
                    "children": ",".join(children),
                    "caption": listing.text,
                },
            )
        published = await _call(
            "POST",
            f"{self.base}/{account.account_id}/media_publish",
            account.token,
            {"creation_id": creation},
            "Instagram",
        )
        media_id = str(published["id"])
        found = await _call(
            "GET",
            f"{self.base}/{media_id}?fields=permalink",
            account.token,
            None,
            "Instagram",
        )
        return Posted(media_id, (found or {}).get("permalink"))

    async def update(
        self, external_id: str, listing: Listing, account: Account
    ) -> None:
        raise PublishRefused(
            "Instagram does not allow editing a caption through the API."
        )

    async def withdraw(self, external_id: str, account: Account) -> None:
        await _call(
            "DELETE", f"{self.base}/{external_id}", account.token, None, "Instagram"
        )


@dataclass
class FakeAdapter:
    """Records every call; tests read `calls` and may set `fail_with`."""

    name: str
    calls: list[dict[str, Any]] = field(default_factory=list)
    fail_with: Exception | None = None

    def _record(self, action: str, **details: Any) -> None:
        if self.fail_with:
            raise self.fail_with
        self.calls.append({"action": action, **details})

    async def create(self, listing: Listing, account: Account) -> Posted:
        self._record("create", listing=listing, account_id=account.account_id)
        external_id = f"{self.name}-{uuid.uuid4().hex[:12]}"
        return Posted(external_id, f"https://fake.example/{self.name}/{external_id}")

    async def update(
        self, external_id: str, listing: Listing, account: Account
    ) -> None:
        self._record("update", external_id=external_id, listing=listing)

    async def withdraw(self, external_id: str, account: Account) -> None:
        self._record("withdraw", external_id=external_id)


API_DESTINATIONS = [d for d, rule in RULES.items() if rule.kind is Kind.API]
FAKES: dict[Destination, FakeAdapter] = {
    d: FakeAdapter(d.value) for d in API_DESTINATIONS
}


@lru_cache
def current_adapters() -> dict[Destination, Adapter]:
    settings = get_settings()
    if not settings.publishes_for_real:
        return dict(FAKES)
    # One Meta app serves WhatsApp, Pages and Instagram, so they share its Graph API version.
    return {
        Destination.TAYARA: TayaraAdapter(settings.tayara_api_url),
        Destination.FACEBOOK: FacebookPageAdapter(settings.whatsapp_graph_version),
        Destination.INSTAGRAM: InstagramAdapter(settings.whatsapp_graph_version),
    }
