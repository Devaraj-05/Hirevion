"""A coding question's tests and accepted approaches (C9, Q13; ADR-0142): recipes, comparing
answers, the checks nothing gets past, and the AI's kits on the mock profile."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.coding import cases as c
from hirevion_core.coding.kits import (
    Approach,
    KitCase,
    KitContent,
    RunnerAway,
    WrittenKit,
    check,
    content_of,
    faults,
    text_key,
    write,
)
from hirevion_core.coding.starters import Named, Record, Signature
from hirevion_core.evaluation.offline import offline_llm

from .coding_runner import LocalRunner

SORTED = Signature(
    function="biggest", parameters=[Named(name="numbers", type="list<int>")], returns="int"
)
QUESTION: dict[str, Any] = {
    "skill": "Python",
    "level": "easy",
    "languages": ["python"],
    "query": False,
    "signature": SORTED.model_dump(),
    "tables": [],
    "starter_code": {"python": "def biggest(numbers):\n    pass\n"},
    "concepts": [],
}


def approach(code: str, name: str = "One pass") -> Approach:
    return Approach(name=name, how="Look at each number.", time="O(n)", space="O(1)", solution=code)


GOOD = approach("def biggest(numbers):\n    return max(numbers, default=0)\n")
SLOW = approach(
    "def biggest(numbers):\n    return sorted(numbers)[-1] if numbers else 0\n", "Sort them"
)


def case(name: str, kind: str, args: list[Any], expected: Any = ...) -> KitCase:
    known = expected is not ...
    return KitCase(
        name=name,
        kind=kind,  # type: ignore[arg-type]
        args=args,
        expected=expected if known else None,
        known=known,
    )


def kit(**changes: Any) -> KitContent:
    fields: dict[str, Any] = {
        "signature": SORTED,
        "approaches": [GOOD, SLOW],
        "cases": [
            case("The example", "visible", [[1, 5, 2]], 5),
            case("Negative numbers", "hidden", [[-4, -2]], -2),
            case("At the start", "hidden", [[9, 1]], 9),
            case("Nothing", "edge", [[]], 0),
            case("Many", "large", [{"$make": "ints", "count": 5000, "max": 99999}]),
        ],
        "random_inputs": [[{"$make": "ints", "count": [1, 30], "min": -50, "max": 50}]],
        **changes,
    }
    return KitContent(**fields)


def test_a_recipe_makes_the_same_values_every_time_and_others_with_a_shift() -> None:
    recipe = {"$make": "ints", "count": 50, "min": 1, "max": 9, "seed": 3}
    assert c.expand([recipe]) == c.expand([recipe])
    assert c.expand([recipe], 1) != c.expand([recipe])
    assert all(1 <= n <= 9 for n in c.expand(recipe))
    assert c.expand({"$make": "range", "count": 3, "min": 5}) == [5, 6, 7]
    assert c.expand({"$make": "repeat", "count": 2, "value": [1]}) == [[1], [1]]
    assert len(c.expand({"$make": "text", "count": 9, "letters": "ab"})) == 9
    assert c.expand({"$make": "ints", "count": 9, "max": 99, "sorted": True}) == sorted(
        c.expand({"$make": "ints", "count": 9, "max": 99})
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"$make": "nothing"},
        {"$make": "ints", "count": 10**9},
        {"$make": "ints", "count": 5, "min": 0, "max": 2, "unique": True},
        {"$make": "strings", "count": 100_000, "length": 1000},
    ],
)
def test_a_recipe_that_cannot_be_made_is_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(c.BadCase):
        c.expand(bad)


def test_answers_are_compared_as_answers_not_as_text() -> None:
    assert c.same(0.1 + 0.2, 0.3) and not c.same(0.31, 0.3)
    assert c.same(3, 3.0) and c.same(1, True) and not c.same("1", 1)
    assert c.same([[1, 2], [3, 4]], [[3, 4], [1, 2]], any_order=True)
    assert not c.same([2, 1], [1, 2]) and not c.same([1, 1, 2], [1, 2, 2], any_order=True)
    assert c.same({"a": [1]}, {"a": [1.0]}) and not c.same({"a": 1}, {"b": 1})
    assert not c.same(None, 0) and not c.same(None, [])
    assert c.digest([3, 1.0], any_order=True) == c.digest([1, 3.0], any_order=True)
    assert c.digest([3, 1]) != c.digest([1, 3])


async def test_a_kit_is_ready_only_when_every_approach_passes_every_test() -> None:
    checked, problems = await check(LocalRunner(), kit(), QUESTION)
    assert problems == []
    large = checked.cases[-1]
    assert large.known and isinstance(large.expected, int)  # the approaches worked it out
    assert checked.case_ms >= 1_000


async def test_a_wrong_approach_a_wrong_test_and_a_disagreement_are_found() -> None:
    wrong = approach("def biggest(numbers):\n    return numbers[0] if numbers else 0\n", "First")
    _, problems = await check(LocalRunner(), kit(approaches=[GOOD, wrong]), QUESTION)
    assert any("“First” gives 1" in p and "not 5" in p for p in problems)
    assert any("disagree on a random input" in p for p in problems)
    mistaken = [*kit().cases[:4], case("A wrong test", "hidden", [[7, 8]], 7)]
    _, problems = await check(LocalRunner(), kit(cases=mistaken), QUESTION)
    assert any("A wrong test" in p for p in problems)
    broken = approach("def biggest(numbers)\n    return 1\n", "Broken")
    _, problems = await check(LocalRunner(), kit(approaches=[broken]), QUESTION)
    assert any("“Broken” doesn't run" in p for p in problems)


async def test_nothing_is_ready_without_the_sandbox() -> None:
    with pytest.raises(RunnerAway):
        await check(LocalRunner(away=True), kit(), QUESTION)


def test_a_kit_with_faults_is_refused_before_anything_runs() -> None:
    assert faults(kit(), QUESTION) == []
    few = faults(kit(cases=[case("Only", "visible", [[1]], 1)]), QUESTION)
    assert any("hidden" in f for f in few) and any("edge" in f for f in few)
    same_answer = [
        case(str(n), kind, [[n]], 1)
        for n, kind in enumerate(["visible", "hidden", "hidden", "edge"])
    ]
    assert any("always returns" in f for f in faults(kit(cases=same_answer), QUESTION))
    wrong_type = [*kit().cases, case("Text", "hidden", [["a"]], 1)]
    assert any("Text" in f and "int" in f for f in faults(kit(cases=wrong_type), QUESTION))
    other = {**QUESTION, "starter_code": {"python": "def largest(numbers):\n    pass\n"}}
    assert any("no function named biggest" in f for f in faults(kit(), other))
    twice = [*kit().cases, case("Again", "hidden", [[9, 1]], 9)]
    assert any("there twice" in f for f in faults(kit(cases=twice), QUESTION))


def test_what_the_question_fixed_wins_over_what_the_ai_says() -> None:
    written = WrittenKit(
        signature=Signature(function="other", parameters=[], returns="int"),
        approaches=[GOOD],
        cases=[
            {"name": "One", "kind": "visible", "args": "[[1]]", "expected": "1"},  # type: ignore[list-item]
        ],
    )
    content = content_of(written, QUESTION)
    assert content.signature is not None and content.signature.function == "biggest"
    written.cases[0].args = "[[1]"
    with pytest.raises(ValueError, match="isn't JSON"):
        content_of(written, QUESTION)


MERGE = (
    "Write merge_intervals(rows) that merges overlapping [start, end] pairs and returns them "
    "sorted. Example: [[1, 3], [2, 6], [8, 9]] gives [[1, 6], [8, 9]]."
)


async def test_the_mock_writes_a_kit_that_passes_for_a_function_and_for_a_query() -> None:
    question = {
        **QUESTION,
        "starter_code": {},
        "signature": Signature(
            function="merge_intervals",
            parameters=[Named(name="rows", type="list<list<int>>")],
            returns="list<list<int>>",
        ).model_dump(),
    }
    runner = LocalRunner()
    content, problems, model = await write(
        offline_llm()[0], runner, uuid4(), uuid4(), MERGE, question
    )
    assert problems == [] and content is not None and model
    assert [a.time for a in content.approaches] == ["O(n log n)", "O(n^2)"]
    assert {case.kind for case in content.cases} == {"visible", "hidden", "edge", "large"}
    # No job ever carries a right answer.
    assert all("expected" not in job.model_dump_json() for job in runner.jobs)

    orders = Record(
        name="orders",
        fields=[
            Named(name="id", type="int"),
            Named(name="customer_id", type="int"),
            Named(name="ordered_at", type="date"),
        ],
    )
    query = {
        **QUESTION,
        "query": True,
        "signature": None,
        "tables": [orders.model_dump()],
        "starter_code": {},
        "languages": ["sql"],
    }
    content, problems, _ = await write(
        offline_llm()[0], LocalRunner(), uuid4(), uuid4(), "Write one query", query
    )
    assert problems == [] and content is not None and content.any_order


async def test_a_kit_that_never_passes_waits_for_a_person() -> None:
    runner = LocalRunner()
    content, problems, _ = await write(
        offline_llm()[0], runner, uuid4(), uuid4(), "Something the mock can't solve", QUESTION
    )
    assert problems and content is None


def test_a_question_is_known_by_its_words() -> None:
    assert text_key("Write  a\nfunction") == text_key("write a function")
    assert text_key("Write a function") != text_key("Write a query")
    assert json.dumps(QUESTION)
