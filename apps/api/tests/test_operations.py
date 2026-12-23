"""Pure rules behind viewings, rentals and money: no database."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from dar_api.modules.finance.figures import (
    Line,
    StatementLine,
    owner_statement,
    revenue_report,
)
from dar_api.modules.rentals.models import PaymentMethod, PaymentPurpose
from dar_api.modules.rentals.money import (
    deposit_held,
    is_cash_over_limit,
    rent_schedule,
)
from dar_api.modules.viewings import rules
from dar_api.modules.viewings.models import ViewingStatus

TUNIS = ZoneInfo("Africa/Tunis")
D = Decimal


def test_a_lease_from_the_first_charges_whole_months() -> None:
    dues = rent_schedule(date(2027, 1, 1), date(2027, 12, 31), D("1200.000"), 5)
    assert len(dues) == 12
    assert {d.amount for d in dues} == {D("1200.000")}
    assert dues[0].due_on == date(2027, 1, 5)
    assert dues[-1].period_end == date(2027, 12, 31)


def test_partial_first_and_last_months_are_charged_by_their_days() -> None:
    dues = rent_schedule(date(2027, 1, 17), date(2027, 3, 10), D("1000.000"), 1)
    first, middle, last = dues
    # 15 of January's 31 days; rent is never due before the lease starts.
    assert (first.period_start, first.period_end) == (
        date(2027, 1, 17),
        date(2027, 1, 31),
    )
    assert first.amount == D("483.871")
    assert first.due_on == date(2027, 1, 17)
    assert middle.amount == D("1000.000")
    assert last.amount == D("322.581")  # 10 of 31 days


def test_a_payment_day_past_a_short_month_falls_on_its_last_day() -> None:
    dues = rent_schedule(date(2028, 1, 1), date(2028, 4, 30), D("900"), 31)
    assert [d.due_on for d in dues] == [
        date(2028, 1, 31),
        date(2028, 2, 29),  # leap year
        date(2028, 3, 31),
        date(2028, 4, 30),
    ]


def test_cash_above_five_thousand_is_flagged_and_nothing_else() -> None:
    assert is_cash_over_limit(PaymentMethod.CASH, D("5000.001"))
    assert not is_cash_over_limit(PaymentMethod.CASH, D("5000.000"))
    assert not is_cash_over_limit(PaymentMethod.TRANSFER, D("90000"))


def test_a_deposit_held_is_what_came_in_less_what_went_back() -> None:
    rows = [
        (PaymentPurpose.DEPOSIT, D("2400")),
        (PaymentPurpose.RENT, D("1200")),
        (PaymentPurpose.DEPOSIT_RETURN, D("1800")),
    ]
    assert deposit_held(rows) == D("600.000")


def _at(hour: int, minute: int = 0, day: int = 4) -> datetime:
    return datetime(
        2027, 1, day, hour, minute, tzinfo=TUNIS
    )  # 4 January 2027 is a Monday


def test_overlap_is_half_open_like_postgres() -> None:
    assert rules.overlaps((_at(10), _at(11)), (_at(10, 30), _at(12)))
    assert not rules.overlaps((_at(10), _at(11)), (_at(11), _at(12)))


WEEK = {"mon": [["09:00", "13:00"], ["14:00", "18:00"]], "sun": []}


def test_working_hours_are_read_in_the_agency_zone() -> None:
    assert rules.within_hours(WEEK, TUNIS, (_at(9), _at(10)))
    assert not rules.within_hours(WEEK, TUNIS, (_at(12, 30), _at(13, 30)))  # lunch
    # 08:30 UTC is 09:30 in Tunis.
    utc = datetime(2027, 1, 4, 8, 30, tzinfo=UTC)
    assert rules.within_hours(WEEK, TUNIS, (utc, utc + timedelta(minutes=30)))
    assert not rules.within_hours(WEEK, TUNIS, (_at(10, day=10), _at(11, day=10)))
    assert rules.within_hours(None, TUNIS, (_at(23), _at(23, 30)))


def test_a_member_week_wins_over_the_default() -> None:
    hours = {"default": WEEK, "u1": {"mon": []}}
    assert rules.week_of(hours, "u1") == {"mon": []}
    assert rules.week_of(hours, "u2") == WEEK


def test_free_slots_skip_booked_time() -> None:
    windows = rules.windows_on(WEEK, date(2027, 1, 4), TUNIS)
    busy = [(_at(10), _at(11))]
    slots = rules.free_slots(windows, busy, timedelta(hours=1), timedelta(minutes=30))
    assert _at(9) in slots and _at(11) in slots
    assert _at(9, 30) not in slots and _at(10, 30) not in slots
    assert _at(12) in slots and _at(12, 30) not in slots  # must end by the lunch break


def test_a_finished_viewing_does_not_move() -> None:
    assert rules.can_move(ViewingStatus.SCHEDULED, ViewingStatus.CONFIRMED)
    assert not rules.can_move(ViewingStatus.DONE, ViewingStatus.CANCELLED)
    assert not rules.can_move(ViewingStatus.CANCELLED, ViewingStatus.SCHEDULED)


def test_an_owner_statement_nets_fees_and_expenses_per_property() -> None:
    flat, shop = uuid.uuid4(), uuid.uuid4()
    statement = owner_statement(
        date(2027, 1, 1),
        [
            StatementLine(flat, "A-1", "rent", D("1200.000"), D("10")),
            StatementLine(flat, "A-1", "expense", D("150.500")),
            StatementLine(shop, "B-7", "rent", D("2000.000"), D("8")),
            StatementLine(shop, "B-7", "fee", D("200.000")),
        ],
    )
    assert statement["month"] == "2027-01"
    assert [p["reference"] for p in statement["properties"]] == ["A-1", "B-7"]  # type: ignore[index, union-attr]
    assert statement["properties"][0]["net"] == "929.500"  # type: ignore[index]
    assert statement["totals"] == {  # 1200 - 120 - 150.5, and 2000 - 160 - 200
        "rent_collected": "3200.000",
        "management_fee": "280.000",
        "fees": "200.000",
        "expenses": "150.500",
    }
    assert statement["net_due"] == "2569.500"


def test_revenue_is_reported_for_a_month_and_by_month_over_a_year() -> None:
    income = [
        Line(date(2027, 3, 2), "commission", D("9000")),
        Line(date(2027, 3, 20), "management", D("120")),
        Line(date(2027, 7, 1), "commission", D("4000")),
        Line(date(2026, 3, 2), "commission", D("1")),  # another year
    ]
    expenses = [Line(date(2027, 3, 5), "advertising", D("300.250"))]
    march = revenue_report(income, expenses, 2027, 3)
    assert march["period"] == "2027-03"
    assert march["income_by_kind"] == {
        "commission": "9000.000",
        "management": "120.000",
    }
    assert (march["income"], march["expenses"], march["net"]) == (
        "9120.000",
        "300.250",
        "8819.750",
    )
    year = revenue_report(income, expenses, 2027, None)
    assert year["income"] == "13120.000"
    months = year["months"]
    assert len(months) == 12  # type: ignore[arg-type]
    assert months[6] == {  # type: ignore[index]
        "month": 7,
        "income": "4000.000",
        "expenses": "0.000",
        "net": "4000.000",
    }
