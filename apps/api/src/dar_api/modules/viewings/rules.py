"""Pure scheduling rules: working hours in the agency's zone, overlaps, free slots, status moves."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from dar_api.modules.viewings.models import ViewingStatus

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Span = tuple[datetime, datetime]

# Booked viewings that still hold the agent's time; the exclusion constraint uses the same set.
HOLDS_TIME = (ViewingStatus.SCHEDULED, ViewingStatus.CONFIRMED, ViewingStatus.DONE)

MOVES: dict[ViewingStatus, set[ViewingStatus]] = {
    ViewingStatus.SCHEDULED: {
        ViewingStatus.CONFIRMED,
        ViewingStatus.CANCELLED,
        ViewingStatus.DONE,
        ViewingStatus.NO_SHOW,
    },
    ViewingStatus.CONFIRMED: {
        ViewingStatus.CANCELLED,
        ViewingStatus.DONE,
        ViewingStatus.NO_SHOW,
    },
    ViewingStatus.DONE: set(),
    ViewingStatus.CANCELLED: set(),
    ViewingStatus.NO_SHOW: set(),
}


def can_move(current: ViewingStatus, to: ViewingStatus) -> bool:
    return to in MOVES[current]


def overlaps(a: Span, b: Span) -> bool:
    """Half-open spans, like Postgres's tstzrange: back-to-back viewings do not clash."""
    return a[0] < b[1] and b[0] < a[1]


def week_of(hours: Mapping[str, Any], user_id: str) -> Mapping[str, Any] | None:
    """The member's own week, else the agency's default; None means no hours are set."""
    week = hours.get(user_id, hours.get("default"))
    return week if isinstance(week, Mapping) else None


def windows_on(week: Mapping[str, Any], day: date, zone: ZoneInfo) -> list[Span]:
    """That day's working windows as aware datetimes, so a DST day keeps its wall-clock hours."""
    return [
        (
            datetime.combine(day, time.fromisoformat(start), zone),
            datetime.combine(day, time.fromisoformat(end), zone),
        )
        for start, end in week.get(DAYS[day.weekday()], [])
    ]


def within_hours(week: Mapping[str, Any] | None, zone: ZoneInfo, span: Span) -> bool:
    if week is None:
        return True
    day = span[0].astimezone(zone).date()
    return any(
        start <= span[0] and span[1] <= end
        for start, end in windows_on(week, day, zone)
    )


def free_slots(
    windows: Sequence[Span], busy: Iterable[Span], length: timedelta, step: timedelta
) -> list[datetime]:
    """Starts, every `step`, where a viewing of `length` fits a window and clashes with nothing."""
    taken = list(busy)
    slots = []
    for window_start, window_end in windows:
        start = window_start
        while start + length <= window_end:
            if not any(overlaps((start, start + length), b) for b in taken):
                slots.append(start)
            start += step
    return slots
