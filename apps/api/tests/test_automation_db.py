"""The worker and its workflows against a migrated database, models and WhatsApp faked.

Set RUN_DB_TESTS=1. Handlers are called with a chosen clock, so a rule about "tomorrow" or
"30 days on" is tested without waiting.
"""

import asyncio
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
from sqlalchemy import func, select, update

from dar_api.core.config import get_settings
from dar_api.modules.conversations.transport import FAKE
from tests.whatsapp_payloads import signed, text_message

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

SECRET = "test-app-secret"
LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def whatsapp_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    settings = get_settings()
    monkeypatch.setattr(settings, "whatsapp_app_secret", SECRET)
    if not settings.sealing_key:
        monkeypatch.setattr(settings, "sealing_key", Fernet.generate_key().decode())
    FAKE.sent.clear()
    FAKE.fail_with = None
    yield


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


class Agency:
    """A signed-in member's agency with its WhatsApp number, driven through the API."""

    def __init__(self, client: AsyncClient, user: str, agency_id: str, number: str):
        self.client, self.user, self.number = client, user, number
        self.id = uuid.UUID(agency_id)
        self.headers = {"X-Agency-Id": agency_id}

    async def post(self, url: str, body: dict[str, Any] | None = None) -> Any:
        response = await self.client.post(url, json=body or {}, headers=self.headers)
        assert response.status_code in (200, 201), response.text
        return response.json()

    async def get(self, url: str, **params: Any) -> Any:
        response = await self.client.get(url, params=params, headers=self.headers)
        assert response.status_code == 200, response.text
        return response.json()

    async def customer(self, name: str, consent: bool = False) -> str:
        phone = "+2162" + "".join(random.choices("0123456789", k=7))
        body: dict[str, Any] = {"full_name": name, "phone": phone, "language": "fr"}
        if consent:
            body["marketing_consent_at"] = "2026-01-01T00:00:00Z"
        return str((await self.post("/customers", body))["id"])

    async def fact(self, customer: str, predicate: str, value: Any) -> None:
        await self.post(
            "/memory/facts",
            {
                "subject_kind": "customer",
                "subject_id": customer,
                "predicate": predicate,
                "value": value,
            },
        )

    async def listing(self, reference: str, **fields: Any) -> str:
        body = {
            "reference": reference,
            "title": "S+3 lumineux",
            "deal": "rent",
            "kind": "apartment",
            "status": "available",
            "price": "1800",
            "city": "Tunis",
            "area": "La Marsa",
            "rooms": 3,
            **fields,
        }
        return str((await self.post("/properties", body))["id"])

    async def customer_writes(self, body: str) -> None:
        payload = text_message(
            self.number,
            wa_id="21622" + "".join(random.choices("0123456789", k=6)),
            wamid=f"wamid.in.{uuid.uuid4().hex}",
            body=body,
            timestamp=int(time.time()),
        )
        raw, headers = signed(payload, SECRET)
        response = await self.client.post(
            "/webhooks/whatsapp", content=raw, headers=headers
        )
        assert response.status_code == 200, response.text

    def sent(self) -> list[dict[str, Any]]:
        return [s for s in FAKE.sent if s["phone_number_id"] == self.number]


async def _agency(client: AsyncClient, user: str) -> Agency:
    created = await client.post("/agencies", json={"name": "Agence Auto"})
    assert created.status_code == 201, created.text
    agency_id = str(created.json()["id"])
    number = "".join(random.choices("0123456789", k=15))
    connected = await client.post(
        "/channels/whatsapp",
        headers={"X-Agency-Id": agency_id},
        json={
            "phone_number_id": number,
            "waba_id": "102290129340398",
            "display_phone": "+216 71 000 000",
            "access_token": "EAAG" + "x" * 40,
        },
    )
    assert connected.status_code == 201, connected.text
    return Agency(client, user, agency_id, number)


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


def _run(agency: Agency, now: datetime, payload: dict[str, Any] | None = None) -> Any:
    from dar_api.modules.automation.jobs import JobRun

    return JobRun(agency.id, uuid.uuid4(), payload or {}, now, FAKE, None)


async def _rows(agency: Agency, model: Any, *where: Any) -> list[Any]:
    from dar_api.core.tenancy import scoped_session

    async with scoped_session(user_id=agency.user, agency_id=agency.id) as s:
        found = await s.scalars(
            select(model).where(model.agency_id == agency.id, *where)
        )
        return list(found)


async def _notes(agency: Agency, kind: str) -> list[Any]:
    from dar_api.modules.automation.models import Notification

    return await _rows(agency, Notification, Notification.kind == kind)


def _templates(agency: Agency) -> list[str]:
    return [s["template"]["name"] for s in agency.sent() if "template" in s]


async def _claim_mine(agency: Agency, want: int) -> list[Any]:
    """Claims until this agency's due jobs are in hand; another test's leftovers may come first."""
    from dar_api.modules.automation.jobs import claim

    mine: list[Any] = []
    for _ in range(20):
        mine += [c for c in await claim(10) if c.agency_id == agency.id]
        if len(mine) >= want:
            break
    return mine


async def test_a_job_is_queued_once_claimed_once_retried_then_failed() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.automation.jobs import (
        MAX_ATTEMPTS,
        JobRun,
        claim,
        enqueue,
        run_job,
    )
    from dar_api.modules.automation.models import Job, JobKind, JobStatus

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
    async with scoped_session(user_id=user, agency_id=agency.id) as s:
        for key in ("one", "one", "two"):
            await enqueue(s, agency.id, JobKind.STALE_LISTINGS, key, run_at=LONG_AGO)
    assert len(await _rows(agency, Job)) == 2

    # Two workers claiming at once never share a job.
    first, second = await asyncio.gather(claim(10), claim(10))
    assert not {c.job_id for c in first} & {c.job_id for c in second}
    mine = [c for c in first + second if c.agency_id == agency.id]
    mine += await _claim_mine(agency, 2 - len(mine))
    assert len(mine) == 2

    ran: list[JobRun] = []

    async def boom(run: JobRun) -> None:
        ran.append(run)
        raise RuntimeError("boom")

    failing, fine = mine
    handlers = {JobKind.STALE_LISTINGS: boom}
    status = await run_job(failing, handlers, transport=FAKE, models=None)
    assert status is JobStatus.PENDING
    [job] = await _rows(agency, Job, Job.id == failing.job_id)
    assert (job.attempts, job.last_error) == (1, "RuntimeError: boom")
    assert job.run_at > datetime.now(UTC)
    # Already settled: running it again changes nothing.
    assert await run_job(failing, handlers, transport=FAKE, models=None) is None

    async with scoped_session(user_id=user, agency_id=agency.id) as s:
        await s.execute(
            update(Job)
            .where(Job.agency_id == agency.id, Job.id == failing.job_id)
            .values(run_at=LONG_AGO, attempts=MAX_ATTEMPTS - 1)
        )
    [again] = await _claim_mine(agency, 1)
    assert await run_job(again, handlers, transport=FAKE, models=None) is (
        JobStatus.FAILED
    )

    async def ok(run: JobRun) -> None:
        ran.append(run)

    assert await run_job(
        fine, {JobKind.STALE_LISTINGS: ok}, transport=FAKE, models=None
    ) is (JobStatus.DONE)
    assert len(ran) == 3


async def test_a_switched_off_workflow_is_settled_without_running() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.automation.jobs import JobRun, enqueue, run_job, schedule
    from dar_api.modules.automation.models import Job, JobKind, JobStatus

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        response = await client.patch(
            "/settings",
            json={"auto_stale_listings": False, "stale_listing_days": 45},
            headers=agency.headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["renewal_lead_days"] == 60
    # The scheduler enqueues every recurring job but the one switched off, once per period.
    await schedule(agency.id, datetime.now(UTC))
    await schedule(agency.id, datetime.now(UTC))
    kinds = sorted(j.kind for j in await _rows(agency, Job))
    assert JobKind.STALE_LISTINGS not in kinds and len(kinds) == len(set(kinds)) == 9
    assert {JobKind.RETENTION, JobKind.PORTAL_SYNC, JobKind.CONTENT_CALENDAR} <= set(
        kinds
    )

    async with scoped_session(user_id=user, agency_id=agency.id) as s:
        await enqueue(s, agency.id, JobKind.STALE_LISTINGS, "off", run_at=LONG_AGO)
    ran: list[JobRun] = []

    async def record(run: JobRun) -> None:
        ran.append(run)

    [claimed] = [
        c
        for c in await _claim_mine(agency, 1)
        if c.job_id
        in {j.id for j in await _rows(agency, Job, Job.kind == JobKind.STALE_LISTINGS)}
    ]
    status = await run_job(
        claimed, {JobKind.STALE_LISTINGS: record}, transport=FAKE, models=None
    )
    assert status is JobStatus.DONE and ran == []


async def test_rent_is_reminded_before_and_chased_after_once_per_stage() -> None:
    from dar_api.modules.automation.rent import rent_reminders

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        tenant = await agency.customer("M. Locataire")
        prop = await agency.listing(
            "R-1", status="draft", owner_id=await agency.customer("Mme Owner")
        )
        lease = await agency.post(
            "/leases",
            {
                "property_id": prop,
                "tenant_id": tenant,
                "starts_on": "2027-02-01",
                "ends_on": "2028-01-31",
                "monthly_rent": "1500.000",
                "deposit": "3000.000",
                "payment_day": 1,
            },
        )
        await agency.post(f"/leases/{lease['id']}/activate")

    await rent_reminders(_run(agency, datetime(2027, 1, 26, 10, tzinfo=UTC)))
    assert _templates(agency) == ["rent_reminder"]
    assert await _notes(agency, "rent_overdue") == []

    late = _run(agency, datetime(2027, 2, 4, 10, tzinfo=UTC))
    await rent_reminders(late)
    await rent_reminders(late)
    assert _templates(agency) == ["rent_reminder", "rent_overdue"]
    [alert] = await _notes(agency, "rent_overdue")
    assert "3 days late" in alert.body and alert.link == f"/leases/{lease['id']}"


async def test_tomorrows_viewing_is_reminded_and_unconfirmed_ones_flagged() -> None:
    from dar_api.modules.automation.viewings import (
        unconfirmed_viewings,
        viewing_reminders,
    )

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        customer = await agency.customer("Mme Visite")
        prop = await agency.listing("V-1")
        viewing = await agency.post(
            "/viewings",
            {
                "property_id": prop,
                "customer_id": customer,
                "agent_id": user,
                "starts_at": "2027-01-04T10:00:00+01:00",
                "ends_at": "2027-01-04T11:00:00+01:00",
            },
        )

    day_before = _run(agency, datetime(2027, 1, 3, 10, tzinfo=UTC))
    await viewing_reminders(day_before)
    await viewing_reminders(day_before)
    assert _templates(agency) == ["viewing_confirm"]

    await unconfirmed_viewings(_run(agency, datetime(2027, 1, 4, 1, tzinfo=UTC)))
    [flag] = await _notes(agency, "viewing_unconfirmed")
    assert (flag.user_id, flag.link) == (user, f"/viewings/{viewing['id']}")


async def test_a_leaving_tenant_frees_the_property_and_drafts_its_listing() -> None:
    from dar_api.modules.automation.models import Job, JobKind
    from dar_api.modules.automation.renewals import lease_renewals
    from dar_api.modules.properties.models import Property
    from dar_api.modules.rentals.models import Lease

    today = datetime.now(UTC).date()
    ends = today + timedelta(days=30)
    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        tenant = await agency.customer("M. Sortant")
        prop = await agency.listing(
            "L-1", status="draft", owner_id=await agency.customer("Mme Owner")
        )
        lease = await agency.post(
            "/leases",
            {
                "property_id": prop,
                "tenant_id": tenant,
                "starts_on": (ends - timedelta(days=364)).isoformat(),
                "ends_on": ends.isoformat(),
                "monthly_rent": "1800.000",
                "deposit": "3600.000",
                "payment_day": 1,
            },
        )
        await agency.post(f"/leases/{lease['id']}/activate")

        await lease_renewals(_run(agency, datetime.now(UTC)))
        assert _templates(agency) == ["renewal_question"]
        assert [n.key for n in await _notes(agency, "renewal")] == [
            f"renewal:{lease['id']}:task"
        ]
        # The tenant says they are leaving; the agent records it as a fact.
        await agency.fact(tenant, "renewal_intent", "leaving")

    await lease_renewals(_run(agency, datetime.now(UTC)))
    await lease_renewals(_run(agency, datetime.now(UTC)))
    [saved] = await _rows(agency, Lease)
    assert (saved.status, saved.renewal_answer, saved.notice_on) == (
        "ending",
        "leaving",
        datetime.now(UTC).date(),
    )
    [place] = await _rows(agency, Property)
    assert place.available_on == ends + timedelta(days=1)
    [draft] = await _notes(agency, "availability_draft")
    assert "Disponible à partir du" in draft.body and "Réf. L-1" in draft.body
    offers = await _rows(agency, Job, Job.kind == JobKind.LEAD_RECOVERY)
    assert [j.payload["reason"] for j in offers] == ["upcoming"]
    assert _templates(agency) == ["renewal_question"]


async def test_a_freed_listing_is_offered_only_to_consenting_fitting_leads() -> None:
    from dar_api.modules.agent.models import Approval
    from dar_api.modules.automation.leads import lead_recovery
    from dar_api.modules.automation.models import Job, JobKind

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        fits = await agency.customer("Mme Marsa", consent=True)
        no_consent = await agency.customer("M. Silencieux")
        too_dear = await agency.customer("M. Petit Budget", consent=True)
        for customer, budget in ((fits, 2000), (no_consent, 2000), (too_dear, 1000)):
            await agency.fact(customer, "budget_max", budget)
            await agency.fact(customer, "wants_area", "marsa")
        await agency.listing("F-1")
        [job] = await _rows(agency, Job, Job.kind == JobKind.LEAD_RECOVERY)
        assert job.payload["reason"] == "available"

        run = _run(agency, datetime.now(UTC), job.payload)
        await lead_recovery(run)
        await lead_recovery(run)
        [approval] = await _rows(agency, Approval)
        assert "F-1 fits their search" in approval.reason
        assert approval.payload["template"]["name"] == "new_listing"
        [told] = await _notes(agency, "lead_matches")
        assert "Mme Marsa" in told.body and "M. Petit Budget" not in told.body

        # Approved as drafted, outside the window, it goes as the approved template.
        await agency.post(f"/approvals/{approval.id}/decision", {"decision": "approve"})
    assert _templates(agency) == ["new_listing"]


async def test_waiting_customers_and_unvisited_listings_alert_staff() -> None:
    from dar_api.modules.automation.watch import stale_listings, unanswered_enquiries

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        # With no model configured the turn fails, so nobody answers.
        await agency.customer_writes("Bonjour, toujours disponible ?")
        lonely = await agency.listing("S-1")
        visited = await agency.listing("S-2")
        customer = await agency.customer("Mme Curieuse")
        await agency.post(
            "/viewings",
            {
                "property_id": visited,
                "customer_id": customer,
                "agent_id": user,
                "starts_at": "2027-01-04T10:00:00+01:00",
                "ends_at": "2027-01-04T11:00:00+01:00",
            },
        )

    await unanswered_enquiries(_run(agency, datetime.now(UTC) + timedelta(minutes=5)))
    assert await _notes(agency, "unanswered") == []
    later = _run(agency, datetime.now(UTC) + timedelta(minutes=31))
    await unanswered_enquiries(later)
    await unanswered_enquiries(later)
    [waiting] = await _notes(agency, "unanswered")
    assert waiting.link.startswith("/inbox/")

    await stale_listings(_run(agency, datetime.now(UTC) + timedelta(days=31)))
    [cold] = await _notes(agency, "stale_listing")
    assert cold.link == f"/properties/{lonely}"


async def test_a_turn_left_running_by_a_dead_worker_is_finished_once() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.agent.models import Turn, TurnStatus
    from dar_api.modules.automation.recovery import resume
    from tests.test_agent_db import DRAFT, _models

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        await agency.listing("A-102")
        await agency.customer_writes("Bonjour, un S+3 à La Marsa ?")
    async with scoped_session(user_id=user, agency_id=agency.id) as s:
        await s.execute(
            update(Turn)
            .where(Turn.agency_id == agency.id)
            .values(
                status=TurnStatus.RUNNING,
                claimed_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
    run = _run(agency, datetime.now(UTC))
    run = type(run)(**{**run.__dict__, "models": _models()})
    await resume(run)
    await resume(run)
    disclosure = "Vous échangez avec l'assistant IA de Agence Auto."
    sent = [s["text"]["body"] for s in agency.sent() if "text" in s]
    assert sent == [f"{disclosure}\n\n{DRAFT}"]


async def test_notifications_are_listed_and_marked_read_per_member() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.agent.models import AGENT_USER_ID
    from dar_api.modules.automation.models import NotificationKind
    from dar_api.modules.automation.notifications import notify

    user = _user()
    async with _client(user) as client:
        agency = await _agency(client, user)
        async with scoped_session(user_id=user, agency_id=agency.id) as s:
            for key, owner in (
                ("team", None),
                ("mine", user),
                ("theirs", AGENT_USER_ID),
            ):
                for _ in range(2):
                    await notify(
                        s,
                        agency.id,
                        kind=NotificationKind.STALE_LISTING,
                        title=key,
                        body="b",
                        key=key,
                        user_id=owner,
                    )
        listed = await agency.get("/notifications")
        assert sorted(n["title"] for n in listed) == ["mine", "team"]
        await agency.post(f"/notifications/{listed[0]['id']}/read")
        assert len(await agency.get("/notifications", unread=True)) == 1
        assert await agency.post("/notifications/read") == {"read": 1}
        assert await agency.get("/notifications", unread=True) == []


async def test_no_job_or_notification_crosses_agencies() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.automation.jobs import enqueue
    from dar_api.modules.automation.models import (
        Job,
        JobKind,
        Notification,
        NotificationKind,
    )
    from dar_api.modules.automation.notifications import notify

    owner, stranger = _user(), _user()
    async with _client(owner) as a, _client(stranger) as b:
        mine = await _agency(a, owner)
        theirs = await _agency(b, stranger)
        async with scoped_session(user_id=owner, agency_id=mine.id) as s:
            await enqueue(s, mine.id, JobKind.UNANSWERED, "x", run_at=LONG_AGO)
            await notify(
                s,
                mine.id,
                kind=NotificationKind.UNANSWERED,
                title="secret",
                body="b",
                key="x",
            )
            note = await s.scalar(
                select(Notification.id).where(Notification.agency_id == mine.id)
            )
        assert await theirs.get("/notifications") == []
        peek = await b.post(f"/notifications/{note}/read", headers=theirs.headers)
        assert peek.status_code == 404
        borrowed = await b.get("/notifications", headers=mine.headers)
        assert borrowed.status_code == 404  # not a member of that agency

    for model in (Job, Notification):
        # The other agency's scope, and no scope at all, see none of these rows.
        async with scoped_session(user_id=stranger, agency_id=theirs.id) as s:
            assert (
                await s.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.agency_id == mine.id)
                )
                == 0
            )
        async with scoped_session(user_id=owner, agency_id=None) as s:
            assert await s.scalar(select(func.count()).select_from(model)) == 0
