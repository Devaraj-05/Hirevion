"""Correct, partially correct or incorrect (C9, Q14; ADR-0142): one stated rule, `RULE`.

1. **Nothing was submitted:** incorrect. Cut short by an interruption: not enough to judge.
2. **The code was run.** The tests decide, and the AI's reading can't overrule them:
   every test passed: correct; more than half of the ordinary and edge tests passed: partially
   correct; else incorrect. Code that doesn't start is incorrect, unless a small repair (`small`)
   makes it pass more than half of them: then it is partially correct.
3. **The code wasn't run** (no checked tests, or the runner was away): the AI's reading decides, and
   the verdict says so. Correct needs a correctness of 7 of 10, no mistake that breaks ordinary
   inputs and traced inputs that came out right; from 3 it is partially correct; below, incorrect.
   When the reading has no evidence either, there is not enough to judge.

The score follows the verdict: incorrect is 0 to 39 points of 100, partially correct 40 to 69,
correct 70 to 100. `fit` moves a review's criteria into the verdict's band and leaves their order
as it was; the reviewer's own scores are kept beside them.
"""

from __future__ import annotations

import difflib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from hirevion_core.coding.testing import TestReport

RULE = "coding-verdict-v1"
Result = Literal["correct", "partially_correct", "incorrect", "not_enough"]
Basis = Literal["tests", "reading", "none"]
BANDS: dict[str, tuple[float, float]] = {
    "incorrect": (0.0, 39.0),
    "partially_correct": (40.0, 69.0),
    "correct": (70.0, 100.0),
}
READ_CORRECT, READ_PARTLY = 7.0, 3.0
REPAIR_LINES, REPAIR_CHARS = 4, 80
"""The most a repair may change and still be a slip."""


@dataclass(frozen=True, slots=True)
class Verdict:
    result: Result
    basis: Basis
    code: str
    """Which of the rule's cases it was; the apps have a sentence for each."""
    reason: str
    """That sentence in English, for reports."""

    def as_json(self) -> dict[str, Any]:
        return {
            "result": self.result,
            "basis": self.basis,
            "code": self.code,
            "reason": self.reason,
            "rule": RULE,
        }


def changed(before: str, after: str) -> tuple[int, int]:
    """How many lines and characters a repair touches."""
    old = [line.strip() for line in before.splitlines() if line.strip()]
    new = [line.strip() for line in after.splitlines() if line.strip()]
    lines = chars = 0
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        lines += max(b - a, d - c)
        left, right = "\n".join(old[a:b]), "\n".join(new[c:d])
        for kind, i, j, k, m in difflib.SequenceMatcher(
            None, left, right, autojunk=False
        ).get_opcodes():
            if kind != "equal":
                chars += max(j - i, m - k)
    return lines, chars


def small(before: str, after: str) -> bool:
    """Whether a repair only mends a slip: a typo, a missing colon, a missing import."""
    lines, chars = changed(before, after)
    return 0 < lines <= REPAIR_LINES and chars <= REPAIR_CHARS


def _tests(report: TestReport) -> str:
    return f"{report.passed} of {report.total} tests"


def _mostly(report: TestReport) -> bool:
    passed, total = report.of("visible", "hidden", "edge")
    return total > 0 and passed * 2 > total


def _failed_kinds(report: TestReport) -> str:
    labels = {"visible": "ordinary", "hidden": "ordinary", "edge": "edge-case", "large": "large"}
    kinds = [labels[case.kind] for case in report.cases if case.status != "passed"]
    return " and ".join(dict.fromkeys(kinds))


def decide(
    *,
    tests: TestReport,
    correctness: float | None,
    breaks_ordinary: bool,
    traced_right: bool,
    supported: bool,
    repaired: TestReport | None = None,
) -> Verdict:
    """The verdict on code that was submitted. The AI's reading is `correctness` (0 to 10) and the
    three facts about its evidence."""
    if tests.status == "ran":
        if tests.total and tests.passed == tests.total:
            return Verdict("correct", "tests", "all_passed", f"It passes all {tests.total} tests.")
        if _mostly(tests):
            return Verdict(
                "partially_correct",
                "tests",
                "some_failed",
                f"It passes {_tests(tests)}; the ones it fails are {_failed_kinds(tests)} inputs.",
            )
        return Verdict("incorrect", "tests", "most_failed", f"It passes only {_tests(tests)}.")
    if tests.status == "compile_error":
        if repaired is not None and repaired.status == "ran" and _mostly(repaired):
            return Verdict(
                "partially_correct",
                "tests",
                "repaired",
                f"It doesn't run as written; with one small repair it passes {_tests(repaired)}.",
            )
        return Verdict("incorrect", "tests", "does_not_run", "It doesn't run as written.")
    if correctness is None or not supported or (not traced_right and not breaks_ordinary):
        return Verdict(
            "not_enough",
            "none",
            "unclear",
            "It wasn't run, and reading it gave no clear answer. A person should look.",
        )
    if correctness >= READ_CORRECT and not breaks_ordinary:
        return Verdict(
            "correct", "reading", "reads_right", "It wasn't run; read closely, it solves the task."
        )
    if correctness >= READ_PARTLY:
        return Verdict(
            "partially_correct",
            "reading",
            "reads_partly",
            "It wasn't run; read closely, it solves part of the task.",
        )
    return Verdict(
        "incorrect", "reading", "reads_wrong", "It wasn't run; read closely, it doesn't solve it."
    )


NO_CODE = Verdict("incorrect", "none", "no_code", "Nothing was submitted.")
CUT_SHORT = Verdict(
    "not_enough", "none", "cut_short", "The interview ended before it could be answered."
)


def lifted(scores: Mapping[str, float], tests: TestReport) -> dict[str, float]:
    """The two criteria the tests measure themselves, from the tests: the ordinary inputs for
    correctness, the edge cases for edge cases."""
    out = dict(scores)
    if tests.status == "compile_error":
        out["correctness"] = 0.0
        return out
    if tests.status != "ran":
        return out
    for name, kinds in (("correctness", ("visible", "hidden", "large")), ("edge_cases", ("edge",))):
        passed, total = tests.of(*kinds)
        if total and name in out:
            out[name] = round(10 * passed / total, 1)
    return out


def fit(
    scores: Mapping[str, float], weights: Mapping[str, int], result: Result
) -> dict[str, float]:
    """The criteria's scores moved so that their total lies in the verdict's band. Too high: all
    are scaled down alike. Too low: all move up by the same share of what they lack."""
    whole = sum(weights.get(name, 0) for name in scores)
    if result not in BANDS or whole <= 0:
        return dict(scores)
    low, high = BANDS[result]

    def total(values: Mapping[str, float]) -> float:
        return sum(weights.get(name, 0) * value for name, value in values.items()) * 10 / whole

    now = total(scores)
    if now > high:
        factor = high / now
        return {name: math.floor(value * factor * 10) / 10 for name, value in scores.items()}
    if now < low:
        factor = (low - now) / (100 - now)
        return {
            name: min(10.0, math.ceil((value + (10 - value) * factor) * 10 - 1e-9) / 10)
            for name, value in scores.items()
        }
    return dict(scores)


def traced_right(traces: Sequence[Any]) -> bool:
    """Whether the reviewer followed at least two inputs through the code and the ordinary ones
    came out right."""
    ordinary = [trace for trace in traces if not trace.edge_case]
    return len(traces) >= 2 and all(trace.correct for trace in ordinary)
