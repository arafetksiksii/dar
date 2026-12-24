"""The policy gateway: which autonomy level a reply gets, decided in code from what it does.

The model never chooses its own level. Code works out which action types a reply touches, and the
strictest level among them, from the agency's rows or the defaults, decides.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dar_api.modules.agent.factcheck import facts
from dar_api.modules.agent.models import ActionType, Autonomy, Policy

DEFAULTS: dict[ActionType, Autonomy] = {
    ActionType.REPLY: Autonomy.ACT,
    ActionType.UNSOURCED_FACT: Autonomy.ASK,
    ActionType.COMMITMENT: Autonomy.ASK,
    ActionType.OUTSIDE_WINDOW: Autonomy.ASK,
    # Contract-based service messages go out on their own; marketing waits for a person.
    ActionType.REMINDER: Autonomy.ACT,
    ActionType.RENEWAL_QUESTION: Autonomy.ACT,
    ActionType.LEAD_RECOVERY: Autonomy.ASK,
    ActionType.PUBLISH: Autonomy.ASK,
}
_RANK = {Autonomy.ACT: 0, Autonomy.ASK: 1, Autonomy.HUMAN: 2}


@dataclass(frozen=True)
class Verdict:
    level: Autonomy
    actions: list[ActionType]
    unsourced: list[str]

    @property
    def reason(self) -> str:
        held = ", ".join(a for a in self.actions if a is not ActionType.REPLY)
        extra = f" ({', '.join(self.unsourced)})" if self.unsourced else ""
        return f"{held or 'reply'}{extra}"


def unsourced(draft: str, sources: Iterable[str]) -> list[str]:
    """Pure: figures in the draft that no tool result, rule or customer message contains."""
    known: set[str] = set()
    for source in sources:
        known |= facts(source)
    return sorted(facts(draft) - known)


def judge(
    levels: Mapping[ActionType, Autonomy],
    *,
    draft: str,
    sources: Iterable[str],
    commits_agency: bool,
    window_open: bool,
) -> Verdict:
    """Pure: the actions a reply touches and the strictest level among them."""
    missing = unsourced(draft, sources)
    actions = [ActionType.REPLY]
    if missing:
        actions.append(ActionType.UNSOURCED_FACT)
    if commits_agency:
        actions.append(ActionType.COMMITMENT)
    if not window_open:
        actions.append(ActionType.OUTSIDE_WINDOW)
    return Verdict(strictest(levels[a] for a in actions), actions, missing)


def strictest(levels: Iterable[Autonomy]) -> Autonomy:
    return max(levels, key=_RANK.__getitem__)


async def levels_for(
    session: AsyncSession, agency_id: UUID
) -> dict[ActionType, Autonomy]:
    rows = await session.execute(
        select(Policy.action, Policy.level).where(Policy.agency_id == agency_id)
    )
    return {**DEFAULTS, **{action: level for action, level in rows}}
