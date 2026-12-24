"""The deterministic fact check: a translation must state exactly the figures the draft stated.

No model is asked. Links, emails, phone numbers, property references, room counts (S+3), dates,
times and numbers are pulled out of both texts in one canonical form and compared as sets, so
"1 200", "1200.000" and "١٢٠٠" are one price, and a changed or invented figure is caught.
"""

import re
from collections.abc import Callable, Iterable
from decimal import Decimal, InvalidOperation

# Arabic-Indic and Persian digits become ASCII; Arabic separators become their Latin forms.
_FOLD = str.maketrans(
    {
        **{c: str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")},
        **{c: str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")},
        "٫": ".",
        "٬": " ",
        "\u00a0": " ",
        "\u202f": " ",
    }
)

_LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(?:(?:\+|00)\s?216[\s.-]?)?[2-9]\d(?:[\s.-]?\d){6}(?!\d)")
# Upper case only: Arabizi is written in lower case and is full of digits ("3andi").
_REFERENCE = re.compile(r"(?<![\w-])([A-Z]{1,5})-?(\d{1,6})(?![\w-])")
_ROOMS = re.compile(r"(?<![A-Za-z])[SsС]\s*\+\s*(\d{1,2})(?!\d)")
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
# A bare "12.5" is a decimal and "22.12.34" may be a phone, so a dotted or dashed date needs its
# full year; a slashed one may go without.
_NUMERIC_DATE = re.compile(
    r"(?<!\d)(\d{1,2})(?:/(\d{1,2})(?:/(\d{2,4}))?|([.-])(\d{1,2})\4(\d{4}))(?!\d)"
)
# A Latin letter before the digit makes it Arabizi ("m3ah", "mta3 fivri"), not a time or a date.
_TIME = re.compile(r"(?<![\d:A-Za-zÀ-ÿ])([01]?\d|2[0-3])\s?[hH:]\s?([0-5]\d)?(?![\d:])")
# Arabic prefixes cling to numbers ("ب1200", "for 1200"); only a Latin letter before a digit
# makes it part of a word ("m2", Arabizi).
_NUMBER = re.compile(
    r"(?<![A-Za-zÀ-ÿ\d])(?:\d{1,3}(?:[ '’]\d{3})+(?:[.,]\d+)?|\d+(?:[.,]\d+)*)"
)
# Arabizi writes Arabic sounds with these digits inside words: "7ata", "3andi", "9addech".
_ARABIZI_DIGITS = set("23579")
_ORDINAL = re.compile(r"(?:e|er|ère|ème|eme)(?![^\W\d_])")

_MONTHS = {
    1: "janvier janv jan january جانفي يناير janfi",
    2: "février fevrier févr fevr feb february فيفري فبراير fivri",
    3: "mars mar march مارس",
    4: "avril avr apr april أفريل افريل أبريل ابريل afril",
    5: "mai may ماي مايو",
    6: "juin jun june جوان يونيو jwan",
    7: "juillet juil jul july جويلية جويلة يوليو jwilia",
    8: "août aout aug august أوت اوت أغسطس out",
    9: "septembre sept sep september سبتمبر",
    10: "octobre oct october أكتوبر اكتوبر",
    11: "novembre nov november نوفمبر",
    12: "décembre decembre déc dec december ديسمبر",
}
_MONTH_OF = {name: month for month, names in _MONTHS.items() for name in names.split()}
_MONTH_NAMES = "|".join(sorted(map(re.escape, _MONTH_OF), key=len, reverse=True))
_DAY_MONTH = re.compile(
    rf"(?<![A-Za-zÀ-ÿ\d])(\d{{1,2}})(?:er|st|nd|rd|th)?\s+(?:de\s+)?({_MONTH_NAMES})\.?(?![^\W\d_])"
    r"(?:\s+(\d{4})(?!\d))?",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    rf"(?<![^\W\d_])({_MONTH_NAMES})\.?\s+(\d{{1,2}})(?!\d)(?:,?\s+(\d{{4}})(?!\d))?",
    re.IGNORECASE,
)


def amount(token: str) -> str | None:
    """Canonical value of a written number, or None when its separators make no sense."""
    t = re.sub(r"[\s'’]", "", token)
    seps = [c for c in t if c in ".,"]
    if not seps:
        return _plain(t)
    last = max(t.rfind("."), t.rfind(","))
    head, tail = t[:last], t[last + 1 :]
    if len(set(seps)) == 2:
        # "1,200.500" or "1.200,500": the last separator is the decimal point.
        return _plain(re.sub(r"[.,]", "", head) + "." + tail)
    if len(seps) > 1:
        groups = re.split(r"[.,]", t)
        if all(len(g) == 3 for g in groups[1:]) and len(groups[0]) <= 3:
            return _plain("".join(groups))
        return None
    # One separator before exactly 3 digits after a short head is a thousands mark ("1.200");
    # anything else is a decimal point ("1200.000", "12,5").
    if len(tail) == 3 and len(head) <= 3 and head not in ("", "0"):
        return _plain(head + tail)
    return _plain(f"{head}.{tail}")


def _plain(text: str) -> str | None:
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None
    return f"{value.normalize():f}"


def _date(day: str, month: int, year: str | None) -> list[str]:
    d = int(day)
    if not (1 <= d <= 31 and 1 <= month <= 12):
        return []
    found = [f"date:{month:02d}-{d:02d}"]
    if year:
        found.append(f"number:{2000 + int(year) if len(year) == 2 else int(year)}")
    return found


Reader = Callable[[re.Match[str]], Iterable[str] | None]


def _take(text: str, pattern: re.Pattern[str], read: Reader) -> tuple[str, set[str]]:
    """Reads each match, then blanks it so a later, looser pattern cannot read it again."""
    found: set[str] = set()

    def blank(match: re.Match[str]) -> str:
        values = read(match)
        if values is None:
            return match.group(0)
        found.update(values)
        return " "

    return pattern.sub(blank, text), found


def _phone(m: re.Match[str]) -> list[str]:
    return [f"phone:{re.sub(r'\D', '', m.group(0))[-8:]}"]


def _numeric_date(m: re.Match[str]) -> list[str] | None:
    day = m.group(1)
    month, year = (m.group(2), m.group(3)) if m.group(2) else (m.group(5), m.group(6))
    return _date(day, int(month), year) or None


def _numbers(text: str) -> set[str]:
    found: set[str] = set()
    for m in _NUMBER.finditer(text):
        after = text[m.end() : m.end() + 1]
        ordinal = _ORDINAL.match(text, m.end())  # "3e étage", "2ème"
        arabizi = after.isascii() and after.isalpha() and not ordinal
        if m.group(0) in _ARABIZI_DIGITS and arabizi:
            continue
        if (value := amount(m.group(0))) is not None:
            found.add(f"number:{value}")
    return found


def facts(text: str) -> set[str]:
    """Pure: every figure in the text, canonical, as "kind:value"."""
    text = text.translate(_FOLD)
    found: set[str] = set()
    readers: tuple[tuple[re.Pattern[str], Reader], ...] = (
        (
            _LINK,
            lambda m: [f"link:{m.group(0).rstrip('.,;:!?)»').rstrip('/').lower()}"],
        ),
        (_EMAIL, lambda m: [f"email:{m.group(0).lower()}"]),
        (_REFERENCE, lambda m: [f"ref:{m.group(1)}{m.group(2)}"]),
        (_ROOMS, lambda m: [f"rooms:{int(m.group(1))}"]),
        (_ISO_DATE, lambda m: _date(m.group(3), int(m.group(2)), m.group(1)) or None),
        (_NUMERIC_DATE, _numeric_date),
        # After the dates: "2027-01-12" has a phone number's 8 digits.
        (_PHONE, _phone),
        (
            _DAY_MONTH,
            lambda m: (
                _date(m.group(1), _MONTH_OF[m.group(2).lower()], m.group(3)) or None
            ),
        ),
        (
            _MONTH_DAY,
            lambda m: (
                _date(m.group(2), _MONTH_OF[m.group(1).lower()], m.group(3)) or None
            ),
        ),
        (_TIME, lambda m: [f"time:{int(m.group(1)):02d}:{m.group(2) or '00'}"]),
    )
    for pattern, read in readers:
        text, more = _take(text, pattern, read)
        found |= more
    return found | _numbers(text)


def mismatches(draft: str, translated: str) -> list[str]:
    """Pure: what the translation dropped or added, worded for the retry prompt and the log."""
    want, got = facts(draft), facts(translated)
    return [f"missing {f}" for f in sorted(want - got)] + [
        f"added {f}" for f in sorted(got - want)
    ]
