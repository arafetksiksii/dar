"""The workflows' decisions, without a database: each rule a job acts on, as a pure function."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from uuid import UUID
from zoneinfo import ZoneInfo

from dar_api.modules.automation.jobs import (
    BACKOFF_CAP,
    MAX_ATTEMPTS,
    RECURRING,
    retry_at,
    slot,
    switched_on,
)
from dar_api.modules.automation.leads import (
    Listed,
    Offer,
    match,
    rank,
    recovery_reason,
    same_place,
)
from dar_api.modules.automation.models import JobKind
from dar_api.modules.automation.outreach import (
    Route,
    route,
    template_payload,
    wording,
)
from dar_api.modules.automation.renewals import Step, heard_from, renewal_step
from dar_api.modules.automation.rent import rent_notice
from dar_api.modules.automation.texts import availability_copy, rent_reminder, tnd
from dar_api.modules.automation.viewings import asks_to_confirm, unconfirmed
from dar_api.modules.automation.watch import stale, unanswered
from dar_api.modules.customers.models import Language
from dar_api.modules.properties.models import Deal, PropertyKind, PropertyStatus
from dar_api.modules.rentals.models import RenewalAnswer
from dar_api.modules.settings.models import AgencySettings
from dar_api.modules.viewings.models import ViewingStatus

TUNIS = ZoneInfo("Africa/Tunis")
NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)
A, B, C = (UUID(int=n) for n in (1, 2, 3))


def test_a_failed_job_backs_off_doubling_up_to_a_cap_then_gives_up() -> None:
    waits = [retry_at(n, NOW) for n in range(1, MAX_ATTEMPTS)]
    assert [w - NOW for w in waits if w] == [
        timedelta(seconds=30),
        timedelta(seconds=60),
        timedelta(seconds=120),
        timedelta(seconds=240),
    ]
    assert retry_at(MAX_ATTEMPTS, NOW) is None
    assert retry_at(4, NOW) is not None and retry_at(4, NOW) - NOW <= BACKOFF_CAP  # type: ignore[operator]


def test_every_tick_in_one_period_names_the_same_run() -> None:
    every = RECURRING[JobKind.RESUME]
    first, _ = slot(JobKind.RESUME, every, NOW, TUNIS)
    same, _ = slot(JobKind.RESUME, every, NOW + timedelta(minutes=1), TUNIS)
    later, _ = slot(JobKind.RESUME, every, NOW + timedelta(minutes=6), TUNIS)
    assert first == same != later


def test_daily_work_waits_for_nine_local_and_keeps_its_day() -> None:
    early = datetime(2027, 3, 10, 6, 0, tzinfo=UTC)  # 07:00 in Tunis
    key, run_at = slot(JobKind.RENT_REMINDERS, None, early, TUNIS)
    assert key == "rent_reminders:2027-03-10"
    assert run_at.astimezone(TUNIS).hour == 9
    # Past nine it runs at once, under the same key.
    assert slot(JobKind.RENT_REMINDERS, None, NOW, TUNIS) == (key, NOW)


def test_an_agency_switch_stops_its_workflow_but_never_resuming() -> None:
    off = cast(AgencySettings, SimpleNamespace(auto_rent_reminders=False))
    assert not switched_on(off, JobKind.RENT_REMINDERS)
    assert switched_on(off, JobKind.RESUME)


def test_every_scheduled_job_has_a_handler_and_retention_has_no_switch() -> None:
    from dar_api.worker import HANDLERS

    assert set(RECURRING) <= set(HANDLERS)
    off = cast(AgencySettings, SimpleNamespace())
    assert switched_on(off, JobKind.RETENTION) and switched_on(off, JobKind.PORTAL_SYNC)


def test_rent_sends_only_the_latest_stage_reached() -> None:
    due = date(2027, 3, 5)

    def stage(today: date) -> str | None:
        notice = rent_notice(due, today, 7, [3, 10, 30])
        return notice.stage if notice else None

    assert stage(date(2027, 2, 25)) is None
    assert stage(date(2027, 2, 26)) == "before"
    assert stage(date(2027, 3, 8)) == "late3"
    # A worker down for a week sends one notice, not two.
    assert stage(date(2027, 3, 16)) == "late10"
    assert stage(date(2027, 4, 4)) == "late30"
    # Long after the last stage there is nothing left to send.
    assert stage(date(2027, 4, 20)) is None


def test_only_a_booked_visit_asks_for_confirmation_and_alerts_when_close() -> None:
    soon = NOW + timedelta(hours=5)
    assert asks_to_confirm(ViewingStatus.SCHEDULED)
    assert not asks_to_confirm(ViewingStatus.CONFIRMED)
    assert unconfirmed(ViewingStatus.SCHEDULED, soon, NOW, 12)
    assert not unconfirmed(ViewingStatus.CONFIRMED, soon, NOW, 12)
    assert not unconfirmed(ViewingStatus.SCHEDULED, NOW + timedelta(days=2), NOW, 12)
    assert not unconfirmed(ViewingStatus.SCHEDULED, NOW - timedelta(hours=1), NOW, 12)


def test_renewal_asks_once_in_time_then_follows_the_answer() -> None:
    ends = date(2027, 6, 30)

    def step(today: date, asked: date | None = None, **kw: Any) -> Step:
        return renewal_step(
            today=today,
            ends_on=ends,
            lead_days=60,
            asked_on=asked,
            answer=kw.get("answer"),
            heard=kw.get("heard"),
        )

    assert step(date(2027, 4, 30)) is Step.WAIT
    assert step(date(2027, 5, 1)) is Step.ASK
    asked = date(2027, 5, 1)
    assert step(date(2027, 5, 3), asked) is Step.WAIT
    assert step(date(2027, 5, 8), asked) is Step.SILENT
    assert step(date(2027, 5, 3), asked, heard=RenewalAnswer.LEAVING) is Step.LEAVING
    assert (
        step(date(2027, 5, 3), asked, answer=RenewalAnswer.RENEW, heard=None)
        is Step.WAIT
    )


def test_only_an_answer_after_the_question_counts() -> None:
    asked = NOW
    assert (
        heard_from("Leaving", NOW + timedelta(hours=1), asked) is RenewalAnswer.LEAVING
    )
    assert heard_from("leaving", NOW - timedelta(days=30), asked) is None
    assert heard_from("maybe later", NOW + timedelta(hours=1), asked) is None
    assert heard_from("renew", NOW, None) is None


def test_a_listing_is_offered_when_it_frees_up_or_gets_cheaper() -> None:
    free = Listed(PropertyStatus.AVAILABLE, Decimal(1800))
    assert recovery_reason(None, free) == "available"
    assert recovery_reason(Listed(PropertyStatus.RENTED, Decimal(1800)), free) == (
        "available"
    )
    assert recovery_reason(Listed(PropertyStatus.AVAILABLE, Decimal(2000)), free) == (
        "price_drop"
    )
    assert (
        recovery_reason(free, Listed(PropertyStatus.AVAILABLE, Decimal(1900))) is None
    )
    assert recovery_reason(None, Listed(PropertyStatus.RENTED, Decimal(1800))) is None


OFFER = Offer(Deal.RENT, PropertyKind.APARTMENT, Decimal(1500), "Tunis", "La Marsa", 3)


def test_a_missed_hard_constraint_rules_a_customer_out() -> None:
    assert match(OFFER, A, {"budget_max": 1200}) is None
    assert match(OFFER, A, {"deal": "sale"}) is None
    assert match(OFFER, A, {"rooms_min": 4}) is None
    assert match(OFFER, A, {"wants_city": "Sousse"}) is None
    # A preference alone says nothing about wanting this kind of listing.
    assert match(OFFER, A, {"wants_area": "La Marsa"}) is None


def test_preferences_rank_matches_and_each_says_why() -> None:
    wants: dict[UUID, dict[str, Any]] = {
        A: {"budget_max": "1 600", "wants_area": "Ennasr"},
        B: {"budget_max": 2000, "wants_area": "marsa", "property_kind": "apartment"},
        C: {"budget_max": 1000},
    }
    ranked = rank(OFFER, wants)
    assert [m.customer_id for m in ranked] == [B, A]
    best = ranked[0]
    assert "in La Marsa, the area they want" in best.reasons
    assert "at least 10% under budget" in best.reasons
    assert "not in Ennasr, which they prefer" in ranked[1].reasons


def test_places_match_loosely_and_ties_break_the_same_way() -> None:
    assert same_place("marsa", "La Marsa")
    assert not same_place("Sousse", "La Marsa")
    assert not same_place(None, "La Marsa")
    tied = rank(OFFER, {B: {"deal": "rent"}, A: {"deal": "rent"}})
    assert [m.customer_id for m in tied] == [A, B]


def test_the_window_and_the_language_choose_how_a_message_goes() -> None:
    assert route(False, Language.FR, True) is Route.TEMPLATE
    assert route(True, Language.FR, False) is Route.TEXT
    assert route(True, Language.TN_DERJA, True) is Route.DERJA
    # Without OpenAI, Derja readers get the approved template, never another model's Derja.
    assert route(True, Language.TN_DERJA, False) is Route.TEMPLATE


def test_a_message_reads_in_the_customers_language_with_digits_kept() -> None:
    message = rent_reminder(Decimal("1800.000"), "A-102", date(2027, 3, 5))
    assert "1800 TND" in wording(message, None)
    assert "1800" in wording(message, Language.TN_DERJA)
    assert wording(message, Language.TN_DERJA) == message.texts[Language.AR]
    payload = template_payload(message, Language.TN_DERJA)
    assert payload["name"] == "rent_reminder"
    assert payload["language"] == {"code": "ar"}
    assert [p["text"] for p in payload["components"][0]["parameters"]] == [
        "1800",
        "A-102",
        "05/03/2027",
    ]


def test_staff_hear_of_waiting_customers_and_unvisited_listings() -> None:
    wrote = NOW - timedelta(minutes=45)
    assert unanswered(wrote, None, NOW, 30)
    assert not unanswered(wrote, NOW - timedelta(minutes=10), NOW, 30)
    assert not unanswered(NOW - timedelta(minutes=5), None, NOW, 30)
    assert stale(NOW - timedelta(days=31), NOW, 30, viewed=False)
    assert not stale(NOW - timedelta(days=31), NOW, 30, viewed=True)


def test_an_availability_draft_carries_the_listing_facts() -> None:
    prop = SimpleNamespace(
        title="S+3 lumineux",
        kind=PropertyKind.APARTMENT,
        rooms=3,
        area="La Marsa",
        city="Tunis",
        surface_m2=120,
        floor=2,
        features=["lift", "parking"],
        price=Decimal("1800.500"),
        reference="A-102",
    )
    copy = availability_copy(prop, date(2027, 7, 1))  # type: ignore[arg-type]
    assert "Appartement S+3 à louer, La Marsa, Tunis" in copy
    assert "1800.5 TND par mois" in copy
    assert "Disponible à partir du 01/07/2027" in copy
    assert tnd(Decimal("1800.000")) == "1800"
