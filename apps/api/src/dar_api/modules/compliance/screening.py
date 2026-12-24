"""Sanctions list screening (UN and national lists, AML order of 26 January 2026).

A screener answers for a list of names; the result is stored as it came, with the provider's name.
"""

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Protocol

from dar_api.modules.memory.normalise import normalise


@dataclass(frozen=True)
class Outcome:
    provider: str
    lists: list[str]
    matches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def hit(self) -> bool:
        return bool(self.matches)


class Screener(Protocol):
    async def screen(self, names: list[str]) -> Outcome: ...


def matches(names: list[str], listed: dict[str, str]) -> list[dict[str, Any]]:
    """Names that equal a listed entry once case, accents and spacing are folded away."""
    folded = {normalise(entry): source for entry, source in listed.items()}
    return [
        {"name": name, "list": folded[normalise(name)]}
        for name in names
        if normalise(name) in folded
    ]


# Made-up entries, so a test or a demo can produce a hit without any real person's name.
FAKE_LIST = {
    "Zorg Example Sanctioned": "UN (fake)",
    "Société Fictive Écran SARL": "National (fake)",
}


@dataclass(frozen=True)
class FakeListScreener:
    listed: dict[str, str] = field(default_factory=lambda: dict(FAKE_LIST))

    async def screen(self, names: list[str]) -> Outcome:
        return Outcome(
            "fake-list", ["UN (fake)", "National (fake)"], matches(names, self.listed)
        )


@lru_cache
def current_screener() -> Screener:
    # TODO: swap in the contracted UN and national list provider once one is chosen.
    return FakeListScreener()
