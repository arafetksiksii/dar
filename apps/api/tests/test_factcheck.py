"""The fact check needs no model and no database: every figure must survive translation intact."""

import pytest

from dar_api.modules.agent.factcheck import amount, facts, mismatches


@pytest.mark.parametrize(
    ("written", "value"),
    [
        ("1200", "1200"),
        ("1 200", "1200"),
        ("1\u202f200", "1200"),
        ("1.200", "1200"),
        ("1,200", "1200"),
        ("1200.000", "1200"),
        ("1 200,000", "1200"),
        ("1.200.000", "1200000"),
        ("1,200.500", "1200.5"),
        ("1.200,500", "1200.5"),
        ("350 000", "350000"),
        ("12,5", "12.5"),
        ("0.500", "0.5"),
    ],
)
def test_one_price_however_it_is_written(written: str, value: str) -> None:
    assert amount(written) == value


@pytest.mark.parametrize(
    "derja",
    [
        "الكراء ١٢٠٠ دينار في الشهر",
        "الكراء ب١٢٠٠ دينار",  # an Arabic preposition clings to the number
        "el kra 1200.000 dt fel char",
        "الكراء ۱۲۰۰ دينار",  # Persian digits
        "الكراء ١٬٢٠٠ دينار",  # the Arabic thousands mark
    ],
)
def test_arabic_and_latin_digits_agree_on_the_price(derja: str) -> None:
    assert mismatches("Le loyer est de 1 200 DT par mois.", derja) == []


def test_a_changed_price_is_named_both_ways() -> None:
    assert mismatches("Loyer 1 200 DT", "الكراء ١٣٠٠ دينار") == [
        "missing number:1200",
        "added number:1300",
    ]


def test_a_dropped_or_invented_figure_fails() -> None:
    assert mismatches("S+3 à 1800 DT, 110 m2", "S+3 ب 1800 دينار") == [
        "missing number:110"
    ]
    assert mismatches("S+3 à 1800 DT", "S+3 ب 1800 دينار و الكاسيون 3600") == [
        "added number:3600"
    ]


@pytest.mark.parametrize(
    ("draft", "derja"),
    [
        ("Visite le 12/01/2027", "الزيارة نهار 12 جانفي 2027"),
        ("Visite le 12 janvier 2027", "الزيارة نهار ١٢/٠١/٢٠٢٧"),
        ("Visite le 2027-01-12", "ezziyara nhar 12 janfi 2027"),
        ("Visit on January 12, 2027", "الزيارة نهار 12.01.2027"),
        ("Visite le 1er mai", "الزيارة نهار 1 ماي"),
    ],
)
def test_dates_match_across_formats_and_month_names(draft: str, derja: str) -> None:
    assert mismatches(draft, derja) == []


def test_a_moved_date_is_caught() -> None:
    assert mismatches("Visite le 12 janvier", "الزيارة نهار 13 جانفي") == [
        "missing date:01-12",
        "added date:01-13",
    ]


@pytest.mark.parametrize("derja", ["على 15:30", "3la 15h30", "على ١٥:٣٠"])
def test_times_match(derja: str) -> None:
    assert mismatches("à 15h30", derja) == []


def test_a_shifted_time_is_caught() -> None:
    assert mismatches("à 15h", "على 16:00") == [
        "missing time:15:00",
        "added time:16:00",
    ]


@pytest.mark.parametrize(
    "written",
    [
        "+216 22 123 456",
        "00216 22 123 456",
        "22 123 456",
        "22.123.456",
        "22123456",
        "٢٢١٢٣٤٥٦",
        "+216-22-123-456",
    ],
)
def test_phone_numbers_are_one_number(written: str) -> None:
    assert facts(f"Appelez le {written}") == {"phone:22123456"}


def test_a_wrong_phone_digit_is_caught() -> None:
    assert mismatches("Appelez le 22 123 456", "كلمنا على 22 123 465") == [
        "missing phone:22123456",
        "added phone:22123465",
    ]


def test_references_rooms_and_links() -> None:
    draft = "Le S+3 réf A-102 : https://dar.tn/a/A-102."
    assert facts(draft) == {"rooms:3", "ref:A102", "link:https://dar.tn/a/a-102"}
    assert mismatches(draft, "الـ S+3 رقم A102 : https://dar.tn/a/A-102") == []
    assert mismatches(draft, "الـ S+2 رقم A-102 : https://dar.tn/a/A-102") == [
        "missing rooms:3",
        "added rooms:2",
    ]
    assert mismatches(draft, "الـ S+3 رقم A-103 : https://dar.tn/a/A-102") == [
        "missing ref:A102",
        "added ref:A103",
    ]


def test_arabizi_letters_are_not_figures() -> None:
    assert facts("3andi barcha 7aja, 9addech el kra?") == set()
    assert facts("ya3tik e5er, nheb nchouf") == set()


@pytest.mark.parametrize("arabizi", ["el kra mta3 fivri", "nji m3ah", "a7ki ma3hom"])
def test_arabizi_digits_are_not_dates_or_times(arabizi: str) -> None:
    assert facts(arabizi) == set()


def test_dates_and_times_after_a_space_or_an_arabic_prefix_still_count() -> None:
    assert facts("nhar 3 fivri 3al 9h") == {"date:02-03", "time:09:00"}
    assert facts("نهار ب3 فيفري على10:30") == {"date:02-03", "time:10:30"}


def test_units_and_years_do_not_hide_numbers() -> None:
    assert facts("110 m2 au 3e étage") == {"number:110", "number:3"}
