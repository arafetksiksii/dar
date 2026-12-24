"""Listings rules with no database: sync decisions, feeds, text limits, photo sizes, policy level."""

import io
import xml.etree.ElementTree as ET
from decimal import Decimal

import pytest
from PIL import Image

from dar_api.modules.agent.models import ActionType, Autonomy
from dar_api.modules.agent.policy import DEFAULTS
from dar_api.modules.listings.content import level_for
from dar_api.modules.listings.destinations import (
    Listing,
    PhotoRef,
    listing_problems,
    text_problems,
)
from dar_api.modules.listings.feeds import listings_xml, new_feed_token, token_matches
from dar_api.modules.listings.images import NotAnImage, prepare
from dar_api.modules.listings.models import Destination as D
from dar_api.modules.listings.models import PublicationStatus as P
from dar_api.modules.listings.sync import Step, decide, digest, manual_task
from dar_api.modules.properties.models import Deal
from dar_api.modules.properties.models import PropertyStatus as S


def _listing(**changes: object) -> Listing:
    base: dict[str, object] = {
        "reference": "A-102",
        "title": "S+3 La Marsa",
        "deal": Deal.RENT,
        "kind": "apartment",
        "status": "available",
        "price": Decimal("1800.000"),
        "city": "La Marsa",
        "area": None,
        "rooms": 3,
        "bathrooms": 2,
        "surface_m2": 140,
        "floor": None,
        "features": ["lift", "sea view & terrace"],
        "text": "Bel appartement <lumineux>",
        "photos": [
            PhotoRef("https://m.test/1/large.jpg", "https://m.test/1/social.jpg"),
            PhotoRef("https://m.test/2/large.jpg", "https://m.test/2/social.jpg"),
        ],
    }
    return Listing(**(base | changes))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("destination", "expected"),
    [
        (D.FACEBOOK, Step.UPDATE),
        (D.MUBAWAB, Step.UPDATE),
        (D.WEBSITE, Step.UPDATE),
        (D.TAYARA, Step.MANUAL_UPDATE),  # create-only API
        (D.INSTAGRAM, Step.MANUAL_UPDATE),  # no caption edit
        (D.MENZILI, Step.MANUAL_UPDATE),
    ],
)
def test_a_change_updates_where_supported_and_tasks_a_person_elsewhere(
    destination: D, expected: Step
) -> None:
    assert decide(destination, P.PUBLISHED, S.AVAILABLE, changed=True) is expected


@pytest.mark.parametrize(
    ("destination", "expected"),
    [
        (D.FACEBOOK, Step.WITHDRAW),
        (D.INSTAGRAM, Step.WITHDRAW),
        (D.MUBAWAB, Step.WITHDRAW),
        (D.TAYARA, Step.MANUAL_WITHDRAW),
        (D.AFARIAT, Step.MANUAL_WITHDRAW),
    ],
)
def test_a_let_or_sold_property_comes_down_or_becomes_a_task(
    destination: D, expected: Step
) -> None:
    for status in (S.RENTED, S.SOLD):
        assert decide(destination, P.PUBLISHED, status, changed=False) is expected


def test_what_never_went_live_is_cancelled_and_unknown_calls_wait() -> None:
    for status in (P.DRAFT, P.FAILED, P.MANUAL_REQUIRED):
        assert decide(D.TAYARA, status, S.SOLD, changed=True) is Step.CANCEL
    assert decide(D.FACEBOOK, P.QUEUED, S.SOLD, changed=True) is Step.NOTHING


def test_nothing_happens_without_a_change_or_once_withdrawn() -> None:
    assert decide(D.FACEBOOK, P.PUBLISHED, S.AVAILABLE, changed=False) is Step.NOTHING
    assert decide(D.FACEBOOK, P.WITHDRAWN, S.AVAILABLE, changed=True) is Step.NOTHING
    # Reserved is still on the market: a price change still updates.
    assert decide(D.FACEBOOK, P.PUBLISHED, S.RESERVED, changed=True) is Step.UPDATE


def test_the_digest_follows_what_a_destination_shows() -> None:
    first = digest(_listing())
    assert digest(_listing()) == first
    assert digest(_listing(price=Decimal(1800))) == first  # same price, other scale
    assert digest(_listing(price=Decimal(1700))) != first
    assert digest(_listing(photos=[])) != first
    assert digest(_listing(text="Autre texte")) != first


def test_a_manual_task_names_the_ad_and_the_new_price() -> None:
    task = manual_task(D.TAYARA, "update", _listing(), "https://www.tayara.tn/item/abc")
    assert task["kind"] == "update"
    assert any("https://www.tayara.tn/item/abc" in line for line in task["checklist"])  # type: ignore[attr-defined]
    assert any("1800 TND per month" in line for line in task["checklist"])  # type: ignore[attr-defined]
    post = manual_task(D.MENZILI, "post", _listing(), None)
    assert post["photos"] == [
        "https://m.test/1/large.jpg",
        "https://m.test/2/large.jpg",
    ]


def test_the_feed_is_escaped_ordered_and_leaves_out_empty_values() -> None:
    root = ET.fromstring(listings_xml([_listing()]))
    item = root.find("listing")
    assert item is not None
    assert item.findtext("reference") == "A-102"
    assert item.findtext("price") == "1800"
    assert item.findtext("price_period") == "month"
    assert item.findtext("description") == "Bel appartement <lumineux>"
    assert item.find("floor") is None and item.find("area") is None
    assert [f.text for f in item.iter("feature")] == ["lift", "sea view & terrace"]
    photos = item.findall("photos/photo")
    assert [(p.get("order"), p.text) for p in photos] == [
        ("1", "https://m.test/1/large.jpg"),
        ("2", "https://m.test/2/large.jpg"),
    ]
    sale = ET.fromstring(listings_xml([_listing(deal=Deal.SALE)])).find("listing")
    assert sale is not None and sale.find("price_period") is None


def test_caption_limits_per_destination() -> None:
    assert text_problems(D.INSTAGRAM, "x" * 2200) == []
    assert text_problems(D.INSTAGRAM, "x" * 2201)
    assert text_problems(D.FACEBOOK, "x" * 2201) == []
    tags = " ".join(f"#tag{i}" for i in range(31))
    assert any("hashtags" in p for p in text_problems(D.INSTAGRAM, tags))
    assert text_problems(D.FACEBOOK, tags) == []
    assert text_problems(D.MUBAWAB, "   ") == ["the text is empty"]


def test_instagram_needs_a_photo() -> None:
    assert listing_problems(D.INSTAGRAM, _listing(photos=[]))
    assert listing_problems(D.FACEBOOK, _listing(photos=[])) == []


def test_feed_tokens_match_only_their_own_hash() -> None:
    token, stored = new_feed_token()
    other, _ = new_feed_token()
    assert token_matches(token, stored)
    assert not token_matches(other, stored)
    assert not token_matches(token, None)


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


def test_a_photo_gets_its_standard_sizes() -> None:
    prepared = prepare(_png(4000, 3000))
    assert (prepared.width, prepared.height, prepared.original_ext) == (
        4000,
        3000,
        "png",
    )
    sizes = {k: Image.open(io.BytesIO(v)).size for k, v in prepared.sizes.items()}
    assert sizes == {
        "large": (1920, 1440),
        "medium": (1080, 810),
        "thumb": (320, 240),
        "social": (1080, 1350),
    }
    # A small photo is never enlarged.
    assert Image.open(io.BytesIO(prepare(_png(800, 600)).sizes["large"])).size == (
        800,
        600,
    )


def test_a_rotated_phone_photo_is_turned_upright() -> None:
    out = io.BytesIO()
    exif = Image.Exif()
    exif[0x0112] = 6  # orientation: rotate 90 degrees
    Image.new("RGB", (400, 300)).save(out, "JPEG", exif=exif)
    assert (prepare(out.getvalue()).width, prepare(out.getvalue()).height) == (300, 400)


def test_a_file_that_is_not_a_photo_is_refused() -> None:
    with pytest.raises(NotAnImage):
        prepare(b"%PDF-1.7 not a photo")


def test_publishing_asks_by_default_and_invented_figures_hold_it() -> None:
    assert level_for(DEFAULTS, [], held=False) is Autonomy.ASK
    acting = {**DEFAULTS, ActionType.PUBLISH: Autonomy.ACT}
    assert level_for(acting, [], held=False) is Autonomy.ACT
    assert level_for(acting, ["number:1500"], held=False) is Autonomy.ASK
    assert level_for(acting, [], held=True) is Autonomy.HUMAN
