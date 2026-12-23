"""Pure money rules for rentals: the rent schedule, the cash limit and what a deposit still holds."""

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from dar_api.modules.rentals.models import PaymentMethod, PaymentPurpose

MILLIME = Decimal("0.001")
# 2026 Finance Law: cash above 5,000 TND draws a 20% fine (2,000 TND minimum) and the
# professional must declare who paid. A law, the same for every agency, so not a setting.
CASH_LIMIT = Decimal("5000.000")


def tnd(value: Decimal) -> Decimal:
    return value.quantize(MILLIME, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Due:
    period_start: date
    period_end: date
    due_on: date
    amount: Decimal


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def _due_day(month_start: date, payment_day: int) -> date:
    """The payment day in that month, or its last day when the month is shorter (31 in February)."""
    return month_start.replace(day=min(payment_day, _month_end(month_start).day))


def rent_schedule(
    starts_on: date, ends_on: date, monthly_rent: Decimal, payment_day: int
) -> list[Due]:
    """One line per calendar month the lease touches, both ends included.

    A month the lease covers only partly is charged by its days (15 of 30 days: half the rent).
    Rent is due on the payment day of its month, never before the lease starts.
    """
    dues = []
    month_start = starts_on.replace(day=1)
    while month_start <= ends_on:
        month_end = _month_end(month_start)
        start, end = max(month_start, starts_on), min(month_end, ends_on)
        days, in_month = (end - start).days + 1, month_end.day
        amount = monthly_rent if days == in_month else monthly_rent * days / in_month
        due_on = max(_due_day(month_start, payment_day), start)
        dues.append(Due(start, end, due_on, tnd(amount)))
        month_start = month_end + timedelta(days=1)
    return dues


def is_cash_over_limit(method: PaymentMethod, amount: Decimal) -> bool:
    return method is PaymentMethod.CASH and amount > CASH_LIMIT


def deposit_held(payments: Iterable[tuple[PaymentPurpose, Decimal]]) -> Decimal:
    """Deposits received less those paid back."""
    total = Decimal(0)
    for purpose, amount in payments:
        if purpose is PaymentPurpose.DEPOSIT:
            total += amount
        elif purpose is PaymentPurpose.DEPOSIT_RETURN:
            total -= amount
    return tnd(total)
