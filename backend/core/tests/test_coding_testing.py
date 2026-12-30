"""Running an answer's tests (ADR-0141): a test that ran out of time gets a second try with twice
the time, so that a busy machine costs nobody a test; code that never ends still fails it."""

from __future__ import annotations

from hirevion_core.coding.kits import Approach, KitCase, KitContent
from hirevion_core.coding.sandbox.jobs import CASE_MS_DEFAULT, CaseResult, Job, RunResult
from hirevion_core.coding.starters import Named, Signature
from hirevion_core.coding.testing import run_cases

CONTENT = KitContent(
    signature=Signature(
        function="double", parameters=[Named(name="value", type="int")], returns="int"
    ),
    approaches=[Approach(name="Add", how="Add it.", time="O(1)", space="O(1)", solution="x")],
    cases=[
        KitCase(name="One", kind="visible", args=[1], expected=2),
        KitCase(name="Two", kind="hidden", args=[2], expected=4),
        KitCase(name="Three", kind="hidden", args=[3], expected=6),
    ],
)


class Slow:
    """Out of time for 2 at the first try, and always for 3."""

    def __init__(self) -> None:
        self.jobs: list[Job] = []

    async def run(self, job: Job, *, wait: float) -> RunResult:
        self.jobs.append(job)
        late = {3} if len(self.jobs) > 1 else {2, 3}
        return RunResult(
            status="ran",
            cases=[
                CaseResult(status="timeout")
                if value in late
                else CaseResult(status="ok", value=value * 2)
                for [value] in job.cases
            ],
        )


async def test_a_test_out_of_time_is_tried_once_more_with_twice_the_time() -> None:
    runner = Slow()
    report = await run_cases(runner, CONTENT, 1, language="python", code="x")
    assert [case.status for case in report.cases] == ["passed", "passed", "timeout"]
    assert [job.cases for job in runner.jobs] == [[[1], [2], [3]], [[2], [3]]]
    assert runner.jobs[1].case_ms == CASE_MS_DEFAULT * 2
    assert runner.jobs[0].id != runner.jobs[1].id


async def test_a_candidate_who_waits_for_the_examples_gets_the_first_answer() -> None:
    runner = Slow()
    await run_cases(runner, CONTENT, 1, language="python", code="x", urgent=True)
    assert len(runner.jobs) == 1
