"""Viewings, leases, payments, sales and statements against Postgres. Set RUN_DB_TESTS=1."""

import os
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, update

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

# A Monday, inside the default working hours (09:00 to 18:00, Tunis).
MONDAY = "2027-01-04"


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


async def _post(
    client: AsyncClient, url: str, body: dict[str, Any], h: dict[str, str]
) -> Any:
    response = await client.post(url, json=body, headers=h)
    assert response.status_code in (200, 201), response.text
    return response.json()


async def _agency(client: AsyncClient) -> dict[str, str]:
    response = await client.post("/agencies", json={"name": "Agence Test"})
    assert response.status_code == 201, response.text
    return {"X-Agency-Id": str(response.json()["id"])}


async def _setup(client: AsyncClient) -> tuple[dict[str, str], str, str, str]:
    """An agency with an owner, a customer and the owner's flat."""
    h = await _agency(client)
    owner = await _post(client, "/customers", {"full_name": "Mme Owner"}, h)
    customer = await _post(client, "/customers", {"full_name": "M. Client"}, h)
    prop = await _post(
        client,
        "/properties",
        {
            "reference": "A-1",
            "title": "S+2 Lac 2",
            "deal": "rent",
            "kind": "apartment",
            "price": "1500.000",
            "city": "Tunis",
            "owner_id": owner["id"],
            "features": ["lift"],
        },
        h,
    )
    return h, owner["id"], customer["id"], prop["id"]


def _slot(start: str, end: str, day: str = MONDAY) -> dict[str, str]:
    return {"starts_at": f"{day}T{start}:00+01:00", "ends_at": f"{day}T{end}:00+01:00"}


async def test_an_agent_cannot_be_double_booked_and_feedback_reaches_memory() -> None:
    user = _user()
    async with _client(user) as c:
        h, _, customer, prop = await _setup(c)
        base = {"property_id": prop, "customer_id": customer, "agent_id": user}
        first = await _post(c, "/viewings", {**base, **_slot("10:00", "11:00")}, h)
        clash = await c.post(
            "/viewings", json={**base, **_slot("10:30", "11:30")}, headers=h
        )
        assert clash.status_code == 409, clash.text
        # Back to back is fine: ranges are half-open.
        await _post(c, "/viewings", {**base, **_slot("11:00", "11:30")}, h)
        evening = await c.post(
            "/viewings", json={**base, **_slot("20:00", "21:00")}, headers=h
        )
        assert evening.status_code == 422
        await _post(
            c,
            "/viewings",
            {**base, **_slot("20:00", "21:00"), "outside_hours": True},
            h,
        )

        slots = (
            await c.get(
                "/viewings/slots",
                params={"agent_id": user, "day": MONDAY, "minutes": 60},
                headers=h,
            )
        ).json()
        assert f"{MONDAY}T09:00:00+01:00" in slots
        assert f"{MONDAY}T10:00:00+01:00" not in slots

        # Cancelling frees the slot for someone else.
        await _post(c, f"/viewings/{first['id']}/cancel", {}, h)
        again = await _post(c, "/viewings", {**base, **_slot("10:00", "11:00")}, h)
        done = await _post(
            c,
            f"/viewings/{again['id']}/feedback",
            {
                "outcome": "not_interested",
                "feedback": "No parking",
                "rejected_features": ["parking"],
            },
            h,
        )
        assert (done["status"], done["outcome"]) == ("done", "not_interested")
        listed = (
            await c.get(
                "/viewings", params={"day": MONDAY, "status": "done"}, headers=h
            )
        ).json()
        assert [v["id"] for v in listed] == [again["id"]]

        facts = (
            await c.get(
                "/memory/facts",
                params={"subject_kind": "customer", "subject_id": customer},
                headers=h,
            )
        ).json()
        values = {f["predicate"]: f["value"] for f in facts}
        assert values == {
            "rejected_properties": ["A-1"],
            "rejects_features": ["parking"],
        }
        assert {f["source_kind"] for f in facts} == {"viewing"}
        on_property = (
            await c.get(
                "/memory/facts",
                params={"subject_kind": "property", "subject_id": prop},
                headers=h,
            )
        ).json()
        assert on_property[0]["value"]["feedback"] == "No parking"


async def test_a_lease_writes_its_schedule_and_money_rules_hold() -> None:
    user = _user()
    async with _client(user) as c:
        h, owner, tenant, prop = await _setup(c)
        terms = {
            "property_id": prop,
            "tenant_id": tenant,
            "starts_on": "2026-11-15",
            "ends_on": "2027-11-14",
            "monthly_rent": "1500.000",
            "deposit": "3000.000",
            "payment_day": 5,
        }
        lease = await _post(c, "/leases", terms, h)
        assert (lease["owner_id"], lease["status"]) == (owner, "draft")
        await _post(c, f"/leases/{lease['id']}/activate", {}, h)
        assert (await c.get(f"/properties/{prop}", headers=h)).json()[
            "status"
        ] == "rented"

        schedule = (await c.get(f"/leases/{lease['id']}/schedule", headers=h)).json()
        assert len(schedule) == 13
        assert (schedule[0]["amount"], schedule[0]["due_on"]) == (
            "800.000",
            "2026-11-15",
        )
        assert schedule[0]["overdue"] is True

        second = await _post(
            c,
            "/leases",
            {**terms, "starts_on": "2027-06-01", "ends_on": "2028-05-31"},
            h,
        )
        overlap = await c.post(f"/leases/{second['id']}/activate", headers=h)
        assert overlap.status_code == 409, overlap.text

        cash = {
            "purpose": "deposit",
            "amount": "6000.000",
            "method": "cash",
            "paid_at": "2026-11-15T10:00:00+01:00",
            "lease_id": lease["id"],
        }
        refused = await c.post("/payments", json=cash, headers=h)
        assert refused.status_code == 422
        flagged = await _post(
            c,
            "/payments",
            {**cash, "payer_name": "M. Client", "payer_document": "09123456"},
            h,
        )
        assert flagged["cash_over_limit"] is True
        await _post(
            c,
            "/payments",
            {
                "purpose": "deposit_return",
                "amount": "3000.000",
                "method": "transfer",
                "paid_at": "2026-11-16T10:00:00+01:00",
                "lease_id": lease["id"],
            },
            h,
        )
        assert (await c.get(f"/leases/{lease['id']}", headers=h)).json()[
            "deposit_held"
        ] == "3000.000"

        overdue = (await c.get("/alerts/overdue-rent", headers=h)).json()
        assert schedule[0]["id"] in [o["rent_due_id"] for o in overdue]
        await _post(
            c,
            "/payments",
            {
                "purpose": "rent",
                "amount": "800.000",
                "method": "cheque",
                "paid_at": "2026-11-20T10:00:00+01:00",
                "rent_due_id": schedule[0]["id"],
                "reference": "CHQ 4411",
            },
            h,
        )
        overdue = (await c.get("/alerts/overdue-rent", headers=h)).json()
        assert schedule[0]["id"] not in [o["rent_due_id"] for o in overdue]
        ending = (
            await c.get("/alerts/leases-ending", params={"days": 365}, headers=h)
        ).json()
        assert [x["id"] for x in ending] == [lease["id"]]


async def test_a_sale_takes_the_agency_rates_and_a_statement_is_frozen() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.finance.models import Sale

    user = _user()
    async with _client(user) as c:
        h, owner, buyer, prop = await _setup(c)
        sale = await _post(
            c,
            "/sales",
            {"property_id": prop, "buyer_id": buyer, "agreed_price": "400000.000"},
            h,
        )
        assert sorted((f["payer"], f["amount"]) for f in sale["fees"]) == [
            ("buyer", "8000.000"),
            ("seller", "12000.000"),
        ]
        changed = await c.patch(
            "/settings", json={"seller_fee_rate": "2.500"}, headers=h
        )
        assert changed.status_code == 200, changed.text
        repriced = (
            await c.patch(
                f"/sales/{sale['id']}", json={"agreed_price": "380000.000"}, headers=h
            )
        ).json()
        assert {f["amount"] for f in repriced["fees"]} == {"11400.000", "7600.000"}
        moved = await _post(c, f"/sales/{sale['id']}/stage", {"stage": "promise"}, h)
        assert moved["stage"] == "promise"
        assert (await c.get(f"/properties/{prop}", headers=h)).json()[
            "status"
        ] == "reserved"

    async with scoped_session(
        user_id=user, agency_id=uuid.UUID(h["X-Agency-Id"])
    ) as session:
        await session.execute(
            update(Sale)
            .where(Sale.id == uuid.UUID(sale["id"]))
            .values(stage_changed_at=datetime.now(UTC) - timedelta(days=40))
        )

    async with _client(user) as c:
        stuck = (
            await c.get("/alerts/stuck-deals", params={"days": 30}, headers=h)
        ).json()
        assert [s["id"] for s in stuck] == [sale["id"]]

        lease = await _post(
            c,
            "/leases",
            {
                "property_id": prop,
                "tenant_id": buyer,
                "starts_on": "2026-11-01",
                "ends_on": "2027-10-31",
                "monthly_rent": "1000.000",
                "payment_day": 1,
                "management_fee_rate": "10",
            },
            h,
        )
        await _post(c, f"/leases/{lease['id']}/activate", {}, h)
        due = (await c.get(f"/leases/{lease['id']}/schedule", headers=h)).json()[0]
        paid = {"purpose": "rent", "method": "transfer", "rent_due_id": due["id"]}
        await _post(
            c,
            "/payments",
            {**paid, "amount": "1000.000", "paid_at": "2026-11-03T09:00:00+01:00"},
            h,
        )
        await _post(
            c,
            "/expenses",
            {
                "category": "repairs",
                "amount": "120.000",
                "spent_on": "2026-11-10",
                "method": "cash",
                "property_id": prop,
                "charged_to_owner": True,
            },
            h,
        )
        await _post(
            c,
            "/expenses",
            {
                "category": "advertising",
                "amount": "50.000",
                "spent_on": "2026-11-11",
                "method": "transfer",
            },
            h,
        )

        request = {"owner_id": owner, "month": "2026-11"}
        statement = await _post(c, "/owner-statements", request, h)
        assert statement["net_due"] == "780.000"  # 1000 - 100 - 120
        assert statement["figures"]["totals"]["management_fee"] == "100.000"
        again = await c.post("/owner-statements", json=request, headers=h)
        assert again.status_code == 409
        this_month = date.today().strftime("%Y-%m")
        early = await c.post(
            "/owner-statements", json={**request, "month": this_month}, headers=h
        )
        assert early.status_code == 409

        report = (
            await c.get(
                "/reports/revenue", params={"year": 2026, "month": 11}, headers=h
            )
        ).json()
        assert report["income_by_kind"] == {"management": "100.000"}
        assert report["expenses_by_category"] == {"advertising": "50.000"}


async def test_no_operations_record_crosses_agencies() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.finance.models import Expense, Fee, OwnerStatement, Sale
    from dar_api.modules.rentals.models import Lease, Payment, RentDue
    from dar_api.modules.settings.models import AgencySettings
    from dar_api.modules.viewings.models import Viewing

    a_user, b_user = _user(), _user()
    async with _client(a_user) as a, _client(b_user) as b:
        ha, _, customer, prop = await _setup(a)
        hb, _, b_customer, _ = await _setup(b)
        await _post(
            a,
            "/viewings",
            {
                "property_id": prop,
                "customer_id": customer,
                "agent_id": a_user,
                **_slot("10:00", "11:00"),
            },
            ha,
        )
        lease = await _post(
            a,
            "/leases",
            {
                "property_id": prop,
                "tenant_id": customer,
                "starts_on": "2027-01-01",
                "ends_on": "2027-12-31",
                "monthly_rent": "900",
            },
            ha,
        )
        await _post(
            a,
            "/sales",
            {"property_id": prop, "buyer_id": customer, "agreed_price": "250000"},
            ha,
        )

        # B's lists are empty, A's ids are missing from B's agency, and B cannot point at them.
        for url in ("/viewings", "/leases", "/sales", "/payments", "/owner-statements"):
            assert (await b.get(url, headers=hb)).json() == [], url
        assert (await b.get(f"/leases/{lease['id']}", headers=hb)).status_code == 404
        borrowed = await b.post(
            "/viewings",
            json={
                "property_id": prop,
                "customer_id": b_customer,
                "agent_id": b_user,
                **_slot("10:00", "11:00"),
            },
            headers=hb,
        )
        assert borrowed.status_code == 404
        stranger = await b.post(
            "/viewings",
            json={
                "property_id": prop,
                "customer_id": customer,
                "agent_id": a_user,
                **_slot("12:00", "13:00"),
            },
            headers=ha,
        )
        assert stranger.status_code == 404  # B is not a member of A

    async with scoped_session(
        user_id=b_user, agency_id=uuid.UUID(hb["X-Agency-Id"])
    ) as session:
        # No agency filter on purpose: row-level security must hide every one of A's rows.
        for model in (
            Viewing,
            Lease,
            RentDue,
            Payment,
            Sale,
            Fee,
            Expense,
            OwnerStatement,
            AgencySettings,
        ):
            rows = (await session.scalars(select(model))).all()
            assert all(str(r.agency_id) == hb["X-Agency-Id"] for r in rows), model
