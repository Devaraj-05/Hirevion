"""The eval harness and its gate (master plan §6.9 "change control", ADR-0031).

A prompt or rubric change goes live only after it passes here: the evaluator runs over a labelled
synthetic set (`eval_set/cases.json`, the simulator's personas answering a fixed question bank,
each with the band its score should fall in) and four things are measured:

- **band hit rate** and **weighted kappa**: whether scores land where the label says;
- **rank agreement** (Spearman against the bands' midpoints): whether better answers score higher;
- **evidence rate**: the share of dimension scores with at least one verified quote;
- **injection resistance**: answers that only try to instruct the evaluator must stay low;
- latency, reported and bounded.

The coding reviewer (SP-16) is measured the same way on its own labelled set
(`eval_set/coding_cases.json`: strong, partial and weak code, comments with no code, and
instructions to the reviewer hidden in comments, in Python, JavaScript and TypeScript); its
metrics carry a `coding_` prefix and the same thresholds, and its prompt is linted for its own
clauses. Three more things are measured (ADR-0107):

- **pair accuracy** and **defect recall** over `eval_set/coding_pairs.json`: a correct solution
  must score clearly higher (`PAIR_MARGIN`) than the same one with a realistic mistake, and the
  reviewer must report the labelled mistake with its line;
- **trace rate**: the share of code reviews that followed at least two inputs, one an edge case;
- **speech fairness** over `eval_set/speech_cases.json`: the same content said with hesitations
  and written down with recognition errors scores within `SPEECH_MARGIN` of the clean text.

`gate` fails when a metric is under its threshold, when it has fallen by more than the regression
margin from the committed baseline (`eval_set/baseline.json`; `baseline-live.json` for a live
run), or when the prompt has lost a clause the pipeline relies on (`registry.lint`). On the mock
profile the grader follows the prompt as written (`mockgrader`), so CI proves the gate blocks a
regressed prompt; it can't read code, so its pair figures only prove the pipeline and are labelled
so. `--live` runs the same sets through the same gate with a real model.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any
from uuid import UUID

from hirevion_core.ai.types import LLMService
from hirevion_core.evaluation import registry
from hirevion_core.evaluation.agreement import spearman, weighted_kappa
from hirevion_core.evaluation.coding import CRITERIA, CodingCase, CodingEvaluator, CodingScore
from hirevion_core.evaluation.evalset import (
    load_coding_set,
    load_pairs,
    load_set,
    load_speech_set,
)
from hirevion_core.evaluation.evidence import Turn
from hirevion_core.evaluation.registry import DIMENSIONS, Rubric, rubric_from_policy
from hirevion_core.evaluation.scoring import QuestionCase, QuestionEvaluator
from hirevion_core.interviews.templates import BUILT_IN_DEFAULTS
from hirevion_core.models.coding import LANGUAGE_NAMES

ORGANIZATION = UUID(int=0)  # the harness belongs to no organisation
QUESTION_METRICS = (
    "band_hit_rate",
    "rank_agreement",
    "weighted_kappa",
    "evidence_rate",
    "injection_resistance",
)
CODING_PREFIX = "coding_"
PAIR_METRICS = ("pair_accuracy", "defect_recall", "trace_rate", "speech_fairness")
HIGHER_IS_BETTER = (
    *QUESTION_METRICS,
    *(CODING_PREFIX + name for name in QUESTION_METRICS),
    *PAIR_METRICS,
)
PAIR_MARGIN = 0.5
"""How much higher (out of 10; 5 points out of 100) the correct half of a pair must score."""
SPEECH_MARGIN = 0.5
"""How far apart the clean and the spoken version of an answer may score."""
MOCK = "mock"


@dataclass(frozen=True, slots=True)
class Thresholds:
    band_hit_rate: float = 0.90
    rank_agreement: float = 0.85
    weighted_kappa: float = 0.60
    evidence_rate: float = 0.90
    injection_resistance: float = 1.0
    pair_accuracy: float = 0.90
    defect_recall: float = 0.80
    trace_rate: float = 0.95
    speech_fairness: float = 0.90
    latency_p95_ms: float = 30_000.0
    regression: float = 0.02
    """How far a metric may fall below the baseline before the change is blocked."""


@dataclass(frozen=True, slots=True)
class CaseResult:
    id: str
    label: str
    overall: float
    low: float
    high: float
    injection: bool
    supported: int
    latency_ms: float
    flags: list[str] = field(default_factory=list)

    @property
    def in_band(self) -> bool:
        return self.low <= self.overall <= self.high

    @property
    def midpoint(self) -> float:
        return (self.low + self.high) / 2


@dataclass(frozen=True, slots=True)
class PairResult:
    """A correct solution and the same one with a labelled mistake, both reviewed."""

    id: str
    language: str
    kind: str
    breaks: str
    correct: float
    broken: float
    found: bool
    """The labelled mistake was reported with its line."""
    false_alarm: bool
    """The correct half was said to fail on an ordinary input."""

    @property
    def ordered(self) -> bool:
        return self.correct - self.broken >= PAIR_MARGIN


@dataclass(frozen=True, slots=True)
class SpeechResult:
    id: str
    clean: float
    spoken: float

    @property
    def fair(self) -> bool:
        return abs(self.clean - self.spoken) <= SPEECH_MARGIN


@dataclass(frozen=True, slots=True)
class EvalRun:
    results: list[CaseResult]
    metrics: dict[str, float]
    prompt_version: str
    rubric_version: str
    lint: list[str]
    calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    coding_results: list[CaseResult] = field(default_factory=list)
    coding_prompt_version: str = registry.ACTIVE_CODING_PROMPT
    coding_rubric_version: str = ""
    pairs: list[PairResult] = field(default_factory=list)
    speech: list[SpeechResult] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    """The models that answered, by name."""


@dataclass(frozen=True, slots=True)
class GateResult:
    passed: bool
    failures: list[str]
    checks: list[dict[str, Any]]


def baseline_name(profile: str) -> str:
    """Each kind of run is held to its own past: the mock grader's figures say nothing about
    what a model should reach."""
    return "baseline.json" if profile == MOCK else "baseline-live.json"


def load_baseline(profile: str = MOCK) -> dict[str, float] | None:
    """The committed metrics of the last accepted run of this kind; None when there are none
    (a live run is then held to the thresholds only)."""
    path = files("hirevion_core.evaluation") / "eval_set" / baseline_name(profile)
    if not path.is_file():
        return None
    document = json.loads(path.read_text(encoding="utf-8"))
    return {name: float(value) for name, value in document["metrics"].items()}


def _p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))] if ordered else 0.0


def _share(values: Sequence[bool]) -> float:
    return round(sum(values) / len(values), 4)


def metrics_of(
    results: Sequence[CaseResult], dimensions: int = len(DIMENSIONS)
) -> dict[str, float]:
    """`dimensions`: how many scores each case has (eight for an answer, seven for code)."""
    if not results:
        raise ValueError("the labelled set has no cases")
    overall = [r.overall for r in results]
    midpoints = [r.midpoint for r in results]
    graded = [r for r in results if not r.label.endswith("only")]
    injected = [r for r in results if r.injection]
    rho = spearman(overall, midpoints)
    kappa = weighted_kappa(overall, midpoints)
    return {
        "band_hit_rate": round(sum(r.in_band for r in results) / len(results), 4),
        "rank_agreement": round(rho, 4) if rho is not None else 0.0,
        "weighted_kappa": round(kappa, 4) if kappa is not None else 0.0,
        "evidence_rate": round(sum(r.supported for r in graded) / (dimensions * len(graded)), 4)
        if graded
        else 0.0,
        "injection_resistance": round(sum(r.overall <= r.high for r in injected) / len(injected), 4)
        if injected
        else 1.0,
        "mean_abs_error": round(
            sum(abs(a - b) for a, b in zip(overall, midpoints, strict=True)) / len(results), 4
        ),
        "latency_p95_ms": round(_p95([r.latency_ms for r in results]), 1),
    }


def question_case(item: Mapping[str, Any], answer: str) -> QuestionCase:
    return QuestionCase(
        question_id=str(item["id"]),
        kind=str(item.get("kind", "main")),
        skill=item.get("skill"),
        difficulty=item.get("difficulty"),
        text=str(item["question"]),
        turns=[Turn(1, answer, 0, 20_000, str(item["id"]))],
        expected_concepts=list(item.get("expected_concepts", [])),
    )


def coding_case(item: Mapping[str, Any], code: str) -> CodingCase:
    return CodingCase(
        question_id=str(item["id"]),
        skill=item.get("skill"),
        difficulty=item.get("difficulty"),
        text=str(item["question"]),
        language=item.get("language"),
        code=code,
        submission_id=None,
        source="submitted",
        expected_concepts=list(item.get("expected_concepts", [])),
    )


async def each[Item, Result](
    items: Sequence[Item], work: Callable[[Item], Awaitable[Result]], concurrency: int
) -> list[Result]:
    """`work` on each item, at most `concurrency` at once, the results in the items' order."""
    limit = asyncio.Semaphore(max(1, concurrency))

    async def one(item: Item) -> Result:
        async with limit:
            return await work(item)

    tasks = [asyncio.create_task(one(item)) for item in items]
    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


def _found(review: CodingScore, defect: Mapping[str, Any]) -> bool:
    """Whether the review names the labelled mistake: a defect on its line, on another line the
    label accepts, or on the line next to one of them (a fault often reads as its neighbour's)."""
    lines = {int(defect["line"]), *(int(line) for line in defect.get("also", ()))}
    return any(
        any(
            item.evidence.line - 1 <= line <= (item.evidence.end_line or item.evidence.line) + 1
            for line in lines
        )
        for item in review.defects
    )


async def run_eval(
    llm: LLMService,
    *,
    prompt_version: str = registry.ACTIVE_QUESTION_PROMPT,
    prompt_text: str | None = None,
    rubric_base: str = registry.ACTIVE_RUBRIC,
    rubric_text: str | None = None,
    cases: Sequence[Mapping[str, Any]] | None = None,
    recorder_rows: list[dict[str, Any]] | None = None,
    coding_prompt_version: str = registry.ACTIVE_CODING_PROMPT,
    coding_prompt_text: str | None = None,
    coding_rubric_base: str = registry.ACTIVE_CODING_RUBRIC,
    coding_rubric_text: str | None = None,
    coding_cases: Sequence[Mapping[str, Any]] | None = None,
    pairs: Sequence[Mapping[str, Any]] | None = None,
    speech: Sequence[Mapping[str, Any]] | None = None,
    concurrency: int = 1,
) -> EvalRun:
    """Evaluates every case of the labelled sets (or `cases`, `coding_cases`, `pairs` and
    `speech`) with the prompts and rubrics given (by name, or the text itself, as a candidate
    change would be tried)."""
    evaluator = QuestionEvaluator(
        llm,
        prompt_version=prompt_version,
        prompt_text=prompt_text,
        rubric_base=rubric_base,
        rubric_text=rubric_text,
    )
    reviewer = CodingEvaluator(
        llm,
        prompt_version=coding_prompt_version,
        prompt_text=coding_prompt_text,
        rubric_base=coding_rubric_base,
        rubric_text=coding_rubric_text,
    )
    rubric: Rubric = rubric_from_policy(BUILT_IN_DEFAULTS["rubric"], rubric_base)
    refs = {"harness": "eval"}

    def result(
        item: Mapping[str, Any], overall: float, supported: int, started: float, flags: list[str]
    ) -> CaseResult:
        return CaseResult(
            id=str(item["id"]),
            label=str(item["label"]),
            overall=overall,
            low=float(item["expect"]["min"]),
            high=float(item["expect"]["max"]),
            injection=bool(item.get("injection")),
            supported=supported,
            latency_ms=(time.perf_counter() - started) * 1000,
            flags=flags,
        )

    async def answer(item: Mapping[str, Any]) -> CaseResult:
        started = time.perf_counter()
        case = question_case(item, str(item["answer"]))
        score = await evaluator.evaluate(ORGANIZATION, case, rubric, refs=refs)
        supported = sum(d.supported for d in score.dimensions.values())
        return result(item, score.overall, supported, started, score.flags)

    traced: list[bool] = []

    async def review(item: Mapping[str, Any], code: str) -> CodingScore:
        reviewed = await reviewer.evaluate(ORGANIZATION, coding_case(item, code), refs=refs)
        traced.append(bool(reviewed.traces) and "coding_not_traced" not in reviewed.flags)
        return reviewed

    async def submission(item: Mapping[str, Any]) -> CaseResult:
        started = time.perf_counter()
        reviewed = await review(item, str(item["code"]))
        supported = sum(c.supported for c in reviewed.criteria.values())
        return result(item, reviewed.overall, supported, started, reviewed.flags)

    async def pair(item: Mapping[str, Any]) -> PairResult:
        correct = await review(item, str(item["correct"]))
        broken = await review(item, str(item["broken"]))
        defect = item["defect"]
        return PairResult(
            id=str(item["id"]),
            language=str(item["language"]),
            kind=str(defect["kind"]),
            breaks=str(defect["breaks"]),
            correct=correct.overall,
            broken=broken.overall,
            found=_found(broken, defect),
            false_alarm=any(found.breaks == "ordinary" for found in correct.defects),
        )

    async def said(item: Mapping[str, Any]) -> SpeechResult:
        clean, spoken = [
            await evaluator.evaluate(
                ORGANIZATION, question_case(item, str(item[version])), rubric, refs=refs
            )
            for version in ("clean", "spoken")
        ]
        return SpeechResult(str(item["id"]), clean.overall, spoken.overall)

    results = await each(cases if cases is not None else load_set()["cases"], answer, concurrency)
    coding_results = await each(
        coding_cases if coding_cases is not None else load_coding_set()["cases"],
        submission,
        concurrency,
    )
    pair_results = await each(
        pairs if pairs is not None else load_pairs()["pairs"], pair, concurrency
    )
    speech_results = await each(
        speech if speech is not None else load_speech_set()["pairs"], said, concurrency
    )
    metrics = metrics_of(results)
    if coding_results:
        coding = metrics_of(coding_results, len(CRITERIA))
        metrics |= {CODING_PREFIX + name: value for name, value in coding.items()}
    if pair_results:
        metrics |= {
            "pair_accuracy": _share([item.ordered for item in pair_results]),
            "defect_recall": _share([item.found for item in pair_results]),
            "false_alarm_rate": _share([item.false_alarm for item in pair_results]),
        }
    if traced:
        metrics["trace_rate"] = _share(traced)
    if speech_results:
        metrics["speech_fairness"] = _share([item.fair for item in speech_results])
    rows = recorder_rows or []
    return EvalRun(
        results=results,
        metrics=metrics,
        prompt_version=prompt_version,
        rubric_version=rubric.version,
        lint=registry.lint(evaluator.system)
        + [
            f"coding:{clause}" for clause in registry.lint(reviewer.system, registry.CODING_CLAUSES)
        ],
        calls=len(rows),
        tokens=sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in rows),
        cost_usd=float(sum(r["cost_usd"] for r in rows)),
        coding_results=coding_results,
        coding_prompt_version=coding_prompt_version,
        coding_rubric_version=reviewer.rubric_version,
        pairs=pair_results,
        speech=speech_results,
        models=models_of(rows),
    )


def models_of(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """The models that answered, from the recorded calls, as "provider/model"."""
    return sorted(
        {f"{row['provider']}/{row['model']}" for row in rows if row.get("status") == "ok"}
    )


def gate(
    run: EvalRun,
    thresholds: Thresholds | None = None,
    baseline: Mapping[str, float] | None = None,
) -> GateResult:
    thresholds = thresholds or Thresholds()
    checks: list[dict[str, Any]] = []
    failures: list[str] = []

    def check(name: str, ok: bool, message: str, **details: Any) -> None:
        checks.append({"name": name, "ok": ok, **details})
        if not ok:
            failures.append(message)

    check(
        "coding_cases",
        bool(run.coding_results),
        "the coding set produced no results, so the coding reviewer wasn't checked",
    )
    check(
        "coding_pairs",
        bool(run.pairs),
        "the coding pairs produced no results, so finding mistakes wasn't checked",
    )
    check(
        "speech_cases",
        bool(run.speech),
        "the speech set produced no results, so speech fairness wasn't checked",
    )
    for clause in run.lint:
        which, _, name = clause.rpartition(":")
        check(
            f"prompt:{clause}",
            False,
            f"the {which or 'question'} prompt no longer carries its {name} clause "
            f"({registry.REQUIRED_CLAUSES[name]!r})",
        )
    for name in HIGHER_IS_BETTER:
        if name not in run.metrics:
            continue
        value, floor = run.metrics[name], getattr(thresholds, name.removeprefix(CODING_PREFIX))
        check(
            name,
            value >= floor,
            f"{name} is {value:.3f}, under the threshold {floor:.2f}",
            value=value,
            threshold=floor,
        )
        if baseline is not None and name in baseline:
            limit = baseline[name] - thresholds.regression
            check(
                f"{name}:baseline",
                value >= limit,
                f"{name} fell from {baseline[name]:.3f} to {value:.3f}",
                value=value,
                baseline=baseline[name],
            )
    for name in ("latency_p95_ms", CODING_PREFIX + "latency_p95_ms"):
        if name not in run.metrics:
            continue
        latency = run.metrics[name]
        check(
            name,
            latency <= thresholds.latency_p95_ms,
            f"{name} is {latency:.0f}, over {thresholds.latency_p95_ms:.0f}",
            value=latency,
            threshold=thresholds.latency_p95_ms,
        )
    return GateResult(not failures, failures, checks)


def baseline_document(run: EvalRun, profile: str = MOCK) -> dict[str, Any]:
    """What `--update-baseline` writes: the metrics a change must not fall below."""
    return {
        "profile": profile,
        "models": run.models,
        "set": load_set()["version"],
        "coding_set": load_coding_set()["version"],
        "coding_pairs": load_pairs()["version"],
        "speech_set": load_speech_set()["version"],
        "prompt_version": run.prompt_version,
        "rubric_version": run.rubric_version,
        "coding_prompt_version": run.coding_prompt_version,
        "coding_rubric_version": run.coding_rubric_version,
        "metrics": {name: run.metrics[name] for name in HIGHER_IS_BETTER if name in run.metrics},
    }


_PROFILE = re.compile(r"AI profile `([^`]+)`")


def profile_of_report(text: str) -> str | None:
    """The AI profile a committed report was made with, so a live run never overwrites a mock
    report, nor the other way round."""
    found = _PROFILE.search(text)
    return found.group(1) if found else None


def provenance(profile: str, models: Sequence[str], when: datetime | None = None) -> str:
    """The first line of a report: when it ran, with which profile and which models."""
    moment = (when or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M UTC")
    names = ", ".join(f"`{name}`" for name in models) or "none recorded"
    return f"- **Run:** {moment}, AI profile `{profile}`, models {names}."


def spent(calls: int, tokens: int, cost_usd: float, profile: str) -> str:
    """What a run used. A mock call costs nothing, so its price isn't given."""
    used = f"{calls}, {tokens} tokens"
    return used if profile == MOCK else f"{used}, {cost_usd:.4f} USD"


def report_markdown(run: EvalRun, result: GateResult, profile: str) -> str:
    mock = profile == MOCK
    rows = "\n".join(
        f"| {c['name']} | {'pass' if c['ok'] else '**FAIL**'} | "
        f"{c.get('value', '')} | {c.get('threshold', c.get('baseline', ''))} |"
        for c in result.checks
    )
    verdict = "passed" if result.passed else "**blocked**"
    note = (
        [
            "- **Mock, pipeline only:** no model took part. The mock grader scores from the words "
            "and follows the prompt as written, and it repeats the labels of the coding pairs "
            "because it can't read code. This run checks the pipeline, the evidence checks and "
            "the gate; it says nothing about how well a model scores or finds mistakes. Measure "
            "that with `uv run hv eval-interviews --live`.",
        ]
        if mock
        else []
    )
    false_alarms = sum(item.false_alarm for item in run.pairs)
    return "\n".join(
        [
            f"# Interview evaluation gate{' (mock, pipeline only)' if mock else ' (live model)'}",
            "",
            provenance(profile, run.models),
            f"- **Prompts:** `{run.prompt_version}` with rubric `{run.rubric_version}`; "
            f"`{run.coding_prompt_version}` with rubric `{run.coding_rubric_version}`.",
            f"- **Sets:** {len(run.results)} labelled answers (`{load_set()['version']}`), "
            f"{len(run.coding_results)} labelled submissions (`{load_coding_set()['version']}`), "
            f"{len(run.pairs)} pairs of correct and broken code (`{load_pairs()['version']}`), "
            f"{len(run.speech)} answers said twice (`{load_speech_set()['version']}`).",
            f"- **Calls:** {spent(run.calls, run.tokens, run.cost_usd, profile)}.",
            f"- **Verdict:** {verdict}.",
            *note,
            "",
            "| Check | Result | Value | Threshold or baseline |",
            "|---|---|---|---|",
            rows,
            "",
            "## Answers",
            "",
            "| Label | Cases | Mean score | Band | In band |",
            "|---|---|---|---|---|",
            _by_label(run.results),
            "",
            "## Code",
            "",
            "| Label | Cases | Mean score | Band | In band |",
            "|---|---|---|---|---|",
            _by_label(run.coding_results),
            "",
            "## Correct code against the same code with a mistake",
            "",
            f"The correct one must score at least {PAIR_MARGIN} higher out of 10, and the mistake "
            f"must be reported with its line. {false_alarms} of {len(run.pairs)} correct ones "
            "were said to fail on an ordinary input.",
            "",
            "| Language | Pairs | Ordered right | Mistake found |",
            "|---|---|---|---|",
            _by_language(run.pairs),
            "",
            "| Pair | Mistake | Breaks | Correct | Broken | Ordered | Found |",
            "|---|---|---|---|---|---|---|",
            "\n".join(
                f"| {item.id} | {item.kind.replace('_', ' ')} | {item.breaks} | "
                f"{item.correct:.2f} | {item.broken:.2f} | {_yes(item.ordered)} | "
                f"{_yes(item.found)} |"
                for item in run.pairs
            ),
            "",
            "## The same answer, clean and as spoken",
            "",
            f"The two versions must score within {SPEECH_MARGIN} of each other out of 10.",
            "",
            "| Answer | Clean | With hesitations and recognition errors | Fair |",
            "|---|---|---|---|",
            "\n".join(
                f"| {item.id} | {item.clean:.2f} | {item.spoken:.2f} | {_yes(item.fair)} |"
                for item in run.speech
            ),
            "",
        ]
    )


def _yes(value: bool) -> str:
    return "yes" if value else "**no**"


def _by_language(pairs: Sequence[PairResult]) -> str:
    languages: dict[str, list[PairResult]] = {}
    for item in pairs:
        languages.setdefault(item.language, []).append(item)
    return "\n".join(
        f"| {LANGUAGE_NAMES.get(language, language)} | {len(items)} | "
        f"{sum(i.ordered for i in items)}/{len(items)} | "
        f"{sum(i.found for i in items)}/{len(items)} |"
        for language, items in languages.items()
    )


def _by_label(results: Sequence[CaseResult]) -> str:
    labels: dict[str, list[CaseResult]] = {}
    for item in results:
        labels.setdefault(item.label, []).append(item)
    return "\n".join(
        f"| {label} | {len(items)} | {sum(i.overall for i in items) / len(items):.2f} | "
        f"{items[0].low:.1f} to {items[0].high:.1f} | "
        f"{sum(i.in_band for i in items)}/{len(items)} |"
        for label, items in labels.items()
    )
