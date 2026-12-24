"""Photos, publications, feeds, generated copy and the calendar against Postgres: RUN_DB_TESTS=1.

Destinations and models are faked, so these prove the plumbing, the sync rules, the gateway and
agency isolation, never a portal's or a model's behaviour.
"""

import io
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from PIL import Image
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from dar_api.core.config import get_settings
from dar_api.modules.listings.destinations import FAKES
from dar_api.modules.listings.models import Destination

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

MEDIA = "https://media.test"


@pytest.fixture(autouse=True)
def listings_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from dar_api.main import app
    from dar_api.modules.listings.storage import LocalStorage, current_storage

    settings = get_settings()
    if not settings.sealing_key:
        monkeypatch.setattr(settings, "sealing_key", Fernet.generate_key().decode())
    app.dependency_overrides[current_storage] = lambda: LocalStorage(
        str(tmp_path), MEDIA
    )
    for fake in FAKES.values():
        fake.calls.clear()
        fake.fail_with = None
    yield
    app.dependency_overrides.pop(current_storage, None)


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


async def _ok(response: Any) -> Any:
    assert response.status_code in (200, 201, 204), response.text
    return response.json() if response.content else None


async def _setup(c: AsyncClient) -> tuple[dict[str, str], str]:
    agency = await _ok(await c.post("/agencies", json={"name": "Agence Test"}))
    h = {"X-Agency-Id": agency["id"]}
    prop = await _ok(
        await c.post(
            "/properties",
            json={
                "reference": "A-102",
                "title": "S+3 La Marsa",
                "deal": "rent",
                "kind": "apartment",
                "status": "available",
                "price": "1800.000",
                "city": "La Marsa",
                "rooms": 3,
                "description": "Lumineux, vue mer.",
            },
            headers=h,
        )
    )
    return h, prop["id"]


def _jpeg() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1600, 1200), "blue").save(out, "JPEG")
    return out.getvalue()


async def _photo(c: AsyncClient, h: dict[str, str], prop: str) -> Any:
    return await _ok(
        await c.post(
            f"/properties/{prop}/photos",
            files={"file": ("p.jpg", _jpeg(), "image/jpeg")},
            data={"caption": "Salon"},
            headers=h,
        )
    )


async def test_photos_are_sized_stored_ordered_and_deleted(tmp_path: Path) -> None:
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        first, second = await _photo(c, h, prop), await _photo(c, h, prop)
        assert (first["position"], second["position"]) == (1, 2)
        assert first["urls"]["social"].startswith(MEDIA)
        key = first["urls"]["large"].removeprefix(f"{MEDIA}/")
        assert Image.open(tmp_path / key).size == (1600, 1200)
        assert (tmp_path / first["urls"]["original"].removeprefix(f"{MEDIA}/")).exists()

        ordered = await _ok(
            await c.put(
                f"/properties/{prop}/photos/order",
                json={"photo_ids": [second["id"], first["id"]]},
                headers=h,
            )
        )
        assert [p["id"] for p in ordered] == [second["id"], first["id"]]
        missing = await c.put(
            f"/properties/{prop}/photos/order",
            json={"photo_ids": [first["id"]]},
            headers=h,
        )
        assert missing.status_code == 422

        bad = await c.post(
            f"/properties/{prop}/photos",
            files={"file": ("x.txt", b"not a photo", "text/plain")},
            headers=h,
        )
        assert bad.status_code == 422

        await _ok(await c.delete(f"/properties/{prop}/photos/{first['id']}", headers=h))
        assert not (tmp_path / key).exists()
        left = await _ok(await c.get(f"/properties/{prop}/photos", headers=h))
        assert [p["id"] for p in left] == [second["id"]]


async def _feed_url(c: AsyncClient, h: dict[str, str], destination: str) -> str:
    connected = await _ok(
        await c.put(f"/publishing/connections/{destination}", json={}, headers=h)
    )
    return connected["feed_url"].removeprefix(get_settings().public_api_url.rstrip("/"))


async def test_feeds_list_published_properties_behind_their_token() -> None:
    async with _client(_user()) as c, _client(_user()) as other:
        h, prop = await _setup(c)
        await _photo(c, h, prop)
        mubawab = await _feed_url(c, h, "mubawab")
        website = await _feed_url(c, h, "website")
        assert (await c.get(mubawab)).text.count("<listing>") == 0

        pub = await _ok(
            await c.post(f"/properties/{prop}/publications/mubawab", headers=h)
        )
        assert pub["status"] == "published"
        await _ok(await c.post(f"/properties/{prop}/publications/website", headers=h))

        xml = await c.get(mubawab)
        assert xml.status_code == 200 and "<reference>A-102</reference>" in xml.text
        assert f"{MEDIA}/agencies/" in xml.text
        items = await _ok(await c.get(website))
        assert [i["reference"] for i in items] == ["A-102"]

        # A wrong token, another agency's token and an unknown agency look the same.
        base, _ = mubawab.split("?")
        assert (await c.get(f"{base}?token={'x' * 40}")).status_code == 404
        h2, _ = await _setup(other)
        theirs = await _feed_url(other, h2, "mubawab")
        token = theirs.split("token=")[1]
        assert (await c.get(f"{base}?token={token}")).status_code == 404
        assert (
            await c.get(f"/feeds/{uuid.uuid4()}/mubawab.xml?token={token}")
        ).status_code == 404

        # A let property leaves the feed at once, and sync withdraws it.
        await _ok(
            await c.patch(f"/properties/{prop}", json={"status": "rented"}, headers=h)
        )
        assert "<listing>" not in (await c.get(mubawab)).text
        outcomes = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert {o["destination"]: o["status"] for o in outcomes} == {
            "mubawab": "withdrawn",
            "website": "withdrawn",
        }


async def test_the_worker_syncs_every_live_listing_of_the_agency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dar_api import worker
    from dar_api.modules.automation.jobs import JobRun
    from dar_api.modules.conversations.transport import FAKE
    from dar_api.modules.listings.storage import LocalStorage

    monkeypatch.setattr(
        worker, "current_storage", lambda: LocalStorage(str(tmp_path), MEDIA)
    )
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _ok(
            await c.put(
                "/publishing/connections/tayara",
                json={
                    "account_id": "tayara-user-1",
                    "token": "secret-app-token",
                    "settings": {"subcategory_ids": {"rent": "c1", "sale": "c2"}},
                },
                headers=h,
            )
        )
        await _ok(await c.post(f"/properties/{prop}/publications/tayara", headers=h))
        await _ok(
            await c.patch(f"/properties/{prop}", json={"status": "rented"}, headers=h)
        )
        agency_id = uuid.UUID(h["X-Agency-Id"])
        await worker.portal_sync(
            JobRun(agency_id, uuid.uuid4(), {}, datetime.now(UTC), FAKE, None)
        )
        [row] = await _ok(await c.get(f"/properties/{prop}/publications", headers=h))
    assert row["status"] == "manual_required"


async def test_tayara_creates_then_hands_updates_and_withdrawals_to_a_person() -> None:
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        not_connected = await _ok(
            await c.post(f"/properties/{prop}/publications/tayara", headers=h)
        )
        assert not_connected["status"] == "failed"
        await _ok(
            await c.put(
                "/publishing/connections/tayara",
                json={
                    "account_id": "tayara-user-1",
                    "token": "secret-app-token",
                    "settings": {"subcategory_ids": {"rent": "c1", "sale": "c2"}},
                },
                headers=h,
            )
        )
        listed = await _ok(await c.get("/publishing/connections", headers=h))
        assert "secret-app-token" not in str(listed)

        pub = await _ok(
            await c.post(f"/properties/{prop}/publications/tayara", headers=h)
        )
        assert pub["status"] == "published" and pub["external_url"]
        assert FAKES[Destination.TAYARA].calls[0]["account_id"] == "tayara-user-1"

        await _ok(
            await c.patch(f"/properties/{prop}", json={"price": "1700"}, headers=h)
        )
        [outcome] = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert (outcome["step"], outcome["status"]) == (
            "manual_update",
            "manual_required",
        )
        [row] = await _ok(await c.get(f"/properties/{prop}/publications", headers=h))
        assert any("1700 TND" in line for line in row["manual_task"]["checklist"])
        assert len(FAKES[Destination.TAYARA].calls) == 1  # no edit endpoint was called

        done = await _ok(
            await c.post(
                f"/publications/{row['id']}/resolve",
                json={"status": "published"},
                headers=h,
            )
        )
        assert done["status"] == "published" and done["manual_task"] is None
        # Resolved with the new price: nothing left to do until the next change.
        [again] = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert again["step"] == "nothing"

        await _ok(
            await c.patch(f"/properties/{prop}", json={"status": "rented"}, headers=h)
        )
        [gone] = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert (gone["step"], gone["status"]) == ("manual_withdraw", "manual_required")


async def test_facebook_updates_and_withdraws_through_its_adapter() -> None:
    fake = FAKES[Destination.FACEBOOK]
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _photo(c, h, prop)
        await _ok(
            await c.put(
                "/publishing/connections/facebook",
                json={"account_id": "page-1", "token": "page-token-123"},
                headers=h,
            )
        )
        pub = await _ok(
            await c.post(f"/properties/{prop}/publications/facebook", headers=h)
        )
        assert pub["status"] == "published"
        await _ok(
            await c.patch(f"/properties/{prop}", json={"price": "1650"}, headers=h)
        )
        await _ok(await c.post(f"/properties/{prop}/publications/sync", headers=h))
        assert [call["action"] for call in fake.calls] == ["create", "update"]
        assert fake.calls[1]["listing"].price == 1650

        await _ok(
            await c.patch(f"/properties/{prop}", json={"status": "sold"}, headers=h)
        )
        [outcome] = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert (outcome["step"], outcome["status"]) == ("withdraw", "withdrawn")
        assert fake.calls[-1] == {
            "action": "withdraw",
            "external_id": pub["external_id"],
        }


async def test_a_failed_withdrawal_becomes_a_task_and_an_unknown_post_waits() -> None:
    from dar_api.modules.listings.destinations import PublishRefused, PublishUnknown

    fake = FAKES[Destination.FACEBOOK]
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _ok(
            await c.put(
                "/publishing/connections/facebook",
                json={"account_id": "page-1", "token": "page-token-123"},
                headers=h,
            )
        )
        fake.fail_with = PublishUnknown("timeout")
        pub = await _ok(
            await c.post(f"/properties/{prop}/publications/facebook", headers=h)
        )
        assert pub["status"] == "queued" and "timeout" in pub["error"]
        again = await c.post(f"/properties/{prop}/publications/facebook", headers=h)
        assert again.status_code == 409  # never posted a second time blindly

        await _ok(
            await c.post(
                f"/publications/{pub['id']}/resolve",
                json={"status": "published", "external_id": "post-9"},
                headers=h,
            )
        )
        fake.fail_with = PublishRefused("token expired")
        await _ok(
            await c.patch(f"/properties/{prop}", json={"status": "rented"}, headers=h)
        )
        [outcome] = await _ok(
            await c.post(f"/properties/{prop}/publications/sync", headers=h)
        )
        assert outcome["status"] == "manual_required"


async def test_manual_portals_and_instagram_rules() -> None:
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        pub = await _ok(
            await c.post(f"/properties/{prop}/publications/menzili", headers=h)
        )
        assert pub["status"] == "manual_required"
        assert pub["manual_task"]["kind"] == "post"
        assert "S+3 La Marsa" in pub["manual_task"]["text"]

        await _ok(
            await c.put(
                "/publishing/connections/instagram",
                json={"account_id": "ig-1", "token": "page-token-123"},
                headers=h,
            )
        )
        no_photo = await _ok(
            await c.post(f"/properties/{prop}/publications/instagram", headers=h)
        )
        assert no_photo["status"] == "failed" and "photo" in no_photo["error"]

        manual = await c.put("/publishing/connections/menzili", json={}, headers=h)
        assert manual.status_code == 422


@dataclass
class FakeWriter:
    text: str = "Appartement S+3 à La Marsa, 1800 DT par mois. #LaMarsa"
    prompts: list[str] = field(default_factory=list)

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.prompts.append(str(messages[-1]))
        return ModelResponse(parts=[TextPart(self.text)])


def _use_models(
    monkeypatch: pytest.MonkeyPatch, writer: FakeWriter, derja: str | None
) -> None:
    from dar_api.modules.agent.providers import Models
    from dar_api.modules.listings import content
    from dar_api.modules.memory.embeddings import FakeEmbedder

    derja_model = (
        FunctionModel(lambda m, i: ModelResponse(parts=[TextPart(derja)]))
        if derja
        else None
    )
    models = Models(
        operator=FunctionModel(writer),
        extractor=FunctionModel(writer),
        derja=derja_model,
        embedder=FakeEmbedder(),
    )
    monkeypatch.setattr(content, "current_models", lambda: models)


async def test_generated_copy_waits_for_approval_and_follows_the_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writer = FakeWriter()
    _use_models(monkeypatch, writer, derja=None)
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _ok(
            await c.put(
                "/memory/document",
                json={
                    "path": "agency/style.md",
                    "body": "- Ton chaleureux, tutoiement.",
                },
                headers=h,
            )
        )
        [draft] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["instagram"]},
                headers=h,
            )
        )
        assert (draft["status"], draft["level"]) == ("pending", "ask")
        assert draft["checks"]["unsourced"] == []
        assert "Ton chaleureux" in writer.prompts[0] and "1800" in writer.prompts[0]

        too_long = await c.post(
            f"/listing-content/{draft['id']}/decision",
            json={"decision": "approve", "text": "x" * 2201},
            headers=h,
        )
        assert too_long.status_code == 422
        approved = await _ok(
            await c.post(
                f"/listing-content/{draft['id']}/decision",
                json={"decision": "approve", "text": "Texte revu."},
                headers=h,
            )
        )
        assert approved["status"] == "approved" and approved["body"] == "Texte revu."

        await _ok(await c.put("/policies/publish", json={"level": "act"}, headers=h))
        [auto] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["facebook"]},
                headers=h,
            )
        )
        assert auto["status"] == "approved"
        writer.text = "S+3 à 1500 DT seulement !"  # a price the facts do not hold
        [held] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["facebook"]},
                headers=h,
            )
        )
        assert held["status"] == "pending" and held["checks"]["unsourced"]


async def test_derja_copy_goes_through_openai_and_the_fact_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writer = FakeWriter(text="Appartement S+3 à La Marsa, 1800 DT par mois.")
    _use_models(monkeypatch, writer, derja="شقة S+3 في المرسى ب 1800 DT في الشهر.")
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _ok(
            await c.patch("/settings", json={"channel_language": "tn_derja"}, headers=h)
        )
        [row] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["facebook"]},
                headers=h,
            )
        )
        assert row["language"] == "tn_derja" and row["script"] == "arabic"
        assert row["body"].startswith("شقة") and row["draft"] == writer.text
        assert row["checks"]["derja_attempts"] == [[]]

        _use_models(
            monkeypatch, writer, derja="شقة S+3 ب 1900 DT."
        )  # changes the price
        [held] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["facebook"]},
                headers=h,
            )
        )
        assert (held["status"], held["level"]) == ("pending", "human")
        assert (
            held["body"] == writer.text
        )  # a person starts from the checked French text


async def test_the_calendar_runs_due_posts_once_their_copy_is_approved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dar_api import worker
    from dar_api.modules.automation.jobs import JobRun
    from dar_api.modules.conversations.transport import FAKE
    from dar_api.modules.listings.storage import LocalStorage

    _use_models(monkeypatch, FakeWriter(), derja=None)
    monkeypatch.setattr(
        worker, "current_storage", lambda: LocalStorage(str(tmp_path), MEDIA)
    )
    async with _client(_user()) as c:
        h, prop = await _setup(c)
        await _photo(c, h, prop)
        await _ok(
            await c.put(
                "/publishing/connections/facebook",
                json={"account_id": "page-1", "token": "page-token-123"},
                headers=h,
            )
        )
        [draft] = await _ok(
            await c.post(
                f"/properties/{prop}/content",
                json={"destinations": ["facebook"]},
                headers=h,
            )
        )
        post = await _ok(
            await c.post(
                "/calendar",
                json={
                    "property_id": prop,
                    "destination": "facebook",
                    "content_id": draft["id"],
                    "run_at": "2026-01-01T09:00:00+01:00",
                },
                headers=h,
            )
        )
        assert await _ok(await c.post("/calendar/run-due", headers=h)) == []
        await _ok(
            await c.post(
                f"/listing-content/{draft['id']}/decision",
                json={"decision": "approve"},
                headers=h,
            )
        )
        # The worker's job, not the button, publishes it once approved.
        await worker.content_calendar(
            JobRun(
                uuid.UUID(h["X-Agency-Id"]),
                uuid.uuid4(),
                {},
                datetime.now(UTC),
                FAKE,
                None,
            )
        )
        assert await _ok(await c.post("/calendar/run-due", headers=h)) == []
        assert FAKES[Destination.FACEBOOK].calls[0]["listing"].text == draft["body"]
        [listed] = await _ok(await c.get("/calendar", headers=h))
        assert (listed["id"], listed["status"]) == (post["id"], "done")


async def test_another_agency_sees_and_touches_nothing() -> None:
    async with _client(_user()) as c, _client(_user()) as other:
        h, prop = await _setup(c)
        photo = await _photo(c, h, prop)
        await _ok(await c.post(f"/properties/{prop}/publications/website", headers=h))
        h2, _ = await _setup(other)
        assert (
            await other.get(f"/properties/{prop}/photos", headers=h2)
        ).status_code == 404
        assert (
            await other.delete(f"/properties/{prop}/photos/{photo['id']}", headers=h2)
        ).status_code == 404
        assert (
            await other.post(f"/properties/{prop}/publications/website", headers=h2)
        ).status_code == 404
        assert await _ok(await other.get("/publications", headers=h2)) == []
        assert (
            await other.post(
                "/calendar",
                json={
                    "property_id": prop,
                    "destination": "facebook",
                    "run_at": "2026-01-01T09:00:00+01:00",
                },
                headers=h2,
            )
        ).status_code == 404
