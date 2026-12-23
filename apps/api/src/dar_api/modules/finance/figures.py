"""Pure money figures over plain rows: fee amounts, owner statements and revenue reports."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from dar_api.modules.rentals.money import tnd

ZERO = Decimal("0.000")


def fee_amount(rate: Decimal, base: Decimal) -> Decimal:
    """A percentage fee on a price or a rent."""
    return tnd(base * rate / 100)


@dataclass(frozen=True)
class StatementLine:
    property_id: UUID
    reference: str
    kind: Literal["rent", "fee", "expense"]
    amount: Decimal
    management_fee_rate: Decimal = (
        ZERO  # for rent: the lease's share kept by the agency
    )


def owner_statement(month: date, lines: Iterable[StatementLine]) -> dict[str, object]:
    """Per property: rent collected, the agency's management fee and other fees, expenses, net.

    Amounts are strings so the stored JSON keeps every millime exactly.
    """
    per: dict[UUID, dict[str, Decimal]] = defaultdict(
        lambda: {
            k: ZERO for k in ("rent_collected", "management_fee", "fees", "expenses")
        }
    )
    references: dict[UUID, str] = {}
    for line in lines:
        row, references[line.property_id] = per[line.property_id], line.reference
        if line.kind == "rent":
            row["rent_collected"] += line.amount
            row["management_fee"] += fee_amount(line.management_fee_rate, line.amount)
        else:
            row["fees" if line.kind == "fee" else "expenses"] += line.amount
    properties = []
    totals = {k: ZERO for k in ("rent_collected", "management_fee", "fees", "expenses")}
    for property_id in sorted(per, key=lambda p: references[p]):
        row = per[property_id]
        for key, value in row.items():
            totals[key] += value
        properties.append(
            {
                "property_id": str(property_id),
                "reference": references[property_id],
                **{k: str(tnd(v)) for k, v in row.items()},
                "net": str(tnd(_net(row))),
            }
        )
    return {
        "month": month.strftime("%Y-%m"),
        "properties": properties,
        "totals": {k: str(tnd(v)) for k, v in totals.items()},
        "net_due": str(tnd(_net(totals))),
    }


def _net(row: dict[str, Decimal]) -> Decimal:
    return row["rent_collected"] - row["management_fee"] - row["fees"] - row["expenses"]


@dataclass(frozen=True)
class Line:
    on: date
    kind: str  # income: "commission", "management"; expense: its category
    amount: Decimal


def revenue_report(
    income: Iterable[Line], expenses: Iterable[Line], year: int, month: int | None
) -> dict[str, object]:
    """The agency's own money for a month, or a year with a line per month."""

    def inside(line: Line) -> bool:
        return line.on.year == year and (month is None or line.on.month == month)

    kept_in = [i for i in income if inside(i)]
    kept_out = [e for e in expenses if inside(e)]
    report = _summary(kept_in, kept_out)
    report["period"] = f"{year}-{month:02d}" if month else str(year)
    if month is None:
        report["months"] = [
            {
                "month": m,
                **_totals(
                    [i for i in kept_in if i.on.month == m],
                    [e for e in kept_out if e.on.month == m],
                ),
            }
            for m in range(1, 13)
        ]
    return report


def _by_kind(lines: list[Line]) -> dict[str, str]:
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        sums[line.kind] += line.amount
    return {k: str(tnd(v)) for k, v in sorted(sums.items())}


def _totals(income: list[Line], expenses: list[Line]) -> dict[str, str]:
    total_in = sum((i.amount for i in income), ZERO)
    total_out = sum((e.amount for e in expenses), ZERO)
    return {
        "income": str(tnd(total_in)),
        "expenses": str(tnd(total_out)),
        "net": str(tnd(total_in - total_out)),
    }


def _summary(income: list[Line], expenses: list[Line]) -> dict[str, object]:
    return {
        "income_by_kind": _by_kind(income),
        "expenses_by_category": _by_kind(expenses),
        **_totals(income, expenses),
    }
