"""The agent's memory block for one turn, built fresh each time in cache order.

What changes least comes first: agency rules and style are byte-stable between turns, so a
provider's prompt cache keeps serving them; who is speaking changes per conversation, recall per
turn. Exact prices and dates are not here: the agent reads those from the ledger through tools.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

DEFAULT_BUDGET_CHARS = 12_000  # a few thousand tokens, the blueprint's per-turn target


@dataclass(frozen=True)
class FactLine:
    predicate: str
    value: Any
    valid_from: datetime
    source_kind: str
    pinned: bool


@dataclass(frozen=True)
class Recalled:
    body: str
    occurred_at: datetime
    source_kind: str
    source_id: UUID | None


def _fact(f: FactLine) -> str:
    value = json.dumps(f.value, ensure_ascii=False)
    pinned = ", confirmed by staff" if f.pinned else ""
    return f"- {f.predicate}: {value} (since {f.valid_from:%Y-%m-%d}, from {f.source_kind}{pinned})"


def _recalled(r: Recalled) -> str:
    source = f"{r.source_kind} {r.source_id}" if r.source_id else r.source_kind
    return f"- [{r.occurred_at:%Y-%m-%d}, {source}] {r.body}"


def _section(title: str, body: str) -> str:
    return f"## {title}\n{body.strip()}\n"


def assemble(
    *,
    rules: str,
    style: str,
    profile: str,
    facts: Sequence[FactLine],
    recalled: Sequence[Recalled],
    budget_chars: int = DEFAULT_BUDGET_CHARS,
) -> str:
    """Pure. Rules and style are always whole (their size is capped when written); the speaker's
    profile, facts and recall fill what is left, most important first, whole lines only.
    """
    static = [
        _section(title, body)
        for title, body in (("Agency rules", rules), ("Agency style", style))
        if body.strip()
    ]
    parts = list(static)
    room = budget_chars - sum(len(p) + 1 for p in parts)
    for title, lines in (
        ("Customer profile", profile.strip().splitlines() if profile.strip() else []),
        ("What we know now", [_fact(f) for f in facts]),
        ("Recalled from earlier", [_recalled(r) for r in recalled]),
    ):
        header = f"## {title}\n"
        kept: list[str] = []
        for line in lines:
            # A line that does not fit is skipped; a shorter one after it may still fit.
            cost = len(line) + 1 + (0 if kept else len(header) + 1)
            if cost <= room:
                kept.append(line)
                room -= cost
        if kept:
            parts.append(header + "\n".join(kept) + "\n")
    return "\n".join(parts)
