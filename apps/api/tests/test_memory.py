"""Memory's pure rules: no database, no model."""

import math
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from dar_api.modules.memory.context import FactLine, Recalled, assemble
from dar_api.modules.memory.documents import (
    AddLine,
    EditRejected,
    RemoveLine,
    UpdateLine,
    apply_edit,
    check_path,
)
from dar_api.modules.memory.embeddings import FakeEmbedder, Purpose, gemini_text
from dar_api.modules.memory.facts import Current, Decision, Proposal, decide
from dar_api.modules.memory.normalise import normalise
from dar_api.modules.memory.recall import fuse

T0 = datetime(2026, 12, 1, tzinfo=UTC)
LATER = T0 + timedelta(days=3)


# Normaliser


@pytest.mark.parametrize(
    ("typed", "folded"),
    [
        ("3andi", "andi"),  # 3 is ain; the doubled vowel it leaves folds away
        ("7aja", "haja"),
        ("9ahwa", "qahwa"),
        ("5ir", "khir"),
        ("so2al", "soal"),
        ("BARRRCHA", "barcha"),
        ("Café à La Marsa", "cafe a la marsa"),
    ],
)
def test_arabizi_and_latin_spellings_fold_together(typed: str, folded: str) -> None:
    assert normalise(typed) == folded


def test_numbers_keep_their_digits() -> None:
    assert normalise("budget 350000 dt, S+2") == "budget 350000 dt s 2"


def test_arabic_letter_forms_diacritics_and_tatweel_are_unified() -> None:
    assert normalise("أنا") == normalise("انا") == normalise("إنا") == "انا"
    assert normalise("مدرسة") == "مدرسه"
    assert normalise("على") == "علي"
    assert normalise("شُقَّة") == normalise("شقة")
    assert normalise("جـــميل") == "جميل"


# Facts


def _proposal(
    value: object, *, at: datetime = LATER, conf: float = 0.9, pinned: bool = False
) -> Proposal:
    return Proposal(value=value, confidence=conf, valid_from=at, pinned=pinned)


def test_a_first_value_is_added() -> None:
    assert decide(None, _proposal(350_000)) is Decision.ADD


def test_a_new_value_supersedes_the_current_one() -> None:
    current = Current(350_000, T0, pinned=False)
    assert decide(current, _proposal(400_000)) is Decision.SUPERSEDE


def test_the_same_value_again_is_ignored() -> None:
    assert decide(Current(350_000, T0, False), _proposal(350_000)) is Decision.IGNORE


def test_the_agent_never_overwrites_a_pinned_value() -> None:
    assert decide(Current(350_000, T0, True), _proposal(400_000)) is Decision.IGNORE


def test_staff_overwrite_the_agent_and_each_other() -> None:
    assert (
        decide(Current(350_000, T0, False), _proposal(400_000, pinned=True))
        is Decision.SUPERSEDE
    )
    assert (
        decide(Current(350_000, T0, True), _proposal(400_000, pinned=True))
        is Decision.SUPERSEDE
    )


def test_staff_confirming_the_agents_value_pins_it() -> None:
    assert (
        decide(Current(350_000, T0, False), _proposal(350_000, pinned=True))
        is Decision.SUPERSEDE
    )


def test_a_low_confidence_guess_is_ignored() -> None:
    assert decide(None, _proposal(350_000, conf=0.3)) is Decision.IGNORE
    assert decide(Current(1, T0, False), _proposal(2, conf=0.3)) is Decision.IGNORE


def test_an_older_message_processed_late_does_not_overwrite_a_newer_value() -> None:
    current = Current(400_000, LATER, pinned=False)
    assert decide(current, _proposal(350_000, at=T0)) is Decision.IGNORE


# Documents

RULES = "agency/rules.md"


def test_paths_name_subjects_by_id_only() -> None:
    check_path(RULES)
    check_path(f"customers/{uuid.uuid4()}/profile.md")
    check_path("agency/playbooks/first-viewing.md")
    for bad in (
        "customers/sami-ben-ali/profile.md",
        "customers/+21620123456/profile.md",
        "agency/../secrets.md",
        "notes.md",
    ):
        with pytest.raises(EditRejected):
            check_path(bad)


def test_a_line_is_added_under_its_heading_creating_the_heading_once() -> None:
    body = apply_edit(
        "",
        AddLine(
            op="add", path=RULES, heading="Viewings", line="Confirm the day before"
        ),
    )
    body = apply_edit(
        body, AddLine(op="add", path=RULES, heading="Money", line="Deposit is 2 months")
    )
    body = apply_edit(
        body,
        AddLine(
            op="add", path=RULES, heading="Viewings", line="- No viewings on Sunday"
        ),
    )
    assert body == (
        "## Viewings\n- Confirm the day before\n- No viewings on Sunday\n\n## Money\n- Deposit is 2 months\n"
    )


def test_update_and_remove_change_only_a_line_that_is_there_once() -> None:
    body = "## Viewings\n- Confirm the day before\n- No viewings on Sunday\n"
    updated = apply_edit(
        body,
        UpdateLine(
            op="update",
            path=RULES,
            old="No viewings on Sunday",
            new="No viewings on Sunday or Friday noon",
        ),
    )
    assert "- No viewings on Sunday or Friday noon" in updated
    removed = apply_edit(
        updated, RemoveLine(op="remove", path=RULES, old="Confirm the day before")
    )
    assert removed == "## Viewings\n- No viewings on Sunday or Friday noon\n"
    with pytest.raises(EditRejected, match="not found"):
        apply_edit(body, RemoveLine(op="remove", path=RULES, old="Never said this"))
    with pytest.raises(EditRejected, match="more than once"):
        apply_edit(
            "## A\n- x1\n## B\n- x1\n", RemoveLine(op="remove", path=RULES, old="x1")
        )


def test_a_duplicate_line_is_refused() -> None:
    with pytest.raises(EditRejected, match="already there"):
        apply_edit(
            "## A\n- same\n", AddLine(op="add", path=RULES, heading="B", line="same")
        )


def test_a_document_cannot_grow_past_its_cap() -> None:
    body = "## A\n" + "".join(f"- {'x' * 290} {i}\n" for i in range(27))
    with pytest.raises(EditRejected, match="longer than"):
        apply_edit(body, AddLine(op="add", path=RULES, heading="A", line="y" * 290))


# Recall


def test_fusion_rewards_agreement_between_the_two_lists() -> None:
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    fused = fuse([[a, b, c], [c, d, a]])
    assert [i for i, _ in fused][:2] == [a, c]  # in both lists beats top of one
    assert fused[0][1] == pytest.approx(1 / 61 + 1 / 63)
    assert {i for i, _ in fused} == {a, b, c, d}


async def test_the_fake_embedder_is_deterministic_and_unit_length() -> None:
    fake = FakeEmbedder()
    [one, again, other, empty] = await fake.embed(
        ["chqa s+3 marsa", "chqa s+3 marsa", "villa", ""], Purpose.DOCUMENT
    )
    assert one == again and one != other
    assert math.isclose(math.sqrt(sum(v * v for v in one)), 1.0)
    assert math.isclose(math.sqrt(sum(v * v for v in empty)), 1.0)


def test_gemini_queries_and_passages_are_prefixed_differently() -> None:
    assert gemini_text("s+3", Purpose.QUERY).startswith("task: search result | query:")
    assert gemini_text("s+3", Purpose.DOCUMENT).startswith("title: none | text:")


# Context


def _fact(predicate: str, value: object) -> FactLine:
    return FactLine(predicate, value, T0, "message", pinned=False)


def _recalled(body: str) -> Recalled:
    return Recalled(body, T0, "message", uuid.UUID(int=7))


def test_the_block_is_in_cache_order_and_items_are_dated_and_sourced() -> None:
    block = assemble(
        rules="- Deposit is 2 months",
        style="- Short, warm, in the customer's script",
        profile="Wants to rent near the lycée.",
        facts=[_fact("budget_max", 1200)],
        recalled=[_recalled("bghit chqa fil marsa")],
    )
    order = [
        "## Agency rules",
        "## Agency style",
        "## Customer profile",
        "## What we know now",
        "## Recalled from earlier",
    ]
    positions = [block.index(title) for title in order]
    assert positions == sorted(positions)
    assert "- budget_max: 1200 (since 2026-12-01, from message)" in block
    assert f"- [2026-12-01, message {uuid.UUID(int=7)}] bghit chqa fil marsa" in block


def test_the_static_prefix_is_identical_whatever_the_speaker() -> None:
    a = assemble(rules="r", style="s", profile="A", facts=[], recalled=[])
    b = assemble(
        rules="r",
        style="s",
        profile="B",
        facts=[_fact("x", 1)],
        recalled=[_recalled("y")],
    )
    prefix = "## Agency rules\nr\n\n## Agency style\ns\n"
    assert a.startswith(prefix) and b.startswith(prefix)


def test_the_budget_drops_recall_first_and_is_never_exceeded() -> None:
    recalled = [_recalled(f"item {i} " + "x" * 80) for i in range(50)]
    facts = [_fact(f"p{i}", i) for i in range(5)]
    budget = 1200
    block = assemble(
        rules="- rule",
        style="- style",
        profile="profile line",
        facts=facts,
        recalled=recalled,
        budget_chars=budget,
    )
    assert len(block) <= budget
    assert all(f"- p{i}:" in block for i in range(5))  # facts outrank recall
    assert "item 0 " in block and "item 49 " not in block  # best-ranked recall kept


def test_rules_and_style_are_kept_whole_even_over_budget() -> None:
    block = assemble(
        rules="r" * 500, style="s", profile="p", facts=[], recalled=[], budget_chars=100
    )
    assert "r" * 500 in block and "## Customer profile" not in block
