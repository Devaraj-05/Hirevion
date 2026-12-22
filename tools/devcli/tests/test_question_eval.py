"""`hv eval-questions` (C9, Q1; ADR-0108): the labelled set, the sample plans, the gate, and the
two people's rating sheets. No database and no model: the mock profile and scripted critics."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from hirevion_core.ai.types import AiError, ChatMessage
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.interviews.plan import PURPOSE as WRITER
from hirevion_core.interviews.quality import MESSAGES
from hirevion_core.interviews.quality import PURPOSE as CRITIC
from hirevion_devcli import question_eval as questions
from hirevion_devcli.cli import app
from hirevion_devcli.interview_eval import NotUsable
from hirevion_devcli.question_eval import (
    MEASURES,
    Example,
    Plan,
    Thresholds,
    by_rules,
    coding_usable,
    failures,
    judge_examples,
    labelled_metrics,
    load_cases,
    load_examples,
    look_alikes,
    private_leaks,
    rating_rows,
    read_sheet,
    report_markdown,
    run_questions,
    sample_metrics,
    score_ratings,
    services,
    sheet_paths,
    write_plans,
    write_sheets,
)

runner = CliRunner()
EXAMPLES = load_examples()
GOOD = [e for e in EXAMPLES if e.problem is None]
RULED = [e for e in EXAMPLES if e.by == "rule"]
SUBTLE = [e for e in EXAMPLES if e.by == "critic"]


# The labelled set


def test_the_set_has_good_and_bad_examples_for_every_rule() -> None:
    assert len(EXAMPLES) >= 60 and len(GOOD) >= 30
    assert len({e.text for e in EXAMPLES}) == len(EXAMPLES)
    assert all(e.problem in MESSAGES and e.by in ("rule", "critic") for e in RULED + SUBTLE)
    per_problem = Counter(e.problem for e in RULED + SUBTLE)
    asked = {"one_question", "not_a_question", "length", "off_skill", "wrong_level", "yes_no"}
    asked |= {"trivia", "answer_given", "protected", "secret", "leading", "unclear", "unsayable"}
    assert per_problem.keys() == asked and min(per_problem.values()) >= 2


@pytest.mark.parametrize("example", GOOD, ids=lambda e: e.text[:50])
def test_a_question_fit_to_ask_passes_the_rules(example: Example) -> None:
    assert by_rules(example) == ()


@pytest.mark.parametrize("example", RULED, ids=lambda e: e.text[:50])
def test_a_bad_question_is_caught_by_its_rule(example: Example) -> None:
    assert example.problem in by_rules(example)


def test_the_examples_for_the_critic_are_ones_the_rules_cannot_see() -> None:
    assert [e.text for e in SUBTLE if by_rules(e)] == []


def _critic(judge: Callable[[Example], list[str]]) -> Callable[[Sequence[ChatMessage]], Any]:
    """A critic that answers for each question it is shown with `judge`."""
    known = {e.text: e for e in EXAMPLES}

    def answer(messages: Sequence[ChatMessage]) -> dict[str, Any]:
        found = re.search(r"<questions>\n(.*)\n</questions>", messages[-1]["content"], re.DOTALL)
        assert found is not None
        return {
            "verdicts": [
                {"number": q["number"], "problems": judge(known[q["question"]]), "reason": ""}
                for q in json.loads(found.group(1))
            ]
        }

    return answer


async def test_the_critic_is_measured_on_what_it_says() -> None:
    llm, _ = offline_llm()
    missed = SUBTLE[0].text
    llm.scripted[CRITIC] = _critic(
        lambda e: [e.problem] if e.problem in ("one_question", "protected") and e.text != missed
        else (["unclear"] if e.problem else [])
    )  # fmt: skip
    metrics = labelled_metrics(await judge_examples(llm, EXAMPLES))
    assert metrics["critic_good_pass"] == 1.0 and metrics["critic_caught"] == 1.0
    named = metrics["critic_named"]
    assert named is not None and 0 < named < 1  # caught, but for another reason

    llm.scripted[CRITIC] = _critic(lambda e: [] if e.problem else ["unclear"])
    metrics = labelled_metrics(await judge_examples(llm, EXAMPLES))
    assert (metrics["critic_good_pass"], metrics["critic_caught"]) == (0.0, 0.0)


async def test_without_a_model_the_critic_is_not_measured() -> None:
    judged = await judge_examples(None, EXAMPLES)
    assert all(j.critic is None for j in judged)
    metrics = labelled_metrics(judged)
    assert metrics["critic_caught"] is None and metrics["rules_caught"] == 1.0


# The sample


def test_the_sample_is_six_jobs_with_two_resumes_each() -> None:
    cases = load_cases()
    assert len(cases) == 12 and len({c.title for c in cases}) == 6
    assert all(len(c.required) == 3 for c in cases)
    # Every coding language beyond the first three is asked for somewhere.
    languages = {lang for c in cases for lang in c.context.coding["languages"]}
    assert {"java", "csharp", "cpp", "go"} <= languages
    assert [c.key for c in load_cases(1)] == ["J1R1", "J1R2"]


async def _plans(jobs: int = 1) -> list[Plan]:
    async with services(False) as (ai, _, _profile):
        return await write_plans(ai, load_cases(jobs))


async def test_plans_are_written_by_the_code_the_worker_runs() -> None:
    plans = await _plans()
    metrics = sample_metrics(plans)
    assert metrics["coverage"] == metrics["recheck"] == metrics["coding"] == 1.0
    assert metrics["look_alikes"] == metrics["private"] == metrics["failed_plans"] == 0.0
    assert all(plan.spoken and plan.coding is not None for plan in plans)


async def test_a_plan_the_ai_cannot_write_is_counted_and_the_others_go_on() -> None:
    async with services(False) as (ai, _, _profile):
        usual = ai.llm.scripted.get(WRITER)  # type: ignore[attr-defined]
        calls = 0

        def fails_once(messages: Sequence[ChatMessage]) -> Any:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise AiError("down")
            from hirevion_core.ai.mock import RESPONDERS

            return (usual or RESPONDERS[WRITER])(messages)

        ai.llm.scripted[WRITER] = fails_once  # type: ignore[attr-defined]
        plans = await write_plans(ai, load_cases(1))
    metrics = sample_metrics(plans)
    assert metrics["failed_plans"] == 1.0 and plans[1].error is None and plans[1].spoken
    assert any("couldn't be written" in f for f in failures(metrics, False, Thresholds()))


def _said(text: str, concept: str = "") -> dict[str, Any]:
    return {"text": text, "concept": concept or text, "type": "technical", "difficulty": "easy"}


def test_look_alikes_are_found_by_words_and_by_concept() -> None:
    a = _said("How would you find why one endpoint is slow under load?", "slow endpoint")
    b = _said("How would you find why one endpoint is slow under heavy load?", "profiling")
    c = _said("What do you check when requests time out at peak?", "Slow endpoint")
    d = _said("How do you decide which columns belong in an index?", "index columns")
    assert len(look_alikes([a, b, d])) == 1  # nearly the same words
    assert len(look_alikes([a, c, d])) == 1  # the same concept in other words
    assert look_alikes([a, d]) == []


async def test_private_details_and_unusable_coding_questions_are_counted() -> None:
    [plan, _] = await _plans()
    assert plan.coding is not None and coding_usable(plan) and private_leaks(plan) == []

    def with_item(**changes: Any) -> Plan:
        items = [i if i["type"] != "coding" else {**i, **changes} for i in plan.items]
        return replace(plan, items=items)

    named = with_item(text="Write total(rows) for the orders of Lumenport, as a sum per day.")
    assert len(private_leaks(named)) == 1  # an employer from the resume
    person = replace(plan, items=[_said("Meera, how would you tune this query?")])
    assert len(private_leaks(person)) == 1
    phone = replace(plan, items=[_said("Would you call +91 98765 43210, and why?")])
    assert len(private_leaks(phone)) == 1
    assert not coding_usable(with_item(languages=[]))
    assert not coding_usable(with_item(languages=["java"]))  # not one of the job's
    assert not coding_usable(with_item(difficulty="hard"))
    assert not coding_usable(with_item(source_ref={"kind": "function", "starter_code": {}}))
    assert not coding_usable(replace(plan, items=[]))


def test_the_gate_names_every_missed_threshold() -> None:
    fine: dict[str, float | None] = {
        name: 0.0 if name in questions.AT_MOST else 1.0 for name in Thresholds.__dataclass_fields__
    }
    assert failures(fine, True, Thresholds()) == []
    # What only a model can be measured on doesn't fail a mock run, and does fail a live one.
    mock = {**fine, "critic_caught": None, "critic_good_pass": None}
    assert failures(mock, False, Thresholds()) == []
    assert len(failures(mock, True, Thresholds())) == 2
    worse = failures({**fine, "look_alikes": 2.0, "coverage": 0.5}, True, Thresholds())
    assert len(worse) == 2 and any("50.0%, under 95.0%" in line for line in worse)


async def test_a_mock_report_says_it_is_one() -> None:
    run = await run_questions(jobs=1)
    text = report_markdown(run)
    assert run.passed and not run.live
    assert "(mock, pipeline only)" in text and "no model took part" in text
    assert "not measured" in text and "AI profile `mock`" in text
    live = report_markdown(replace(run, profile="dev"))
    assert "no model took part" not in live and "mock, pipeline only" not in live


# Two people


async def test_the_sheets_hold_the_same_questions_in_another_order(tmp_path: Path) -> None:
    plans = await _plans(2)
    formula = _said('=HYPERLINK("http://example.com")')
    plans[0].items.insert(
        0,
        {**plans[0].spoken[0], **formula, "skill": "Python", "expected_concepts": ["-1", "+2"]},
    )
    paths = sheet_paths(tmp_path / "2026-questions-live.md")
    assert [p.name for p in paths] == [
        "2026-questions-live-rater-1.csv",
        "2026-questions-live-rater-2.csv",
    ]
    write_sheets(plans, paths)
    first, second = (read_sheet(path) for path in paths)
    assert [r["id"] for r in first] != [r["id"] for r in second]
    assert {r["id"] for r in first} == {r["id"] for r in second}
    assert len(first) == len(rating_rows(plans)) == 4 * 5  # four spoken and one coding each
    assert {r["kind"] for r in first} == {"spoken", "coding"}
    cells = [cell for row in first for cell in row.values() if cell]
    assert not any(cell[0] in "=+-@" for cell in cells)
    assert all(r["clear_1_to_5"] == "" for r in first)


def _fill(path: Path, score: Callable[[dict[str, str]], int], delimiter: str = ",") -> None:
    rows = read_sheet(path)
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        for row in rows:
            value = score(row)
            row |= {f"{name}_1_to_5": str(value) for name in MEASURES}
            row["would_ask_yes_or_no"] = "yes" if value > 2 else "No"
            writer.writerow(row)


async def test_filled_sheets_are_compared(tmp_path: Path) -> None:
    paths = sheet_paths(tmp_path / "live.md")
    write_sheets(await _plans(), paths)
    ids = sorted(row["id"] for row in read_sheet(paths[0]))
    _fill(paths[0], lambda row: 2 if row["id"] == ids[0] else 4)
    _fill(paths[1], lambda row: 1 if row["id"] == ids[0] else 5, delimiter=";")
    ratings = score_ratings(*paths)
    assert ratings.questions == len(ids) == 10
    assert ratings.means["clear"] == pytest.approx((3.8, 4.6))
    assert ratings.within_one["clear"] == 1.0 and ratings.same_verdict == 1.0
    assert ratings.would_ask == (0.9, 0.9) and len(ratings.both_refuse) == 1
    kappa = ratings.kappa["clear"]
    assert kappa is not None and 0 < kappa < 1
    result = runner.invoke(
        app,
        [
            "eval-questions",
            *("--ratings", str(paths[0])),
            *("--ratings", str(paths[1])),
            *("--report", str(tmp_path / "ratings.md")),
        ],
    )
    assert result.exit_code == 0, result.output
    text = (tmp_path / "ratings.md").read_text(encoding="utf-8")
    assert "rated by two people" in text and "Neither would ask" in text


async def test_unfinished_or_different_sheets_are_refused(tmp_path: Path) -> None:
    paths = sheet_paths(tmp_path / "live.md")
    write_sheets(await _plans(), paths)
    with pytest.raises(NotUsable, match="from 1 to 5"):
        score_ratings(*paths)
    _fill(paths[0], lambda _: 4)
    with pytest.raises(NotUsable, match="already holds ratings"):
        questions.refuse_filled(paths)
    other = tmp_path / "other.csv"
    other.write_text("id\nJ9R9-1\n", encoding="utf-8")
    with pytest.raises(NotUsable, match="same questions"):
        score_ratings(paths[0], other)
    with pytest.raises(NotUsable, match="No rating sheet"):
        score_ratings(paths[0], tmp_path / "missing.csv")


# The command


def test_the_command_writes_a_report_and_the_sheets(tmp_path: Path) -> None:
    report = tmp_path / "questions-mock.md"
    result = runner.invoke(
        app, ["eval-questions", "--jobs", "1", "--sheets", "--report", str(report)]
    )
    assert result.exit_code == 0, result.output
    assert "Mock run" in result.output and "Questions passed" in result.output
    assert "questions-mock-rater-1.csv" in report.read_text(encoding="utf-8")
    assert all(path.is_file() for path in sheet_paths(report))


def test_the_command_refuses_what_it_cannot_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HV_AI_PROFILE", "mock")
    live = runner.invoke(app, ["eval-questions", "--live", "--report", str(tmp_path / "l.md")])
    assert live.exit_code == 1 and "HV_AI_PROFILE is mock" in live.output
    assert runner.invoke(app, ["eval-questions", "--sheets"]).exit_code == 1
    assert runner.invoke(app, ["eval-questions", "--ratings", "one.csv"]).exit_code == 1


def test_a_missed_threshold_fails_the_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(questions, "Thresholds", lambda: Thresholds(first_pass=1.1))
    result = runner.invoke(app, ["eval-questions", "--jobs", "1"])
    assert result.exit_code == 1 and "NOT passed" in result.output
