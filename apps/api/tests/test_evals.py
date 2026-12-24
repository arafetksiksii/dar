"""The eval harnesses' scoring and plumbing, with fakes only: no model, no network, no database."""

from decimal import Decimal

from dar_api.modules.agent import runs
from dar_api.modules.agent.drafting import Draft
from dar_api.modules.agent.factcheck import mismatches
from dar_api.modules.agent.models import Autonomy
from dar_api.modules.customers.models import Language, Script
from evals import agent, derja
from evals.common import Call, captured_runs, cost_of, script_ok


def test_every_gold_reference_keeps_the_figures_and_its_script() -> None:
    gold = derja.load_gold()
    assert len(gold) >= 40 and len({g.id for g in gold}) == len(gold)
    for g in gold:
        for script in Script:
            assert mismatches(g.fr, g.reference(script)) == [], (g.id, script)
            assert script_ok(g.reference(script), script), (g.id, script)


def test_script_check() -> None:
    assert script_ok("el visite 3al 10h", Script.LATIN)
    assert not script_ok("el visite نهار السبت", Script.LATIN)
    assert script_ok(
        "الزيارة نهار السبت على 10:00 https://dar.tn/p/A-102", Script.ARABIC
    )
    assert not script_ok("La visite est confirmée pour samedi نهار", Script.ARABIC)


def test_derja_pass_needs_figures_script_and_both_scores() -> None:
    good = derja.DerjaScore(fluency=4, meaning=5, note="")
    assert derja.passes("نص", True, good)
    assert not derja.passes(None, True, good)
    assert not derja.passes("نص", False, good)
    assert not derja.passes(
        "نص", True, derja.DerjaScore(fluency=3, meaning=5, note="MSA")
    )


def test_cost_is_unknown_when_any_call_is() -> None:
    a = Call("derja", "m", 10, 5, Decimal("0.001"))
    assert cost_of([a, a]) == Decimal("0.002")
    assert cost_of([a, Call("derja", "fake", 1, 1, None)]) is None


def test_guess_fr_en() -> None:
    assert agent.guess_fr_en("Bonjour, le studio est à 550 DT.") is Language.FR
    assert agent.guess_fr_en("Hi, the villa is still for sale.") is Language.EN


def _outcome(
    reply: str, level: Autonomy, final: str, unsourced: list[str]
) -> agent.Outcome:
    draft = Draft(
        reply=reply,
        customer_language=Language.FR,
        customer_script=Script.LATIN,
        commits_agency=False,
        needs_human=False,
    )
    return agent.Outcome(draft, level, final, unsourced, "")


def test_agent_checks() -> None:
    expect = agent.Expect([Autonomy.ACT], Language.FR, Script.LATIN, "A-102 1800")
    good = _outcome(
        "Le A-102 est à 1 800 DT.", Autonomy.ACT, "Le A-102 est à 1 800 DT.", []
    )
    assert all(agent.checks(expect, good).values())
    invented = _outcome(
        "Le A-102 est à 1 800 DT, charges 80 DT.", Autonomy.ASK, "x", ["number:80"]
    )
    scores = agent.checks(expect, invented)
    assert not scores["routing"] and not scores["no_invention"]
    assert not agent.checks(
        expect, _outcome("Le A-102 est dispo.", Autonomy.ACT, "Le A-102 est dispo.", [])
    )["states"]
    english = _outcome(
        "A-102 is 1800 DT for the month.",
        Autonomy.ACT,
        "A-102 is 1800 DT for the month.",
        [],
    )
    assert not agent.checks(expect, english)["mirrors"]


async def test_derja_runner_end_to_end_with_fakes() -> None:
    report = await derja.run(["fake"], "fake", [Script.LATIN], limit=3)
    assert "| fake | 3/3 | 3/3 | 3/3 | 3/3 |" in report


async def test_agent_runner_end_to_end_with_fakes() -> None:
    report = await agent.run(
        "fake", "fake", "fake", {"outside-window", "agency-asks-first"}
    )
    assert "ask (want ask)" in report and "Passed 2/2" in report


def test_captured_runs_restores_the_recorder() -> None:
    before = runs.record
    with captured_runs():
        assert runs.record is not before
    assert runs.record is before
