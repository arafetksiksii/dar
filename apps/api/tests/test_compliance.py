"""The compliance rules that need no database: STOP, the consent ledger, disclosure, erasure and
retention plans, list matching."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from dar_api.modules.compliance.consent import marketing_consent_since
from dar_api.modules.compliance.disclosure import DEFAULTS, disclosure_line
from dar_api.modules.compliance.erasure import Holdings, plan_erasure
from dar_api.modules.compliance.models import ConsentAction, ConsentPurpose
from dar_api.modules.compliance.retention import past_retention
from dar_api.modules.compliance.screening import FAKE_LIST, matches
from dar_api.modules.compliance.stop import is_stop
from dar_api.modules.customers.models import Language, Script

NOW = datetime(2027, 1, 4, 10, tzinfo=UTC)
GRANTED, WITHDRAWN = ConsentAction.GRANTED, ConsentAction.WITHDRAWN
MARKETING, SERVICE = ConsentPurpose.MARKETING, ConsentPurpose.SERVICE


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop",
        "Stop!",
        "stooop",
        "STOP svp",
        "please unsubscribe",
        "Arrêt",
        "ARRET",
        "arrête merci",
        "me désabonner",
        "وقف",
        "توقّف",
        "إيقاف",
        "ستوب",
        "يزي",
        "wa9ef",
        "W9EF",
        "yezzi brabi",
        "7bes",
        "stop stop",
    ],
)
def test_an_opt_out_in_any_language_is_recognised(text: str) -> None:
    assert is_stop(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Salam",
        "stop by tomorrow",
        "on arrête la visite de lundi, je préfère mardi",
        "Je cherche un S+3 à La Marsa",
        "Arrêt de bus le plus proche ?",
        "3andi budget 300 alf",
    ],
)
def test_a_message_that_says_more_is_not_an_opt_out(text: str) -> None:
    assert not is_stop(text)


def test_marketing_consent_follows_the_latest_marketing_event() -> None:
    day = timedelta(days=1)
    granted = [(MARKETING, GRANTED, NOW - 2 * day)]
    assert marketing_consent_since(granted) == NOW - 2 * day
    withdrawn = [*granted, (MARKETING, WITHDRAWN, NOW - day)]
    assert marketing_consent_since(withdrawn) is None
    regranted = [*withdrawn, (MARKETING, GRANTED, NOW)]
    assert marketing_consent_since(regranted) == NOW


def test_service_consent_never_counts_as_marketing() -> None:
    assert marketing_consent_since([(SERVICE, GRANTED, NOW)]) is None
    events = [(MARKETING, GRANTED, NOW - timedelta(days=1)), (SERVICE, WITHDRAWN, NOW)]
    assert marketing_consent_since(events) == NOW - timedelta(days=1)


def test_disclosure_speaks_the_customers_language_and_script() -> None:
    line = disclosure_line({}, Language.TN_DERJA, Script.LATIN, "Dar Immo")
    assert line == DEFAULTS["tn_derja_latin"].replace("{agency}", "Dar Immo")
    arabic = disclosure_line({}, Language.TN_DERJA, Script.ARABIC, "Dar Immo")
    assert "متاع Dar Immo" in arabic
    assert "AI assistant" in disclosure_line({}, Language.EN, None, "Dar Immo")
    # An unknown language falls back to French, the agencies' working language.
    assert "assistant IA" in disclosure_line({}, None, None, "Dar Immo")


def test_an_agencys_own_disclosure_wins_and_may_hold_braces() -> None:
    own = {"fr": "{agency} {réponse automatique}"}
    assert (
        disclosure_line(own, Language.FR, None, "Dar Immo")
        == "Dar Immo {réponse automatique}"
    )


def test_erasure_deletes_memory_redacts_messages_and_keeps_legal_rows() -> None:
    plan = plan_erasure(
        Holdings(
            memory_facts=3,
            memory_documents=1,
            memory_chunks=5,
            messages=9,
            kyc_records=1,
            payments=2,
        )
    )
    assert plan.delete == {"memory_facts": 3, "memory_chunks": 5, "memory_documents": 1}
    assert plan.redact == {"messages": 9}
    assert set(plan.keep) == {"kyc_records", "payments"}
    assert "10 years" in plan.keep["kyc_records"]


def test_erasure_keeps_nothing_it_does_not_hold() -> None:
    plan = plan_erasure(Holdings(messages=2))
    assert plan.keep == {}
    # Chunks go before documents: a chunk is found through its document.
    assert list(plan.delete) == ["memory_facts", "memory_chunks", "memory_documents"]


def test_only_leads_past_the_period_are_due() -> None:
    old, recent, edge = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    leads = [
        (old, NOW - timedelta(days=731)),
        (recent, NOW - timedelta(days=10)),
        (edge, NOW - timedelta(days=730)),
    ]
    assert past_retention(leads, 730, NOW) == [old]


def test_list_matching_folds_case_and_accents() -> None:
    listed = next(iter(FAKE_LIST))
    found = matches(["Sami Ben Ali", listed.upper()], FAKE_LIST)
    assert found == [{"name": listed.upper(), "list": FAKE_LIST[listed]}]
    assert matches(["societe fictive ecran sarl"], FAKE_LIST)
    assert not matches(["Sami Ben Ali"], FAKE_LIST)
