"""Agencies never see each other's rows. Needs a migrated database: set RUN_DB_TESTS=1."""

import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app

    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


async def _agency(client: AsyncClient) -> str:
    response = await client.post("/agencies", json={"name": "Agence Test"})
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


PROPERTY = {
    "reference": "A-1",
    "title": "S+2 lumineux",
    "deal": "rent",
    "kind": "apartment",
    "price": "1200.000",
    "city": "Tunis",
    "rooms": 3,
}


async def test_an_agency_sees_only_its_own_properties() -> None:
    a_user, b_user = f"a{uuid.uuid4().hex[:12]}", f"b{uuid.uuid4().hex[:12]}"
    async with _client(a_user) as a, _client(b_user) as b:
        agency_a, agency_b = await _agency(a), await _agency(b)
        created = await a.post(
            "/properties", json=PROPERTY, headers={"X-Agency-Id": agency_a}
        )
        assert created.status_code == 201, created.text
        prop_id = created.json()["id"]

        own = await b.get("/properties", headers={"X-Agency-Id": agency_b})
        assert own.json() == []
        # B naming A's agency is a stranger, and A's property is invisible from B's agency.
        assert (
            await b.get("/properties", headers={"X-Agency-Id": agency_a})
        ).status_code == 404
        hidden = await b.get(
            f"/properties/{prop_id}", headers={"X-Agency-Id": agency_b}
        )
        assert hidden.status_code == 404


async def test_row_security_holds_even_when_a_query_forgets_the_agency() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.properties.models import Property

    a_user, b_user = f"a{uuid.uuid4().hex[:12]}", f"b{uuid.uuid4().hex[:12]}"
    async with _client(a_user) as a, _client(b_user) as b:
        agency_a, agency_b = await _agency(a), await _agency(b)
        await a.post("/properties", json=PROPERTY, headers={"X-Agency-Id": agency_a})
    async with scoped_session(user_id=b_user, agency_id=uuid.UUID(agency_b)) as session:
        # No agency filter on purpose: Postgres must still return nothing of A's.
        rows = (await session.scalars(select(Property))).all()
    assert all(str(p.agency_id) == agency_b for p in rows)
    assert rows == []


async def test_a_member_lists_their_agencies_and_the_audit_records_the_creation() -> (
    None
):
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.audit.models import AuditEntry

    user = f"u{uuid.uuid4().hex[:12]}"
    async with _client(user) as client:
        agency = await _agency(client)
        mine = await client.get("/me/agencies")
    assert [a["id"] for a in mine.json()] == [agency]
    assert mine.json()[0]["role"] == "owner"
    async with scoped_session(user_id=user, agency_id=uuid.UUID(agency)) as session:
        actions = (await session.scalars(select(AuditEntry.action))).all()
    assert actions == ["agency.created"]


async def test_a_duplicate_reference_is_a_conflict_not_an_error() -> None:
    user = f"u{uuid.uuid4().hex[:12]}"
    async with _client(user) as client:
        agency = await _agency(client)
        headers = {"X-Agency-Id": agency}
        assert (
            await client.post("/properties", json=PROPERTY, headers=headers)
        ).status_code == 201
        again = await client.post("/properties", json=PROPERTY, headers=headers)
    assert again.status_code == 409
