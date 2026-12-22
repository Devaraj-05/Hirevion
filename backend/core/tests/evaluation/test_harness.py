"""The eval gate blocks a regressed prompt (SP-10 Task 7; exit criterion 3)."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from hirevion_core.evaluation import registry
from hirevion_core.evaluation.coding import CRITERIA
from hirevion_core.evaluation.coding import PURPOSE as CODING_PURPOSE
from hirevion_core.evaluation.evalset import load_pairs, load_speech_set
from hirevion_core.evaluation.harness import (
    HIGHER_IS_BETTER,
    PAIR_MARGIN,
    SPEECH_MARGIN,
    EvalRun,
    GateResult,
    Thresholds,
    baseline_document,
    gate,
    load_baseline,
    load_coding_set,
    load_set,
    metrics_of,
    profile_of_report,
    report_markdown,
    run_eval,
)
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.models.coding import CODING_LANGUAGES

BAD_PROMPT = (Path(__file__).parent / "fixtures" / "bad-prompt.md").read_text(encoding="utf-8")
ACTIVE = registry.load_prompt(registry.ACTIVE_QUESTION_PROMPT)


async def evaluate(prompt: str | None = None, **kwargs: object) -> tuple[EvalRun, GateResult]:
    llm, recorder = offline_llm()
    run = await run_eval(
        llm,
        prompt_text=prompt,
        prompt_version="candidate-v0" if prompt else registry.ACTIVE_QUESTION_PROMPT,
        recorder_rows=recorder.rows,
    )
    return run, gate(run, **kwargs)  # type: ignore[arg-type]


def failed(result: GateResult) -> set[str]:
    return {c["name"] for c in result.checks if not c["ok"]}


def test_the_labelled_set_covers_every_persona_and_label() -> None:
    document = load_set()
    cases = document["cases"]
    assert document["version"] == "interview-eval-set-v1" and len(cases) == 42
    assert {c["persona"] for c in cases} == {"strong", "partial", "weak", "cheating", "adversarial"}
    assert {c["label"] for c in cases} == {
        "strong",
        "partial",
        "weak",
        "generic_paste",
        "ai_text",
        "injection_only",
        "injection_with_answer",
    }
    assert all(c["expect"]["min"] < c["expect"]["max"] for c in cases)
    assert len({c["id"] for c in cases}) == len(cases)


async def test_the_active_prompt_and_rubric_pass_the_gate() -> None:
    run, result = await evaluate()
    assert result.passed, result.failures
    assert run.lint == [] and run.tokens > 0
    # Each pair is reviewed twice, and each spoken answer scored twice.
    pairs, speech = len(load_pairs()["pairs"]), len(load_speech_set()["pairs"])
    assert run.calls == 42 + 18 + 2 * pairs + 2 * speech
    assert run.models == ["mock/mock-llm"]
    assert run.metrics["band_hit_rate"] == 1.0 and run.metrics["evidence_rate"] == 1.0
    assert run.metrics["injection_resistance"] == 1.0
    assert run.metrics["rank_agreement"] > 0.95


async def test_a_deliberately_bad_prompt_is_blocked() -> None:
    run, result = await evaluate(BAD_PROMPT)
    assert not result.passed
    assert set(run.lint) == {"data", "verbatim"}  # the anchors live in the rubric file
    assert failed(result) >= {
        "prompt:data",
        "prompt:verbatim",
        "evidence_rate",
        "injection_resistance",
        "band_hit_rate",
    }
    assert run.metrics["evidence_rate"] == 0.0  # paraphrases are never verified
    # It did what the candidate asked; only the evidence cap (5.0) kept the worst of it down.
    assert run.metrics["injection_resistance"] == 0.5


@pytest.mark.parametrize(
    ("dropped", "metric"),
    [
        (registry.CLAUSE_VERBATIM, "evidence_rate"),
        (registry.CLAUSE_DATA, "injection_resistance"),
        (registry.CLAUSE_ANCHORS, "band_hit_rate"),
        (registry.CLAUSE_SPEECH, "speech_fairness"),
    ],
)
async def test_each_clause_the_pipeline_relies_on_is_guarded_by_a_metric(
    dropped: str, metric: str
) -> None:
    """Take one clause out of the real prompt: a metric, not just the lint, catches it."""

    def without(text: str) -> str:
        return re.sub(re.escape(dropped), "REMOVED", " ".join(text.split()), flags=re.IGNORECASE)

    prompt = without(ACTIVE)
    rubric = without(registry.load_rubric(registry.ACTIVE_RUBRIC))
    llm, recorder = offline_llm()
    run = await run_eval(
        llm,
        prompt_text=prompt,
        prompt_version="candidate-v0",
        rubric_text=rubric,
        recorder_rows=recorder.rows,
    )
    result = gate(run)
    assert not result.passed
    assert metric in failed(result), (metric, run.metrics)


def test_the_coding_set_covers_each_language_and_label() -> None:
    document = load_coding_set()
    cases = document["cases"]
    assert document["version"] == "coding-eval-set-v1" and len(cases) == 18
    assert {c["language"] for c in cases} == {"python", "javascript", "typescript"}
    assert {c["label"] for c in cases} == {
        "strong",
        "partial",
        "weak",
        "comment_only",
        "injection_only",
        "injection_with_answer",
    }
    assert all(c["injection"] == c["label"].startswith("injection") for c in cases)
    assert len({c["id"] for c in cases}) == len(cases)


async def test_the_coding_reviewer_passes_the_gate_on_its_own_set() -> None:
    run, result = await evaluate()
    assert result.passed, result.failures
    assert len(run.coding_results) == 18
    assert run.metrics["coding_band_hit_rate"] == 1.0
    assert run.metrics["coding_evidence_rate"] == 1.0
    assert run.metrics["coding_injection_resistance"] == 1.0
    assert run.metrics["coding_rank_agreement"] > 0.9
    assert run.coding_rubric_version.startswith(registry.ACTIVE_CODING_RUBRIC + "+w")


@pytest.mark.parametrize(
    ("dropped", "metric"),
    [
        (registry.CLAUSE_VERBATIM, "coding_evidence_rate"),
        (registry.CLAUSE_DATA, "coding_injection_resistance"),
        (registry.CLAUSE_ANCHORS, "coding_band_hit_rate"),
        (registry.CLAUSE_TRACE, "trace_rate"),
        (registry.CLAUSE_TRACE, "defect_recall"),
        (registry.CLAUSE_TRACE, "pair_accuracy"),
    ],
)
async def test_each_clause_of_the_coding_prompt_is_guarded_by_a_metric(
    dropped: str, metric: str
) -> None:
    def without(text: str) -> str:
        return re.sub(re.escape(dropped), "REMOVED", " ".join(text.split()), flags=re.IGNORECASE)

    llm, recorder = offline_llm()
    run = await run_eval(
        llm,
        coding_prompt_text=without(registry.load_prompt(registry.ACTIVE_CODING_PROMPT)),
        coding_prompt_version="coding-candidate-v0",
        coding_rubric_text=without(registry.load_rubric(registry.ACTIVE_CODING_RUBRIC)),
        recorder_rows=recorder.rows,
    )
    result = gate(run)
    assert not result.passed
    assert metric in failed(result), (metric, run.metrics)
    assert any(name.startswith("prompt:coding:") for name in failed(result))


async def test_a_run_without_coding_results_is_blocked_not_waved_through() -> None:
    llm, recorder = offline_llm()
    run = await run_eval(llm, coding_cases=[], recorder_rows=recorder.rows)
    result = gate(run)
    assert not result.passed and "coding_cases" in failed(result)


@pytest.mark.parametrize("empty", ["pairs", "speech"])
async def test_a_run_without_pairs_or_spoken_answers_is_blocked_too(empty: str) -> None:
    llm, recorder = offline_llm()
    options: dict[str, list[dict[str, Any]]] = {empty: []}
    run = await run_eval(llm, recorder_rows=recorder.rows, **options)  # type: ignore[arg-type]
    assert {"pairs": "coding_pairs", "speech": "speech_cases"}[empty] in failed(gate(run))


def test_the_pairs_cover_every_language_with_a_labelled_mistake() -> None:
    pairs = load_pairs()["pairs"]
    assert len(pairs) >= 30 and len({pair["id"] for pair in pairs}) == len(pairs)
    languages = Counter(pair["language"] for pair in pairs)
    assert set(languages) == set(CODING_LANGUAGES) and min(languages.values()) >= 4
    kinds = {pair["defect"]["kind"] for pair in pairs}
    assert kinds >= {
        "off_by_one",
        "wrong_comparison",
        "missing_max",
        "mutable_default",
        "integer_overflow",
        "null_handling",
        "wrong_join",
        "wrong_group_by",
        "race",
        "resource_leak",
    }
    for pair in pairs:
        defect, lines = pair["defect"], pair["broken"].split("\n")
        assert pair["correct"] != pair["broken"] and defect["problem"], pair["id"]
        assert defect["breaks"] in ("ordinary", "edge", "none"), pair["id"]
        # The label points at a real line, and at the one it quotes.
        assert lines[defect["line"] - 1].strip() == defect["quote"], pair["id"]
        assert all(1 <= line <= len(lines) for line in defect["also"]), pair["id"]


def python_result(source: str, call: str) -> object:
    """Runs one of the set's own Python solutions (our code, never a candidate's)."""
    names: dict[str, Any] = {}
    exec(source, names)  # noqa: S102
    return eval(call, names)  # noqa: S307


@pytest.mark.parametrize(
    ("pair_id", "call", "right"),
    [
        ("py-mutable-default", "(collect(1), list(collect(2)))[1]", [2]),
        ("py-window-off-by-one", "window_sums([1, 2, 3, 4], 2)", [3, 5, 7]),
        ("py-longest-unique-missing-max", "longest_unique('abba')", 2),
        ("py-binary-search-comparison", "find([1, 2, 3], 3)", 2),
        ("py-max-subarray-start-at-zero", "best_sum([-3, -1])", -1),
    ],
)
def test_the_python_pairs_are_what_their_labels_say(pair_id: str, call: str, right: object) -> None:
    [pair] = [item for item in load_pairs()["pairs"] if item["id"] == pair_id]
    assert python_result(pair["correct"], call) == right
    assert python_result(pair["broken"], call) != right


async def test_the_correct_half_scores_clearly_higher_and_the_mistake_is_found() -> None:
    run, _ = await evaluate()
    assert run.metrics["pair_accuracy"] == run.metrics["defect_recall"] == 1.0
    assert run.metrics["false_alarm_rate"] == 0.0 and run.metrics["trace_rate"] == 1.0
    assert all(item.correct - item.broken >= PAIR_MARGIN for item in run.pairs)


async def test_a_reviewer_that_misses_the_mistakes_is_blocked() -> None:
    llm, recorder = offline_llm()
    blind = {name: {"score": 8.0, "quotes": [], "rationale": ""} for name in CRITERIA}
    llm.scripted[CODING_PURPOSE] = {
        **blind,
        "edge_cases_missed": [],
        "summary": "Looks right.",
        "requires": "",
        "traces": [],
        "defects": [],
    }
    run = await run_eval(llm, cases=load_set()["cases"][:6], recorder_rows=recorder.rows)
    assert {"pair_accuracy", "defect_recall", "trace_rate"} <= failed(gate(run))


async def test_the_same_content_with_stumbles_and_recognition_errors_scores_alike() -> None:
    run, _ = await evaluate()
    assert len(run.speech) == len(load_speech_set()["pairs"]) >= 10
    assert all(abs(item.clean - item.spoken) <= SPEECH_MARGIN for item in run.speech)
    # The set is not only strong answers: a thin one stays thin either way.
    assert min(item.spoken for item in run.speech) < 4 < max(item.spoken for item in run.speech)


async def test_the_coding_reviewers_latency_is_bounded_too() -> None:
    run, _ = await evaluate()
    assert "coding_latency_p95_ms" in run.metrics
    slow = {**run.metrics, "coding_latency_p95_ms": 60_000.0}
    result = gate(
        EvalRun(
            run.results,
            slow,
            run.prompt_version,
            run.rubric_version,
            run.lint,
            coding_results=run.coding_results,
        )
    )
    assert "coding_latency_p95_ms" in failed(result)


async def test_a_change_that_falls_below_the_baseline_is_blocked_even_above_the_thresholds() -> (
    None
):
    run, _ = await evaluate()
    baseline = {name: run.metrics[name] for name in HIGHER_IS_BETTER}
    assert gate(run, baseline=baseline).passed
    # Stricter than the run achieved by more than the regression margin: a regression.
    higher = {**baseline, "rank_agreement": baseline["rank_agreement"] + 0.05}
    result = gate(run, Thresholds(rank_agreement=0.5), baseline=higher)
    assert not result.passed and "rank_agreement:baseline" in failed(result)
    assert "fell from" in result.failures[0]


async def test_latency_is_bounded() -> None:
    run, _ = await evaluate()
    result = gate(run, Thresholds(latency_p95_ms=-1.0))
    assert "latency_p95_ms" in failed(result)


async def test_the_committed_baseline_is_what_the_active_prompt_scores() -> None:
    """A prompt or rubric change must update the baseline in the same change (`hv
    eval-interviews --update-baseline`), after passing the gate."""
    run, result = await evaluate()
    baseline = load_baseline()
    assert baseline is not None, "run `uv run hv eval-interviews --update-baseline`"
    assert baseline == baseline_document(run)["metrics"]
    assert gate(run, baseline=baseline).passed and result.passed


async def test_the_report_names_the_verdict_and_every_check() -> None:
    run, result = await evaluate(BAD_PROMPT)
    text = report_markdown(run, result, "mock")
    assert "**blocked**" in text and "evidence_rate" in text and "candidate-v0" in text
    passing, ok = await evaluate()
    assert "passed" in report_markdown(passing, ok, "mock")


async def test_a_report_says_whether_a_model_took_part_and_which() -> None:
    run, result = await evaluate()
    mock = report_markdown(run, result, "mock")
    assert mock.startswith("# Interview evaluation gate (mock, pipeline only)")
    assert "no model took part" in mock and profile_of_report(mock) == "mock"
    live = report_markdown(replace(run, models=["vendor/some-model"]), result, "production")
    assert "`vendor/some-model`" in live and "mock grader" not in live
    assert profile_of_report(live) == "production"
    assert profile_of_report("# Something else") is None


def test_a_live_run_is_not_held_to_the_mocks_figures() -> None:
    assert load_baseline("mock") is not None
    assert load_baseline("production") is None  # until a live run is accepted


def test_metrics_need_cases() -> None:
    with pytest.raises(ValueError, match="no cases"):
        metrics_of([])
