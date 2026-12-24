"""Consent, AI disclosure, AML, erasure, the provider register and the inbox, against a migrated
database: set RUN_DB_TESTS=1."""

import os
import random
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DBAPIError

from dar_api.core.config import get_settings
from dar_api.core.tenancy import scoped_session
from dar_api.modules.conversations.transport import FAKE
from tests.whatsapp_payloads import signed, text_message

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

SECRET = "test-app-secret"
LISTED = "Zorg Example Sanctioned"  # on the fake sanctions list


@pytest.fixture(autouse=True)
def whatsapp_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    if not settings.sealing_key:
        monkeypatch.setattr(settings, "sealing_key", Fernet.generate_key().decode())
    FAKE.sent.clear()
    FAKE.fail_with = None
    yield


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


def _digits(n: int) -> str:
    return "".join(random.choices("0123456789", k=n))


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


class Agency:
    """An agency with a WhatsApp number, seen through one member's client."""

    def __init__(self, client: AsyncClient, agency_id: str, number: str, user: str):
        self.client, self.id, self.number, self.user = client, agency_id, number, user
        self.headers = {"X-Agency-Id": agency_id}

    async def call(self, method: str, url: str, expect: int = 200, **kw: Any) -> Any:
        response = await self.client.request(method, url, headers=self.headers, **kw)
        assert response.status_code == expect, response.text
        return response.json() if response.content and expect != 204 else None

    async def customer_writes(self, body: str, wa_id: str) -> str:
        wamid = f"wamid.in.{uuid.uuid4().hex}"
        raw, headers = signed(
            text_message(
                self.number,
                wa_id=wa_id,
                wamid=wamid,
                body=body,
                timestamp=int(time.time()),
            ),
            SECRET,
        )
        response = await self.client.post(
            "/webhooks/whatsapp", content=raw, headers=headers
        )
        assert response.status_code == 200, response.text
        return wamid

    async def conversation_of(self, wa_id: str) -> dict[str, Any]:
        customer = await self.customer(wa_id)
        [conversation] = await self.call(
            "GET", "/conversations", params={"customer_id": customer["id"]}
        )
        return dict(conversation)

    async def customer(self, wa_id: str) -> dict[str, Any]:
        [found] = await self.call("GET", "/customers", params={"q": wa_id})
        return dict(found)

    async def reply(self, conversation_id: str, expect: int, **body: Any) -> Any:
        body.setdefault("idempotency_key", uuid.uuid4().hex)
        return await self.call(
            "POST",
            f"/conversations/{conversation_id}/messages",
            expect=expect,
            json=body,
        )

    async def add_member(self, user_id: str, role: str = "agent") -> None:
        from dar_api.modules.agencies.models import Member, MemberRole, User

        async with scoped_session(user_id=self.user, agency_id=uuid.UUID(self.id)) as s:
            s.add(User(id=user_id))
            await s.flush()
            s.add(
                Member(
                    agency_id=uuid.UUID(self.id), user_id=user_id, role=MemberRole(role)
                )
            )


async def _agency(client: AsyncClient, user: str, name: str = "Agence Test") -> Agency:
    created = await client.post("/agencies", json={"name": name})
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
            "access_token": "EAAG" + "x" * 40,
        },
    )
    assert connected.status_code == 201, connected.text
    return Agency(client, agency_id, number, user)


MARKETING = {"name": "new_listing", "language": "fr"}  # unlabelled: marketing
UTILITY = {"name": "viewing_reminder", "language": "fr", "category": "utility"}


async def test_stop_blocks_marketing_templates_but_not_service_replies() -> None:
    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        wa_id = "216" + _digits(8)
        await agency.customer_writes("Salam", wa_id)
        conversation = await agency.conversation_of(wa_id)
        customer = await agency.customer(wa_id)
        cid = conversation["id"]

        await agency.reply(cid, 409, template=MARKETING)  # no consent yet
        await agency.call(
            "POST",
            f"/customers/{customer['id']}/consents",
            201,
            json={
                "purpose": "marketing",
                "action": "granted",
                "channel": "whatsapp",
                "evidence": "Ticked the box on the website form",
                "wording_shown": "J'accepte de recevoir les nouvelles annonces.",
                "at": datetime.now(UTC).isoformat(),
            },
        )
        assert (await agency.customer(wa_id))["marketing_consent_at"] is not None
        await agency.reply(cid, 201, template=MARKETING)

        stop = await agency.customer_writes("STOP", wa_id)
        assert (await agency.customer(wa_id))["marketing_consent_at"] is None
        refused = await agency.reply(cid, 409, template=MARKETING)
        assert "marketing" in refused["detail"]
        await agency.reply(cid, 201, template=UTILITY)
        await agency.reply(cid, 201, text="Bien noté, vous ne recevrez plus d'offres.")

        events = await agency.call("GET", f"/customers/{customer['id']}/consents")
    assert [(e["action"], e["channel"]) for e in events] == [
        ("granted", "whatsapp"),
        ("withdrawn", "whatsapp"),
    ]
    assert stop in events[-1]["evidence"] and events[-1]["message_id"]
    assert [s["template"]["name"] for s in FAKE.sent if s["type"] == "template"] == [
        "new_listing",
        "viewing_reminder",
    ]
    # Meta never sees our category field.
    assert all("category" not in s.get("template", {}) for s in FAKE.sent)


async def test_staff_entered_consent_goes_through_the_ledger() -> None:
    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        at = "2026-11-02T10:00:00+00:00"
        customer = await agency.call(
            "POST",
            "/customers",
            201,
            json={"full_name": "Mme Consent", "marketing_consent_at": at},
        )
        assert customer["marketing_consent_at"] is not None
        changed = await agency.call(
            "PATCH",
            f"/customers/{customer['id']}",
            json={"marketing_consent_at": None},
        )
        events = await agency.call("GET", f"/customers/{customer['id']}/consents")
    assert changed["marketing_consent_at"] is None
    assert [(e["action"], e["recorded_by"]) for e in events] == [
        ("granted", user),
        ("withdrawn", user),
    ]


async def test_the_agents_first_message_discloses_it_is_an_ai_once() -> None:
    from dar_api.modules.agent.models import AGENT_USER_ID
    from dar_api.modules.conversations.guard import Outgoing, send
    from dar_api.modules.conversations.models import Conversation

    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user, name="Dar Immo")
        wa_id = "216" + _digits(8)
        await agency.customer_writes("3aslema, famma S+2?", wa_id)
        customer = await agency.customer(wa_id)
        await agency.call(
            "PATCH",
            f"/customers/{customer['id']}",
            json={"language": "tn_derja", "script": "latin"},
        )
        conversation = await agency.conversation_of(wa_id)

    async def agent_says(text: str) -> str:
        message = await send(
            agency_id=uuid.UUID(agency.id),
            actor_id=AGENT_USER_ID,
            conversation_id=uuid.UUID(conversation["id"]),
            idempotency_key=uuid.uuid4().hex,
            outgoing=Outgoing(text=text, by_agent=True),
            transport=FAKE,
        )
        return message.body or ""

    first = await agent_says("Famma S+2 b 1500 DT.")
    second = await agent_says("T7eb visite?")
    assert (
        first == "Rak te7ki m3a l'assistant IA mta3 Dar Immo.\n\nFamma S+2 b 1500 DT."
    )
    assert second == "T7eb visite?"
    async with scoped_session(user_id=user, agency_id=uuid.UUID(agency.id)) as s:
        disclosed_at = await s.scalar(
            select(Conversation.ai_disclosed_at).where(
                Conversation.agency_id == uuid.UUID(agency.id),
                Conversation.id == uuid.UUID(conversation["id"]),
            )
        )
    assert disclosed_at is not None


async def test_an_agency_sets_its_own_disclosure_and_a_member_reply_carries_none() -> (
    None
):
    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        await agency.call(
            "PATCH",
            "/settings",
            json={"ai_disclosure": {"fr": "Assistant automatique de {agency}."}},
        )
        bad = await c.patch(
            "/settings", headers=agency.headers, json={"ai_disclosure": {"de": "x"}}
        )
        wa_id = "216" + _digits(8)
        await agency.customer_writes("Bonjour", wa_id)
        conversation = await agency.conversation_of(wa_id)
        member = await agency.reply(conversation["id"], 201, text="Bonjour, Sami ici.")
    assert bad.status_code == 422
    assert member["body"] == "Bonjour, Sami ici."
    assert member["author"] == "member" and member["author_member_id"] == user


async def _sale(agency: Agency) -> tuple[str, str, str]:
    """A sale between a seller who owns the flat and a buyer; returns sale, buyer, seller."""
    seller = await agency.call(
        "POST", "/customers", 201, json={"full_name": "Mme Vendeuse"}
    )
    buyer = await agency.call("POST", "/customers", 201, json={"full_name": LISTED})
    prop = await agency.call(
        "POST",
        "/properties",
        201,
        json={
            "reference": f"V-{_digits(4)}",
            "title": "Villa Gammarth",
            "deal": "sale",
            "kind": "villa",
            "price": "900000.000",
            "city": "Tunis",
            "owner_id": seller["id"],
        },
    )
    sale = await agency.call(
        "POST",
        "/sales",
        201,
        json={
            "property_id": prop["id"],
            "buyer_id": buyer["id"],
            "agreed_price": "850000.000",
        },
    )
    return sale["id"], buyer["id"], seller["id"]


KYC = {
    "document_type": "passport",
    "document_number": "X1234567",
    "nationality": "FR",
    "address": "12 rue de Marseille, Tunis",
}


async def test_kyc_is_screened_kept_and_never_deleted_by_the_app() -> None:
    from dar_api.modules.compliance.models import KycRecord

    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        sale, buyer, seller = await _sale(agency)
        wrong = await c.post(
            "/aml/kyc",
            headers=agency.headers,
            json={**KYC, "sale_id": sale, "customer_id": seller, "party": "buyer"},
        )
        kyc = await agency.call(
            "POST",
            "/aml/kyc",
            201,
            json={**KYC, "sale_id": sale, "customer_id": buyer, "party": "buyer"},
        )
        company = await c.post(
            "/aml/kyc",
            headers=agency.headers,
            json={
                **KYC,
                "sale_id": sale,
                "customer_id": seller,
                "party": "seller",
                "is_company": True,
            },
        )
        again = await agency.call("POST", f"/aml/kyc/{kyc['id']}/screenings", 201)
    assert wrong.status_code == 422
    assert company.status_code == 422  # a company names its beneficial owners
    [screening] = kyc["screenings"]
    assert screening["hit"] and screening["matches"][0]["name"] == LISTED
    assert again["hit"]
    assert kyc["retain_until"] >= str(datetime.now(UTC).date() + timedelta(days=3650))
    with pytest.raises(DBAPIError, match="permission denied"):
        async with scoped_session(user_id=user, agency_id=uuid.UUID(agency.id)) as s:
            await s.execute(
                delete(KycRecord).where(KycRecord.id == uuid.UUID(kyc["id"]))
            )


async def test_the_suspicion_register_is_read_only_by_reviewers() -> None:
    from dar_api.modules.compliance.models import Suspicion

    owner, rep = _user(), _user()
    async with _client(owner) as c:
        agency = await _agency(c, owner)
        await agency.add_member(rep)
        sale, buyer, _ = await _sale(agency)
    async with _client(rep) as rc:
        as_rep = Agency(rc, agency.id, agency.number, rep)
        raised = await as_rep.call(
            "POST",
            "/aml/suspicions",
            201,
            json={
                "sale_id": sale,
                "customer_id": buyer,
                "reason": "Paid in cash from a third party.",
            },
        )
        refused = await rc.get("/aml/suspicions", headers=agency.headers)
        # Row-level security hides the register even from a query that skips the role check.
        async with scoped_session(user_id=rep, agency_id=uuid.UUID(agency.id)) as s:
            seen = await s.scalar(select(func.count()).select_from(Suspicion))
    async with _client(owner) as c:
        as_owner = Agency(c, agency.id, agency.number, owner)
        [listed] = await as_owner.call("GET", "/aml/suspicions")
        reviewed = await as_owner.call(
            "PATCH",
            f"/aml/suspicions/{raised['id']}",
            json={"reported_to_ctaf_at": datetime.now(UTC).isoformat()},
        )
        named = await c.patch(
            f"/members/{rep}", headers=agency.headers, json={"compliance_officer": True}
        )
        assert named.status_code == 200, named.text
    async with _client(rep) as rc:
        as_officer = Agency(rc, agency.id, agency.number, rep)
        officer_sees = await as_officer.call("GET", "/aml/suspicions")
    assert refused.status_code == 403 and seen == 0
    assert listed["id"] == raised["id"] and listed["raised_by"] == rep
    assert reviewed["status"] == "reported" and reviewed["reviewed_by"] == owner
    assert [s["id"] for s in officer_sees] == [raised["id"]]


async def test_erasure_leaves_no_memory_behind_and_keeps_the_legal_ledger() -> None:
    from dar_api.modules.audit.models import AuditEntry
    from dar_api.modules.conversations.models import InboundEvent, Message
    from dar_api.modules.memory import recall
    from dar_api.modules.memory.embeddings import FakeEmbedder
    from dar_api.modules.memory.facts import Source, Subject
    from dar_api.modules.memory.models import Chunk, Document, Fact, SubjectKind
    from dar_api.modules.rentals.models import Payment

    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        aid = uuid.UUID(agency.id)
        wa_id, other_wa = "216" + _digits(8), "216" + _digits(8)
        wamid = await agency.customer_writes("Je cherche un S+3, budget 400000", wa_id)
        await agency.customer_writes("Bonjour", other_wa)
        customer, other = await agency.customer(wa_id), await agency.customer(other_wa)
        cid, oid = uuid.UUID(customer["id"]), uuid.UUID(other["id"])
        for who in (cid, oid):
            await agency.call(
                "POST",
                "/memory/facts",
                json={
                    "subject_kind": "customer",
                    "subject_id": str(who),
                    "predicate": "budget_max",
                    "value": 400000,
                },
            )
            await agency.call(
                "PUT",
                "/memory/document",
                json={"path": f"customers/{who}/profile.md", "body": "- Wants S+3"},
            )
        async with scoped_session(user_id=user, agency_id=aid) as s:
            message_id = await s.scalar(
                select(Message.id).where(
                    Message.agency_id == aid, Message.provider_message_id == wamid
                )
            )
            assert message_id is not None
            await recall.index_chunks(
                s,
                aid,
                [
                    recall.NewChunk(
                        "Je cherche un S+3",
                        datetime.now(UTC),
                        Source("message", message_id),
                        Subject(SubjectKind.CUSTOMER, cid),
                    ),
                    recall.NewChunk(
                        "Bonjour",
                        datetime.now(UTC),
                        Source("staff", None),
                        Subject(SubjectKind.CUSTOMER, oid),
                    ),
                ],
                FakeEmbedder(),
            )
        await agency.call(
            "POST",
            "/payments",
            201,
            json={
                "purpose": "other",
                "amount": "8000.000",
                "method": "cash",
                "paid_at": datetime.now(UTC).isoformat(),
                "payer_id": str(cid),
                "payer_name": "Sami Ben Ali",
                "payer_document": "CIN 01234567",
            },
        )
        preview = await agency.call("GET", f"/customers/{cid}/erasure")
        erased = await agency.call("POST", f"/customers/{cid}/erasure")
        twice = await c.post(f"/customers/{cid}/erasure", headers=agency.headers)
        after = await agency.call("GET", f"/customers/{cid}")
        [conversation] = await agency.call(
            "GET", "/conversations", params={"customer_id": str(cid)}
        )
        messages = await agency.call(
            "GET", f"/conversations/{conversation['id']}/messages"
        )

    assert preview["erased"] is False and erased["erased"] is True
    assert (
        erased["delete"]["memory_facts"] == 1 and erased["delete"]["memory_chunks"] == 1
    )
    assert "payments" in erased["keep"]
    assert twice.status_code == 409
    assert after["full_name"] == "Erased customer" and after["phone"] is None
    assert after["erased_at"] is not None
    assert conversation["customer_name"] == "Erased customer"
    assert all(m["body"] is None for m in messages)
    async with scoped_session(user_id=user, agency_id=aid) as s:

        async def count(model: Any, *where: Any) -> int:
            return int(
                await s.scalar(select(func.count()).select_from(model).where(*where))
                or 0
            )

        about = (Fact.subject_kind == SubjectKind.CUSTOMER) & (Fact.subject_id == cid)
        assert await count(Fact, about) == 0
        assert await count(Chunk, Chunk.subject_id == cid) == 0
        assert await count(Chunk, Chunk.source_id == message_id) == 0
        assert await count(Document, Document.path.startswith(f"customers/{cid}/")) == 0
        # The other customer's memory is untouched.
        assert await count(Fact, Fact.subject_id == oid) == 1
        assert await count(Chunk, Chunk.subject_id == oid) == 1
        assert await count(Document, Document.path.startswith(f"customers/{oid}/")) == 1
        payment = await s.scalar(select(Payment).where(Payment.payer_id == cid))
        assert payment is not None and payment.amount == 8000
        assert payment.payer_name == "Sami Ben Ali"  # the cash rule names the payer
        raw = await s.scalar(
            select(InboundEvent.payload).where(
                InboundEvent.provider_message_id == wamid
            )
        )
        assert raw == {"erased": True}
        actions = (
            await s.scalars(
                select(AuditEntry.action).where(AuditEntry.entity_id == cid)
            )
        ).all()
        assert "customer.erased" in actions


async def test_retention_erases_only_idle_leads() -> None:
    from dar_api.modules.compliance.retention import run_retention

    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        idle = await agency.call(
            "POST", "/customers", 201, json={"full_name": "Idle Lead"}
        )
        _, buyer, _ = await _sale(agency)
    later = datetime.now(UTC) + timedelta(days=731)
    erased = await run_retention(uuid.UUID(agency.id), later)
    assert uuid.UUID(idle["id"]) in erased
    assert uuid.UUID(buyer) not in erased  # tied to a sale: out of the job's reach


async def test_the_provider_register_is_seeded_edited_by_owners_and_exported() -> None:
    owner, rep = _user(), _user()
    async with _client(owner) as c:
        agency = await _agency(c, owner)
        await agency.add_member(rep)
        processors = await agency.call("GET", "/compliance/processors")
        openai = next(p for p in processors if p["name"] == "OpenAI")
        await agency.call(
            "PATCH",
            f"/compliance/processors/{openai['id']}",
            json={
                "inpdp_authorisation_ref": "INPDP-2027-001",
                "inpdp_authorised_on": "2027-01-15",
            },
        )
        export = await c.get("/compliance/processors/export", headers=agency.headers)
    async with _client(rep) as rc:
        refused = await rc.post(
            "/compliance/processors",
            headers=agency.headers,
            json={"name": "X", "country": "US", "purpose": "x", "data_sent": "x"},
        )
    names = {p["name"] for p in processors}
    assert {"OpenAI", "Neon"} <= names and any("Gemini" in n for n in names)
    assert any("Meta" in n for n in names)
    assert export.headers["content-type"].startswith("text/csv")
    assert "INPDP-2027-001,2027-01-15" in export.text
    assert refused.status_code == 403


async def test_the_inbox_shows_name_preview_and_who_wrote_each_message() -> None:
    user = _user()
    async with _client(user) as c:
        agency = await _agency(c, user)
        wa_a, wa_b = "216" + _digits(8), "216" + _digits(8)
        await agency.customer_writes("Bonjour, le S+2 est dispo ?", wa_a)
        await agency.customer_writes("Salam", wa_b)
        mine = await agency.conversation_of(wa_a)
        await agency.reply(mine["id"], 201, text="Oui, il est disponible.")
        listed = await agency.call("GET", "/conversations")
        single = await agency.call("GET", f"/conversations/{mine['id']}")
        messages = await agency.call("GET", f"/conversations/{mine['id']}/messages")
    assert len(listed) == 2
    assert single["customer_name"] == "Sami"
    assert single["last_message_preview"] == "Oui, il est disponible."
    assert single["last_message_preview_at"] is not None
    assert single["customer_id"] == mine["customer_id"]  # the old fields stay
    assert [(m["author"], m["author_member_id"]) for m in messages] == [
        ("customer", None),
        ("member", user),
    ]


async def test_compliance_records_never_cross_agencies() -> None:
    from dar_api.modules.compliance.models import ConsentEvent, KycRecord, Processor

    user_a, user_b = _user(), _user()
    async with _client(user_a) as ca:
        a = await _agency(ca, user_a)
        sale, buyer, _ = await _sale(a)
        kyc = await a.call(
            "POST",
            "/aml/kyc",
            201,
            json={**KYC, "sale_id": sale, "customer_id": buyer, "party": "buyer"},
        )
        await a.call(
            "POST",
            f"/customers/{buyer}/consents",
            201,
            json={
                "purpose": "marketing",
                "action": "granted",
                "channel": "form",
                "evidence": "form 17",
                "at": datetime.now(UTC).isoformat(),
            },
        )
    async with _client(user_b) as cb:
        b = await _agency(cb, user_b)
        h = b.headers
        assert (
            await cb.get(f"/customers/{buyer}/consents", headers=h)
        ).status_code == 404
        assert (
            await cb.get(f"/customers/{buyer}/erasure", headers=h)
        ).status_code == 404
        assert (
            await cb.post(f"/aml/kyc/{kyc['id']}/screenings", headers=h)
        ).status_code == 404
        assert await b.call("GET", "/aml/kyc", params={"sale_id": sale}) == []
        bad_kyc = await cb.post(
            "/aml/kyc",
            headers=h,
            json={**KYC, "sale_id": sale, "customer_id": buyer, "party": "buyer"},
        )
        assert bad_kyc.status_code == 404
        theirs = await b.call("GET", "/compliance/processors")
        # Even with no agency filter, row-level security shows B none of A's rows.
        async with scoped_session(user_id=user_b, agency_id=uuid.UUID(b.id)) as s:
            for model in (ConsentEvent, KycRecord):
                assert await s.scalar(select(func.count()).select_from(model)) == 0
            agencies = set(await s.scalars(select(Processor.agency_id)))
    assert agencies == {uuid.UUID(b.id)}
    assert len(theirs) == 4  # B's own seeded register, nothing of A's
