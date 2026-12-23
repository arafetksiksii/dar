"""Memory against Postgres: versions, bi-temporal writes, hybrid search and agency isolation.

Needs a migrated database with pgvector: set RUN_DB_TESTS=1.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_DB_TESTS"), reason="needs a migrated database"
)

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _client(user_id: str) -> AsyncClient:
    from dar_api.main import app
    from dar_api.modules.memory.embeddings import FakeEmbedder
    from dar_api.modules.memory.router import get_embedder

    app.dependency_overrides[get_embedder] = FakeEmbedder
    return AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-User-Id": user_id},
    )


async def _agency(client: AsyncClient) -> dict[str, str]:
    response = await client.post("/agencies", json={"name": "Agence Test"})
    assert response.status_code == 201, response.text
    return {"X-Agency-Id": str(response.json()["id"])}


def _user() -> str:
    return f"u{uuid.uuid4().hex[:12]}"


async def test_documents_keep_every_version_and_revert_adds_one() -> None:
    async with _client(_user()) as client:
        agency = await _agency(client)
        path = "agency/rules.md"
        first = await client.put(
            "/memory/document",
            json={"path": path, "body": "## Money\n- Deposit 2 months"},
            headers=agency,
        )
        assert first.json()["version"] == 1, first.text
        edits = await client.post(
            "/memory/document/edits",
            json={
                "edits": [
                    {
                        "op": "update",
                        "path": path,
                        "old": "Deposit 2 months",
                        "new": "Deposit 3 months",
                    },
                    {"op": "remove", "path": path, "old": "Never written"},
                ]
            },
            headers=agency,
        )
        assert edits.json()["written"][0]["version"] == 2
        assert len(edits.json()["rejected"]) == 1
        reverted = await client.post(
            "/memory/document/revert", json={"path": path, "version": 1}, headers=agency
        )
        assert reverted.json()["version"] == 3
        assert reverted.json()["body"] == first.json()["body"]
        versions = await client.get(
            "/memory/document/versions", params={"path": path}, headers=agency
        )
        assert [v["version"] for v in versions.json()] == [3, 2, 1]
        heads = await client.get(
            "/memory/documents", params={"prefix": "agency/"}, headers=agency
        )
        assert [(d["path"], d["version"]) for d in heads.json()] == [(path, 3)]


async def test_a_new_fact_closes_the_old_one_and_staff_corrections_hold() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.memory.facts import (
        Author,
        Decision,
        Proposal,
        Source,
        Subject,
        record_fact,
    )
    from dar_api.modules.memory.models import AuthorKind, SubjectKind

    user, customer = _user(), uuid.uuid4()
    async with _client(user) as client:
        agency = await _agency(client)
    agency_id = uuid.UUID(agency["X-Agency-Id"])
    subject = Subject(SubjectKind.CUSTOMER, customer)
    agent = Author(AuthorKind.AGENT, None)
    message = Source("message", uuid.uuid4())
    async with scoped_session(user_id=user, agency_id=agency_id) as session:
        for value, at in ((350_000, T0), (400_000, T0 + timedelta(days=2))):
            decision, _ = await record_fact(
                session,
                agency_id,
                subject,
                "budget_max",
                Proposal(value, 0.9, at, pinned=False),
                source=message,
                author=agent,
            )
        assert decision is Decision.SUPERSEDE

    async with _client(user) as client:
        params = {"subject_kind": "customer", "subject_id": str(customer)}
        corrected = await client.post(
            "/memory/facts",
            json={**params, "predicate": "budget_max", "value": 380_000},
            headers=agency,
        )
        assert corrected.json()["decision"] == "supersede", corrected.text
        history = (
            await client.get(
                "/memory/facts", params={**params, "history": "true"}, headers=agency
            )
        ).json()
        current = (
            await client.get("/memory/facts", params=params, headers=agency)
        ).json()
    assert [f["value"] for f in history] == [380_000, 400_000, 350_000]
    assert history[2]["valid_to"] == history[1]["valid_from"]
    assert [(f["value"], f["pinned"]) for f in current] == [(380_000, True)]

    async with scoped_session(user_id=user, agency_id=agency_id) as session:
        decision, _ = await record_fact(
            session,
            agency_id,
            subject,
            "budget_max",
            Proposal(500_000, 0.99, datetime.now(UTC), pinned=False),
            source=message,
            author=agent,
        )
    assert decision is Decision.IGNORE


async def _index(
    user: str, agency_id: uuid.UUID, customer: uuid.UUID, bodies: list[str]
) -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.memory.embeddings import FakeEmbedder
    from dar_api.modules.memory.facts import Source, Subject
    from dar_api.modules.memory.models import SubjectKind
    from dar_api.modules.memory.recall import NewChunk, index_chunks

    async with scoped_session(user_id=user, agency_id=agency_id) as session:
        await index_chunks(
            session,
            agency_id,
            [
                NewChunk(
                    body,
                    T0,
                    Source("message", uuid.uuid4()),
                    Subject(SubjectKind.CUSTOMER, customer),
                )
                for body in bodies
            ],
            FakeEmbedder(),
        )


async def test_hybrid_search_finds_arabizi_spelt_differently_and_filters_by_subject() -> (
    None
):
    user, customer, other = _user(), uuid.uuid4(), uuid.uuid4()
    async with _client(user) as client:
        agency = await _agency(client)
    agency_id = uuid.UUID(agency["X-Agency-Id"])
    await _index(
        user,
        agency_id,
        customer,
        [
            "n7eb chqa s+3 fil marsa, budget 400 alf",
            "el villa fi sokra ghalya barcha",
            "Je préfère un rez-de-chaussée",
        ],
    )
    await _index(user, agency_id, other, ["n7eb chqa s+3 fil marsa zeda"])
    async with _client(user) as client:
        # "nheb" is "n7eb" written without the digit: only the normalised column links them.
        hits = await client.get(
            "/memory/search",
            params={
                "q": "nheb marsa",
                "subject_kind": "customer",
                "subject_id": str(customer),
            },
            headers=agency,
        )
    assert hits.status_code == 200, hits.text
    bodies = [h["body"] for h in hits.json()]
    assert bodies[0] == "n7eb chqa s+3 fil marsa, budget 400 alf"
    assert "n7eb chqa s+3 fil marsa zeda" not in bodies


async def test_no_memory_crosses_agencies_even_without_an_agency_filter() -> None:
    from dar_api.core.tenancy import scoped_session
    from dar_api.modules.memory.models import Chunk, Document, Fact

    a_user, b_user, customer = _user(), _user(), uuid.uuid4()
    async with _client(a_user) as a, _client(b_user) as b:
        agency_a, agency_b = await _agency(a), await _agency(b)
        await a.put(
            "/memory/document",
            json={"path": "agency/style.md", "body": "- Warm"},
            headers=agency_a,
        )
        params = {"subject_kind": "customer", "subject_id": str(customer)}
        await a.post(
            "/memory/facts",
            json={**params, "predicate": "wants_area", "value": "La Marsa"},
            headers=agency_a,
        )
        await _index(
            a_user, uuid.UUID(agency_a["X-Agency-Id"]), customer, ["secret chqa marsa"]
        )

        assert (await b.get("/memory/documents", headers=agency_b)).json() == []
        assert (
            await b.get("/memory/facts", params=params, headers=agency_b)
        ).json() == []
        assert (
            await b.get(
                "/memory/search", params={"q": "secret chqa marsa"}, headers=agency_b
            )
        ).json() == []
        assert (await b.get("/memory/documents", headers=agency_a)).status_code == 404

    async with scoped_session(
        user_id=b_user, agency_id=uuid.UUID(agency_b["X-Agency-Id"])
    ) as session:
        # No agency filter on purpose: row-level security must hide A's rows, the view included.
        assert (await session.scalars(select(Fact))).all() == []
        assert (await session.scalars(select(Document))).all() == []
        assert (await session.scalars(select(Chunk))).all() == []
        assert (
            await session.execute(text("select * from memory_document_heads"))
        ).all() == []
