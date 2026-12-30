"""Correct, partially correct or incorrect (C9, Q14; ADR-0142): the rule, what counts as a small
repair, and a score that never contradicts the verdict."""

from __future__ import annotations

import random

import pytest

from hirevion_core.coding.testing import CaseReport, TestReport, untested
from hirevion_core.coding.verdict import BANDS, Result, decide, fit, lifted, small
from hirevion_core.evaluation.coding import CRITERIA, WEIGHTS, weighted


def report(passed: int, failed: int, *, edge_passed: int = 0, large_failed: int = 0) -> TestReport:
    cases = [CaseReport(name=f"p{n}", kind="hidden", status="passed") for n in range(passed)]
    cases += [CaseReport(name=f"f{n}", kind="hidden", status="wrong") for n in range(failed)]
    cases += [CaseReport(name=f"e{n}", kind="edge", status="passed") for n in range(edge_passed)]
    cases += [CaseReport(name=f"l{n}", kind="large", status="timeout") for n in range(large_failed)]
    return TestReport(
        status="ran",
        cases=cases,
        passed=sum(case.status == "passed" for case in cases),
        total=len(cases),
    )


BROKEN = TestReport(status="compile_error", error="SyntaxError", total=4)


def verdict(tests: TestReport, **reading: object) -> tuple[str, str]:
    given: dict[str, object] = {
        "correctness": 9.0,
        "breaks_ordinary": False,
        "traced_right": True,
        "supported": True,
        **reading,
    }
    found = decide(tests=tests, **given)  # type: ignore[arg-type]
    return found.result, found.code


@pytest.mark.parametrize(
    ("tests", "expected"),
    [
        (report(4, 0, edge_passed=2), ("correct", "all_passed")),
        (report(4, 0, large_failed=1), ("partially_correct", "some_failed")),
        (report(3, 2), ("partially_correct", "some_failed")),
        (report(2, 2), ("incorrect", "most_failed")),
        (report(0, 4), ("incorrect", "most_failed")),
        (BROKEN, ("incorrect", "does_not_run")),
    ],
)
def test_the_tests_decide_whatever_the_ai_reads(
    tests: TestReport, expected: tuple[str, str]
) -> None:
    assert verdict(tests, correctness=10.0) == expected
    assert verdict(tests, correctness=0.0, breaks_ordinary=True, supported=False) == expected


def test_a_small_repair_makes_code_that_does_not_run_partly_right_never_right() -> None:
    assert verdict(BROKEN, repaired=report(4, 0)) == ("partially_correct", "repaired")
    assert verdict(BROKEN, repaired=report(1, 3)) == ("incorrect", "does_not_run")
    assert verdict(BROKEN, repaired=untested("busy")) == ("incorrect", "does_not_run")


def test_without_tests_the_reading_decides_and_says_so() -> None:
    away = untested("runner_away")
    assert verdict(away) == ("correct", "reads_right")
    assert verdict(away, correctness=4.0, breaks_ordinary=True) == (
        "partially_correct",
        "reads_partly",
    )
    assert verdict(away, correctness=1.0) == ("incorrect", "reads_wrong")
    assert verdict(away, supported=False) == ("not_enough", "unclear")
    assert verdict(away, traced_right=False) == ("not_enough", "unclear")
    assert (
        decide(
            tests=away, correctness=9, breaks_ordinary=False, traced_right=True, supported=True
        ).basis
        == "reading"
    )


def test_a_slip_is_small_and_a_new_solution_is_not() -> None:
    code = "def f(items):\n    for item in items\n        print(item)\n    return math.sqrt(4)\n"
    assert small(code, code.replace("in items\n", "in items:\n"))
    assert small(code, "import math\n" + code.replace("in items\n", "in items:\n"))
    assert not small(code, code)
    assert not small(
        code,
        "def f(items):\n    seen = {}\n    for item in items:\n        seen[item] = 1\n"
        "    total = sum(seen.values())\n    return total if total > 3 else None\n",
    )


@pytest.mark.parametrize("result", ["correct", "partially_correct", "incorrect"])
def test_the_score_always_lies_in_the_verdicts_band(result: Result) -> None:
    rng = random.Random(7)  # noqa: S311
    low, high = BANDS[result]
    for _ in range(500):
        scores = {name: round(rng.uniform(0, 10), 1) for name in CRITERIA}
        fitted = fit(scores, WEIGHTS, result)
        points = weighted(fitted, WEIGHTS) * 10
        assert low <= points + 1e-9 and points <= high + 1e-9
        assert all(0 <= value <= 10 for value in fitted.values())
        if low <= weighted(scores, WEIGHTS) * 10 <= high:
            assert fitted == scores  # what already agrees is left alone


def test_the_tests_measure_correctness_and_edge_cases() -> None:
    given = {"correctness": 9.0, "edge_cases": 1.0, "approach": 5.0}
    assert lifted(given, report(3, 1, edge_passed=2)) == {
        "correctness": 7.5,
        "edge_cases": 10.0,
        "approach": 5.0,
    }
    assert lifted(given, BROKEN)["correctness"] == 0.0
    assert lifted(given, untested("busy")) == given
