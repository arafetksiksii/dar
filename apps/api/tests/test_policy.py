"""The policy gateway decides in code; the model never picks its own autonomy level."""

from dar_api.modules.agent.models import ActionType, Autonomy
from dar_api.modules.agent.policy import DEFAULTS, judge

LISTING = (
    '{"reference": "A-102", "price_tnd": "1800", "layout": "S+3", "surface_m2": 110}'
)


def _judge(draft: str, **kw: object) -> tuple[Autonomy, list[ActionType], list[str]]:
    options: dict = {"commits_agency": False, "window_open": True, **kw}
    levels = options.pop("levels", DEFAULTS)
    verdict = judge(levels, draft=draft, sources=[LISTING], **options)
    return verdict.level, verdict.actions, verdict.unsourced


def test_a_reply_with_database_facts_acts() -> None:
    assert _judge("Le S+3 A-102 fait 110 m2, à 1800 DT par mois.") == (
        Autonomy.ACT,
        [ActionType.REPLY],
        [],
    )


def test_a_price_not_in_the_database_asks() -> None:
    level, actions, unsourced = _judge("Je peux vous le faire à 1600 DT.")
    assert level is Autonomy.ASK
    assert actions == [ActionType.REPLY, ActionType.UNSOURCED_FACT]
    assert unsourced == ["number:1600"]


def test_an_invented_phone_number_asks() -> None:
    level, _, unsourced = _judge("Appelez Karim au 98 765 432.")
    assert (level, unsourced) == (Autonomy.ASK, ["phone:98765432"])


def test_a_commitment_asks() -> None:
    level, actions, _ = _judge("Je vous le réserve.", commits_agency=True)
    assert level is Autonomy.ASK
    assert ActionType.COMMITMENT in actions


def test_outside_the_window_asks() -> None:
    level, actions, _ = _judge("Bonjour", window_open=False)
    assert (level, actions[-1]) == (Autonomy.ASK, ActionType.OUTSIDE_WINDOW)


def test_the_strictest_level_wins() -> None:
    levels = {**DEFAULTS, ActionType.COMMITMENT: Autonomy.HUMAN}
    level, _, _ = _judge("À 1600 DT, réservé.", commits_agency=True, levels=levels)
    assert level is Autonomy.HUMAN


def test_an_agency_can_let_unsourced_figures_through() -> None:
    levels = {**DEFAULTS, ActionType.UNSOURCED_FACT: Autonomy.ACT}
    assert _judge("Environ 1600 DT.", levels=levels)[0] is Autonomy.ACT


def test_an_agency_can_hold_every_reply() -> None:
    levels = {**DEFAULTS, ActionType.REPLY: Autonomy.ASK}
    assert _judge("Le A-102 est à 1800 DT.", levels=levels)[0] is Autonomy.ASK


async def test_the_turns_decision_needs_no_database() -> None:
    import uuid

    from dar_api.modules.agent.drafting import Draft
    from dar_api.modules.agent.runs import RunRefs
    from dar_api.modules.agent.turn import NO_OPENAI, decide_reply
    from dar_api.modules.customers.models import Language, Script

    def draft(language: Language) -> Draft:
        return Draft(
            reply="Pour 2000 DT, le A-102 est à 1800 DT.",
            customer_language=language,
            customer_script=Script.LATIN,
            commits_agency=False,
            needs_human=False,
        )

    async def decide(language: Language, sources: list[str]):  # type: ignore[no-untyped-def]
        return await decide_reply(
            draft(language),
            language=language,
            script=Script.LATIN,
            derja=None,
            refs=RunRefs(uuid.uuid4()),
            levels=DEFAULTS,
            sources=sources,
            window_open=True,
        )

    sent = await decide(Language.FR, [LISTING, "budget 2000 DT"])
    assert sent.verdict is not None and sent.verdict.level is Autonomy.ACT
    held = await decide(Language.FR, [LISTING])
    assert held.verdict is not None and held.verdict.unsourced == ["number:2000"]
    derja = await decide(Language.TN_DERJA, [LISTING])
    assert (derja.verdict, derja.hand_off) == (None, NO_OPENAI)
