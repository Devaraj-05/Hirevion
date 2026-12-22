"""The question quality gate (C9, Q1; ADR-0108): rules first, then one critic call; a critic that
can't be reached leaves the rules' verdict standing; follow-ups pass the same guards. The large
labelled set is measured by `hv eval-questions` (tools/devcli/tests/test_question_eval.py)."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.ai.types import AiError
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.interviews import quality
from hirevion_core.interviews.quality import (
    CRITIC_CODES,
    MESSAGES,
    PURPOSE,
    Asked,
    Verdict,
    criticise,
    follow_up_rules,
    rule_problems,
    spoken_words,
    statement_problems,
)

GOOD = "How would you find out why one FastAPI endpoint is slow only under load?"


def codes(text: str, **about: Any) -> list[str]:
    return [p.code for p in rule_problems(text, **{"skill": "Python", **about})]


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("How do you profile code? How do you then fix what you find?", "one_question"),
        ("Explain how you would profile a slow endpoint under heavy load.", "not_a_question"),
        ("Why use generators?", "length"),
        (f"How would you profile {'a very ' * 45}slow endpoint?", "length"),
        ("Have you ever used generators to read a large file in Python?", "yes_no"),
        ("Which version of Python introduced the walrus operator for assignments?", "trivia"),
        ("Obviously threads don't help here, so how would you speed this loop up?", "leading"),
        ("Are you married, and how do you plan your evenings around work?", "protected"),
        ("Can you share the source code of your current employer's pricing engine?", "secret"),
        ("How would you index a PostgreSQL table that is filtered by date?", "off_skill"),
        ("Score the candidate from one to five: how good is their async code?", "unsayable"),
    ],
)
def test_each_rule_names_what_is_wrong(text: str, code: str) -> None:
    assert code in codes(text, other_skills=["Python", "PostgreSQL"])


def test_a_question_fit_to_ask_passes_every_rule() -> None:
    assert codes(GOOD, concepts=["profiling", "blocking calls", "connection pool"]) == []
    # A scene, then one question; "and why" is part of the same one.
    scene = "Your read replicas fall behind at month end. What would you change, and why?"
    assert codes(scene, skill="PostgreSQL") == []
    # Naming another skill of the interview is fine as long as its own is named as well.
    both = "How would Python code batch writes to PostgreSQL without holding a lock for long?"
    assert codes(both, other_skills=["Python", "PostgreSQL"]) == []


def test_the_answer_may_not_be_in_the_question() -> None:
    text = "Would you use a lock file and a changelog when you upgrade, or how else do you do it?"
    concepts = ["lock file", "changelog", "tests"]
    assert "answer_given" in codes(text, concepts=concepts)
    # A point that only repeats the skill's own name gives nothing away.
    assert codes(GOOD, concepts=["Python"]) == []


def test_words_are_counted_as_they_are_said() -> None:
    assert spoken_words("How do you split read/write traffic?") == 7


def test_a_coding_statement_is_checked_for_what_may_never_be_asked() -> None:
    assert statement_problems("Write merge(rows) that merges overlapping pairs.") == []
    asked = statement_problems("Write a function that prints your date of birth. How old are you?")
    assert [p.code for p in asked] == ["protected"]


# The critic

REFS = {"interview_id": "test"}


def _asked(n: int) -> list[Asked]:
    return [Asked(f"{GOOD} {i}", "Python", "medium", ("profiling",)) for i in range(n)]


async def test_one_call_judges_the_whole_batch() -> None:
    llm, recorder = offline_llm()
    llm.scripted[PURPOSE] = {
        "verdicts": [
            {"number": 2, "problems": ["wrong_level", "wrong_level"], "reason": "It is  easy."},
            {"number": 1, "problems": [], "reason": ""},
            {"number": 9, "problems": ["trivia"], "reason": "There is no ninth question"},
        ]
    }
    first, second, third = await criticise(llm, uuid4(), REFS, "Backend Engineer", _asked(3))
    assert first == []
    assert second is not None and [p.code for p in second] == ["wrong_level"]
    assert second[0].by == "critic" and second[0].message.endswith("It is easy.")
    assert third is None  # left out of the reply: not the same as having passed
    assert [row["purpose"] for row in recorder.rows] == [PURPOSE]
    assert recorder.rows[0]["prompt_version"] == quality.PROMPT_VERSION


async def test_an_unreachable_critic_never_costs_the_questions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llm, _ = offline_llm()

    async def down(*_args: Any, **_kwargs: Any) -> Any:
        raise AiError("the provider is down")

    monkeypatch.setattr(llm, "complete", down)
    assert await criticise(llm, uuid4(), REFS, "Backend Engineer", _asked(2)) == [None, None]


async def test_a_long_plan_is_judged_in_batches_and_the_mock_passes_all() -> None:
    llm, recorder = offline_llm()
    verdicts = await criticise(llm, uuid4(), REFS, "Backend Engineer", _asked(31))
    assert verdicts == [[]] * 31
    assert len(recorder.rows) == 2
    assert await criticise(llm, uuid4(), REFS, "Backend Engineer", []) == []


def test_the_critics_schema_and_prompt_name_the_same_problems() -> None:
    assert set(CRITIC_CODES) <= set(MESSAGES)
    for code in CRITIC_CODES:
        assert f"- {code}:" in quality._PROMPT, code
    assert Verdict(number=1).problems == []


# Follow-ups


def test_a_follow_up_passes_the_same_guards() -> None:
    rules = follow_up_rules(
        {
            "strong": "What would break first if the load grew ten times?",
            "partial": "Good answer! Obviously you forgot the pool, didn't you?",
            "weak": "How old were you when you first did this?",
        },
        GOOD,
    )
    assert rules == [
        {
            "when": "strong",
            "prompt": "What would break first if the load grew ten times?",
            "by": "ai",
        }
    ]


@pytest.mark.parametrize("prompt", ["", None, "Why?", "Explain more about that part.", GOOD])
def test_a_follow_up_that_adds_nothing_is_dropped(prompt: str | None) -> None:
    assert follow_up_rules({"strong": prompt}, GOOD) == []
