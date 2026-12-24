"""The WhatsApp ledger end to end, against a migrated database: set RUN_DB_TESTS=1."""

import os
import random
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from dar_api.core.config import get_settings
from dar_api.modules.conversations.transport import (
    FAKE,
    TransportRefused,
    TransportUnknown,
)
from tests.whatsapp_payloads import signed, status, text_message

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

SECRET = "test-app-secret"
TOKEN = "EAAG" + "x" * 40


@pytest.fixture(autouse=True)
def whatsapp_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    monkeypatch.setattr(settings, "whatsapp_verify_token", "verify-me")
    if not settings.sealing_key:
        monkeypatch.setattr(settings, "sealing_key", Fernet.generate_key().decode())
    FAKE.sent.clear()
    FAKE.fail_with = None
    yield
    FAKE.fail_with = None


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


def _digits(n: int) -> str:
    return "".join(random.choices("0123456789", k=n))


class Agency:
    """An agency with one connected WhatsApp number, seen through its owner's client."""

    def __init__(self, client: AsyncClient, agency_id: str, number: str) -> None:
        self.client = client
        self.headers = {"X-Agency-Id": agency_id}
        self.id = agency_id
        self.number = number

    async def webhook(self, body: dict[str, Any]) -> None:
        raw, headers = signed(body, SECRET)
        response = await self.client.post(
            "/webhooks/whatsapp", content=raw, headers=headers
        )
        assert response.status_code == 200, response.text

    async def customer_writes(self, wa_id: str, *, hours_ago: float = 0) -> str:
        wamid = f"wamid.in.{uuid.uuid4().hex}"
        when = int(time.time() - hours_ago * 3600)
        await self.webhook(
            text_message(
                self.number, wa_id=wa_id, wamid=wamid, body="Salam", timestamp=when
            )
        )
        return wamid

    async def conversations(self, **params: str) -> list[dict[str, Any]]:
        response = await self.client.get(
            "/conversations", headers=self.headers, params=params
        )
        assert response.status_code == 200, response.text
        return list(response.json())

    async def reply(self, conversation_id: str, **body: Any) -> Any:
        body.setdefault("idempotency_key", uuid.uuid4().hex)
        return await self.client.post(
            f"/conversations/{conversation_id}/messages",
            headers=self.headers,
            json=body,
        )

    async def messages(self, conversation_id: str) -> list[dict[str, Any]]:
        response = await self.client.get(
            f"/conversations/{conversation_id}/messages", headers=self.headers
        )
        assert response.status_code == 200, response.text
        return list(response.json())


async def _agency(client: AsyncClient) -> Agency:
    created = await client.post("/agencies", json={"name": "Agence Test"})
    assert created.status_code == 201, created.text
    agency_id = str(created.json()["id"])
    number = _digits(15)
    connected = await client.post(
        "/channels/whatsapp",
        headers={"X-Agency-Id": agency_id},
        json={
            "phone_number_id": number,
            "waba_id": _digits(15),
            "display_phone": "+216 71 000 000",
            "access_token": TOKEN,
        },
    )
    assert connected.status_code == 201, connected.text
    return Agency(client, agency_id, number)


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


async def test_meta_verification_echoes_the_challenge_only_with_the_token() -> None:
    async with _client(_user()) as client:
        ok = await client.get(
            "/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me",
                "hub.challenge": "42",
            },
        )
        wrong = await client.get(
            "/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "nope",
                "hub.challenge": "42",
            },
        )
    assert (ok.status_code, ok.text) == (200, "42")
    assert wrong.status_code == 403


async def test_an_unsigned_webhook_is_refused() -> None:
    async with _client(_user()) as client:
        raw, _ = signed({"entry": []}, SECRET)
        response = await client.post(
            "/webhooks/whatsapp",
            content=raw,
            headers={"X-Hub-Signature-256": "sha256=00"},
        )
    assert response.status_code == 401


async def test_the_token_is_sealed_and_never_returned() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.conversations.models import ChannelConnection

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client)
        listed = await client.get("/channels", headers=agency.headers)
    assert TOKEN not in listed.text
    assert listed.json()[0]["webhook_status"] == "pending"
    async with scoped_session(user_id=user, agency_id=uuid.UUID(agency.id)) as session:
        sealed = await session.scalar(select(ChannelConnection.access_token_sealed))
    assert sealed is not None and TOKEN not in sealed


async def test_a_retried_webhook_stores_the_message_once() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        body = text_message(
            agency.number,
            wa_id="21620123456",
            wamid=f"wamid.{uuid.uuid4().hex}",
            body="3asslema, l'appartement mazel?",
            timestamp=int(time.time()),
        )
        await agency.webhook(body)
        await agency.webhook(body)  # Meta retries on any doubt
        [conversation] = await agency.conversations(open="true", unanswered="true")
        messages = await agency.messages(conversation["id"])
        customers = await client.get("/customers", headers=agency.headers)
        channels = await client.get("/channels", headers=agency.headers)
    assert [(m["direction"], m["body"]) for m in messages] == [
        ("in", "3asslema, l'appartement mazel?")
    ]
    assert [(c["phone"], c["full_name"]) for c in customers.json()] == [
        ("+21620123456", "Sami")
    ]
    assert channels.json()[0]["webhook_status"] == "active"


async def test_a_later_message_reuses_the_open_conversation() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000001")
        await agency.customer_writes("21620000001")
        [conversation] = await agency.conversations()
        assert len(await agency.messages(conversation["id"])) == 2


async def test_a_reply_inside_the_window_is_sent_once_per_key() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000002", hours_ago=1)
        [conversation] = await agency.conversations()
        first = await agency.reply(
            conversation["id"], text="Mazel, ija nwarrik", idempotency_key="key-000001"
        )
        again = await agency.reply(
            conversation["id"], text="Mazel, ija nwarrik", idempotency_key="key-000001"
        )
        answered = await agency.conversations(unanswered="true")
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "sent"
    assert again.json()["id"] == first.json()["id"]
    assert [(s["to"], s["text"]["body"]) for s in FAKE.sent] == [
        ("21620000002", "Mazel, ija nwarrik")
    ]
    assert answered == []


async def test_outside_the_window_only_a_template_is_sent() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000003", hours_ago=25)
        [conversation] = await agency.conversations()
        text = await agency.reply(conversation["id"], text="Bonjour")
        template = await agency.reply(
            conversation["id"],
            template={
                "name": "viewing_reminder",
                "language": "fr",
                "category": "utility",
            },
        )
    assert text.status_code == 409
    assert "24 hours" in text.json()["detail"]
    assert template.status_code == 201, template.text
    assert [s["type"] for s in FAKE.sent] == ["template"]


async def test_status_callbacks_move_a_message_forward_only() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        wa_id = "21620000004"
        await agency.customer_writes(wa_id)
        [conversation] = await agency.conversations()
        sent = await agency.reply(conversation["id"], text="Ahla")
        wamid = await _provider_id(agency, sent.json()["id"])
        now = int(time.time())
        for state in ("read", "delivered"):  # Meta does not promise order
            await agency.webhook(
                status(
                    agency.number, wamid=wamid, state=state, wa_id=wa_id, timestamp=now
                )
            )
        [_, out] = await agency.messages(conversation["id"])
    assert out["status"] == "read"


async def test_a_failure_callback_records_metas_reason() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        wa_id = "21620000005"
        await agency.customer_writes(wa_id)
        [conversation] = await agency.conversations()
        sent = await agency.reply(conversation["id"], text="Ahla")
        wamid = await _provider_id(agency, sent.json()["id"])
        await agency.webhook(
            status(
                agency.number,
                wamid=wamid,
                state="failed",
                wa_id=wa_id,
                timestamp=int(time.time()),
                errors=[
                    {
                        "code": 131047,
                        "title": "Re-engagement message",
                        "message": "Re-engagement message",
                        "error_data": {"details": "More than 24 hours have passed."},
                    }
                ],
            )
        )
        [_, out] = await agency.messages(conversation["id"])
    assert out["status"] == "failed"
    assert out["error"].startswith("131047: Re-engagement message")


async def test_a_refused_send_fails_and_an_unclear_one_is_never_resent() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000006")
        [conversation] = await agency.conversations()
        FAKE.fail_with = TransportRefused("131026: Message undeliverable")
        refused = await agency.reply(conversation["id"], text="Ahla")
        FAKE.fail_with = TransportUnknown("timed out")
        unclear = await agency.reply(
            conversation["id"], text="Ahla", idempotency_key="key-unclear"
        )
        FAKE.fail_with = None
        retried = await agency.reply(
            conversation["id"], text="Ahla", idempotency_key="key-unclear"
        )
    assert refused.json()["status"] == "failed"
    assert unclear.json()["status"] == "unknown"
    assert retried.json()["id"] == unclear.json()["id"]
    assert FAKE.sent == []


async def test_an_agency_never_sees_another_agencys_conversations() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.conversations.models import Conversation, InboundEvent, Message

    a_user, b_user = _user(), _user()
    async with _client(a_user) as a_client, _client(b_user) as b_client:
        a, b = await _agency(a_client), await _agency(b_client)
        await a.customer_writes("21620000007")
        [conversation] = await a.conversations()
        assert await b.conversations() == []
        hidden = await b_client.get(
            f"/conversations/{conversation['id']}/messages", headers=b.headers
        )
        reply = await b.reply(conversation["id"], text="Ahla")
    assert hidden.status_code == 404
    assert reply.status_code == 404
    async with scoped_session(user_id=b_user, agency_id=uuid.UUID(b.id)) as session:
        # No agency filter on purpose: row security must still return nothing of A's.
        for model in (Conversation, Message, InboundEvent):
            assert (await session.scalars(select(model))).all() == []


async def test_the_app_role_cannot_rewrite_or_delete_a_message() -> None:
    from sqlalchemy import delete, update
    from sqlalchemy.exc import ProgrammingError

    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.conversations.models import Message

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000008")
    for statement in (update(Message).values(body="rewritten"), delete(Message)):
        with pytest.raises(ProgrammingError, match="permission denied"):
            async with scoped_session(
                user_id=user, agency_id=uuid.UUID(agency.id)
            ) as session:
                await session.execute(
                    statement.where(Message.agency_id == uuid.UUID(agency.id))
                )


async def test_assigning_to_a_stranger_is_refused_and_close_works() -> None:
    user = _user()
    async with _client(user) as client:
        agency = await _agency(client)
        await agency.customer_writes("21620000009")
        [conversation] = await agency.conversations()
        url = f"/conversations/{conversation['id']}"
        stranger = await client.patch(
            url, headers=agency.headers, json={"assigned_to": "nobody"}
        )
        mine = await client.patch(
            url, headers=agency.headers, json={"assigned_to": user}
        )
        assert [c["id"] for c in await agency.conversations(mine="true")] == [
            conversation["id"]
        ]
        closed = await client.patch(
            url, headers=agency.headers, json={"status": "closed"}
        )
        assert await agency.conversations(open="true") == []
    assert stranger.status_code == 422
    assert mine.json()["assigned_to"] == user
    assert closed.json()["status"] == "closed"


async def _provider_id(agency: Agency, message_id: str) -> str:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.conversations.models import Message

    async with scoped_session(
        user_id="test", agency_id=uuid.UUID(agency.id)
    ) as session:
        wamid = await session.scalar(
            select(Message.provider_message_id).where(
                Message.id == uuid.UUID(message_id)
            )
        )
    assert wamid is not None
    return wamid


async def test_a_status_that_beats_the_send_is_applied_once_the_id_is_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wamid = f"wamid.early.{uuid.uuid4().hex}"

    async def send(**_: Any) -> str:
        return wamid

    monkeypatch.setattr(FAKE, "send", send)
    async with _client(_user()) as client:
        agency = await _agency(client)
        wa_id = "21620000010"
        await agency.customer_writes(wa_id)
        [conversation] = await agency.conversations()
        # Meta's callback lands before the guard has written the provider id.
        await agency.webhook(
            status(
                agency.number,
                wamid=wamid,
                state="delivered",
                wa_id=wa_id,
                timestamp=int(time.time()),
            )
        )
        sent = await agency.reply(conversation["id"], text="Ahla")
    assert sent.json()["status"] == "delivered"
