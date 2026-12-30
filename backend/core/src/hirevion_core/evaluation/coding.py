"""The coding evaluation (PRD §47; SP-16 inside SP-10; ADR-0033, ADR-0142): after the interview, the
code a candidate submitted for each coding question is run on the question's tests
(`coding.testing`) and read by a model that is told how it did. `coding.verdict` then says correct,
partially correct or incorrect by a stated rule, and the score lies in the verdict's band.

One strong-tier call per coding question (`evaluation.coding`, prompt `evaluation-coding-v4`,
rubric `coding-v1`). The reviewer first says what the task requires, traces at least two concrete
inputs through the code (one of them an edge case) and lists the defects it found with the exact
line of each; only then does it score seven criteria from 0 to 10: correctness of the logic,
approach, edge cases considered, time and space complexity (the model's estimate from reading,
labelled as one), code quality and readability. Each criterion cites quotes that must be in the
code: they are checked ignoring only spacing and carry their line numbers, and a criterion with
none is capped at `UNSUPPORTED_CAP` and flagged, as the answers' dimensions are. A defect whose
line really is in the code and that breaks ordinary inputs caps correctness at `DEFECT_CAP`,
whatever the reviewer gave it (ADR-0107). The question's score is the criteria's mean by
`WEIGHTS`, which are fixed and pinned with the evaluation; `points` shows it out of 100.

The code reaches the model as JSON data under a prompt that says so; an instruction in a comment
is flagged for the reviewer and changes nothing else. Code that is empty is not sent anywhere.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.coding import verdict as rule
from hirevion_core.coding.kits import Approach
from hirevion_core.coding.testing import TestReport, untested
from hirevion_core.coding.verdict import Verdict
from hirevion_core.engine.guardrails import mentions_manipulation
from hirevion_core.evaluation import mockgrader, registry
from hirevion_core.evaluation.speech import SPEECH_STYLE_FLAG, without_speech_style
from hirevion_core.evaluation.unanswered import Excuse

PURPOSE = "evaluation.coding"
CRITERIA: tuple[str, ...] = (
    "correctness",
    "approach",
    "edge_cases",
    "time_complexity",
    "space_complexity",
    "code_quality",
    "readability",
)
COMPLEXITY = frozenset({"time_complexity", "space_complexity"})
WEIGHTS: dict[str, int] = {
    "correctness": 30,
    "approach": 15,
    "edge_cases": 15,
    "time_complexity": 10,
    "space_complexity": 5,
    "code_quality": 15,
    "readability": 10,
}
UNSUPPORTED_CAP = 5.0
DEFECT_CAP = 4.0
"""The most correctness can score when a proven defect breaks ordinary inputs. The rubric's 5 is
"partly right": code that gives a wrong result for an ordinary input is below that."""
MIN_TRACES = 2
CODE_MAX = 20_000
EXPLANATION_MAX = 12_000
MIN_QUOTE = 6
MAX_QUOTES = 3
_TRIM = " \t\r\n`…"
Source = Literal["submitted", "time_limit", "closed", "snapshot", "none"]


def coding_rubric_version(
    base: str = registry.ACTIVE_CODING_RUBRIC, weights: Mapping[str, int] = WEIGHTS
) -> str:
    canonical = json.dumps({c: int(weights.get(c, 0)) for c in CRITERIA}, sort_keys=True)
    return f"{base}+w{hashlib.sha256(canonical.encode()).hexdigest()[:8]}"


def checked_weights(weights: Mapping[str, Any] | None) -> dict[str, int]:
    """Weights for every criterion (pinned ones, or the ones in force); none may be negative."""
    if weights is None:
        return dict(WEIGHTS)
    chosen = {c: int(weights.get(c, 0)) for c in CRITERIA}
    if any(w < 0 for w in chosen.values()) or sum(chosen.values()) <= 0:
        raise ValueError(f"unusable coding weights: {dict(weights)!r}")
    return chosen


@dataclass(frozen=True, slots=True)
class CodeEvidence:
    """A verified quote from the code and the lines it spans (1-based)."""

    quote: str
    line: int
    end_line: int

    def as_json(self) -> dict[str, Any]:
        return {"quote": self.quote, "line": self.line, "end_line": self.end_line}


def _flatten(code: str) -> tuple[str, list[int]]:
    """The code with every run of whitespace made one space, and each character's line."""
    chars: list[str] = []
    lines: list[int] = []
    line, pending = 1, False
    for ch in code:
        if ch == "\n":
            line += 1
        if ch.isspace():
            pending = bool(chars)
            continue
        if pending:
            chars.append(" ")
            lines.append(line)
            pending = False
        chars.append(ch)
        lines.append(line)
    return "".join(chars), lines


class CodeQuotes:
    """The code quotes are checked against: exact characters, any spacing."""

    def __init__(self, code: str) -> None:
        self._flat, self._lines = _flatten(code)
        self._whole = {
            " ".join(line.split()): number
            for number, line in reversed(list(enumerate(code.split("\n"), start=1)))
            if line.strip()
        }

    def locate_line(self, quote: str) -> CodeEvidence | None:
        """A defect's line: like `locate`, and a whole line counts however short it is, since
        the wrong line can be `i++;`."""
        text = quote.strip(_TRIM)
        number = self._whole.get(" ".join(text.split()))
        return CodeEvidence(text, number, number) if number is not None else self.locate(quote)

    def locate(self, quote: str) -> CodeEvidence | None:
        text = quote.strip(_TRIM)
        needle = " ".join(text.split())
        if len(needle) < MIN_QUOTE:
            return None
        start = self._flat.find(needle)
        if start < 0:
            return None
        return CodeEvidence(text, self._lines[start], self._lines[start + len(needle) - 1])

    def verify(self, quotes: Sequence[str], *, limit: int = MAX_QUOTES) -> list[CodeEvidence]:
        found: list[CodeEvidence] = []
        seen: set[str] = set()
        for quote in quotes:
            evidence = self.locate(quote)
            if evidence is None:
                continue
            key = " ".join(evidence.quote.split())
            if key in seen:
                continue
            seen.add(key)
            found.append(evidence)
            if len(found) == limit:
                break
        return found


class CriterionReply(BaseModel):
    score: float = Field(ge=0, le=10)
    quotes: list[str] = Field(default_factory=list, max_length=5)
    rationale: str = ""


class ComplexityReply(CriterionReply):
    estimate: str = Field("", max_length=60)


class CodingReply(BaseModel):
    correctness: CriterionReply
    approach: CriterionReply
    edge_cases: CriterionReply
    time_complexity: ComplexityReply
    space_complexity: ComplexityReply
    code_quality: CriterionReply
    readability: CriterionReply
    edge_cases_missed: list[str] = Field(default_factory=list, max_length=8)
    summary: str = ""


class TraceReply(BaseModel):
    input: str = ""
    edge_case: bool = False
    steps: str = ""
    expected: str = ""
    actual: str = ""
    correct: bool = True


class DefectReply(BaseModel):
    quote: str = ""
    problem: str = ""
    breaks: Literal["ordinary", "edge", "none"] = "edge"


class _Traced(BaseModel):
    requires: str = ""
    traces: list[TraceReply] = Field(default_factory=list, max_length=8)
    defects: list[DefectReply] = Field(default_factory=list, max_length=12)


class TracedCodingReply(CodingReply, _Traced):
    """From `evaluation-coding-v3`. The base classes are in this order on purpose: a model fills
    a reply in from the top, and the trace has to come before the scores it supports (a test
    keeps the order)."""


class _Compared(BaseModel):
    approach_used: str = ""
    approach_match: str = ""
    approach_valid: bool = True
    approach_note: str = ""
    repair: str = ""
    repair_note: str = ""


class JudgedCodingReply(CodingReply, _Compared, _Traced):
    """From `evaluation-coding-v4`: the trace, then the approach and the repair, then the scores."""


@dataclass(frozen=True, slots=True)
class CodingCase:
    """One coding question and the code that answers it (its final submission)."""

    question_id: str
    skill: str | None
    difficulty: str | None
    text: str
    language: str | None
    code: str
    submission_id: str | None
    source: Source
    expected_concepts: Sequence[str] = ()
    question_rubric: Sequence[Mapping[str, Any]] = ()
    explanation: str = ""
    """What the candidate said while they coded (ADR-0104)."""
    excused: Excuse | None = None
    """Why having no code isn't counted against the candidate (`unanswered.coding_excuse`)."""
    tests: TestReport = field(default_factory=lambda: untested("no_tests"))
    """How the code did on the question's tests (ADR-0141)."""
    approaches: Sequence[Approach] = ()
    """The question's accepted approaches (ADR-0142)."""


@dataclass(frozen=True, slots=True)
class CriterionScore:
    score: float
    raw_score: float
    supported: bool
    evidence: list[CodeEvidence]
    rationale: str
    estimate: str | None = None

    def as_json(self, name: str) -> dict[str, Any]:
        body: dict[str, Any] = {
            "score": self.score,
            "raw_score": self.raw_score,
            "supported": self.supported,
            "evidence": [item.as_json() for item in self.evidence],
            "rationale": self.rationale,
        }
        if name in COMPLEXITY:
            body |= {"estimate": self.estimate or None, "estimated": True}
        return body


@dataclass(frozen=True, slots=True)
class Trace:
    """One input followed through the code by the reviewer."""

    input: str
    edge_case: bool
    steps: str
    expected: str
    actual: str
    correct: bool

    def as_json(self) -> dict[str, Any]:
        return {
            "input": self.input,
            "edge_case": self.edge_case,
            "steps": self.steps,
            "expected": self.expected,
            "actual": self.actual,
            "correct": self.correct,
        }


@dataclass(frozen=True, slots=True)
class Defect:
    """Something wrong in the code, with the line that shows it (checked against the code)."""

    problem: str
    breaks: Literal["ordinary", "edge", "none"]
    evidence: CodeEvidence

    def as_json(self) -> dict[str, Any]:
        return {"problem": self.problem, "breaks": self.breaks, **self.evidence.as_json()}


@dataclass(frozen=True, slots=True)
class CodingScore:
    question_id: str
    skill: str | None
    language: str | None
    submission_id: str | None
    source: Source
    status: Literal["scored", "no_code", "interrupted"]
    """`no_code`: nothing was written, which scores 0. `interrupted`: nothing was written because
    the interview was cut short, which isn't scored."""
    overall: float
    criteria: dict[str, CriterionScore]
    prompt_version: str
    rubric_version: str
    weights: dict[str, int] = field(default_factory=lambda: dict(WEIGHTS))
    summary: str = ""
    edge_cases_missed: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    model: str | None = None
    input_digest: str | None = None
    requires: str = ""
    traces: list[Trace] = field(default_factory=list)
    defects: list[Defect] = field(default_factory=list)
    verdict: Verdict | None = None
    """None only for a re-run of an evaluation from before there was one."""
    tests: TestReport | None = None
    approach: dict[str, Any] | None = None
    accepted: list[dict[str, Any]] = field(default_factory=list)
    repair: dict[str, Any] | None = None
    read_overall: float | None = None
    """The score from reading alone, before the tests and the verdict had their say."""

    @property
    def as_read(self) -> float:
        """What the reviewer made of the code: the eval gate measures the reviewer, so it looks
        at this and not at what the rule made of it."""
        return self.overall if self.read_overall is None else self.read_overall

    def _judged(self) -> dict[str, Any]:
        if self.verdict is None:
            return {}
        return {
            "verdict": self.verdict.as_json(),
            "tests": self.tests.model_dump(mode="json") if self.tests else None,
            "approach": self.approach,
            "accepted_approaches": self.accepted,
            "repair": self.repair,
            "read_score": self.read_overall,
        }

    def as_json(self) -> dict[str, Any]:
        return {
            **self._judged(),
            "question_id": self.question_id,
            "skill": self.skill,
            "language": self.language,
            "submission_id": self.submission_id,
            "source": self.source,
            "status": self.status,
            "score": self.overall if self.status != "interrupted" else None,
            "requires": self.requires,
            "traces": [trace.as_json() for trace in self.traces],
            "defects": [defect.as_json() for defect in self.defects],
            "criteria": {name: c.as_json(name) for name, c in self.criteria.items()},
            "summary": self.summary,
            "edge_cases_missed": self.edge_cases_missed,
            "flags": self.flags,
            "unsupported": self.unsupported,
            "model": self.model,
            "input_digest": self.input_digest,
        }


TESTS_TOLD = 8
"""How many failed tests the reviewer is shown."""


def _tests_told(report: TestReport) -> dict[str, Any]:
    if report.status == "compile_error":
        return {"ran": False, "error": report.error[:1_000], "passed": 0, "total": report.total}
    failed = [case for case in report.cases if case.status != "passed"]
    return {
        "ran": True,
        "passed": report.passed,
        "total": report.total,
        "failed": [
            {
                "kind": case.kind,
                "input": case.args,
                "expected": case.expected,
                "result": case.got or case.error or case.status,
            }
            for case in failed[:TESTS_TOLD]
        ],
    }


def build_request(case: CodingCase) -> dict[str, Any]:
    """What the model sees: data only, in a fixed shape (also what the input digest covers)."""
    request: dict[str, Any] = {
        "question": case.text,
        "skill": case.skill,
        "difficulty": case.difficulty,
        "language": case.language,
        "expected_concepts": list(case.expected_concepts),
        "question_rubric": [dict(item) for item in case.question_rubric],
        "code": case.code[:CODE_MAX],
        "truncated": len(case.code) > CODE_MAX,
    }
    if case.explanation.strip():
        # Only when there is one, so an interview from before ADR-0104 keeps its input digest.
        request["explanation"] = case.explanation[:EXPLANATION_MAX]
    # The same for the tests and the approaches (ADR-0142).
    if case.tests.status != "not_run":
        request["tests"] = _tests_told(case.tests)
    if case.approaches:
        request["accepted_approaches"] = [
            {
                "name": item.name,
                "how": item.how,
                "time": item.time,
                "space": item.space,
                "key_ideas": item.key_ideas,
                "mistakes": item.mistakes,
            }
            for item in case.approaches
        ]
    return request


def _digest(request: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(request, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def weighted(scores: Mapping[str, float], weights: Mapping[str, int] = WEIGHTS) -> float:
    total = sum(weights[c] for c in CRITERIA if c in scores)
    if total <= 0:
        return 0.0
    return sum(weights[c] * scores[c] for c in CRITERIA if c in scores) / total


def _text(value: str, limit: int) -> str:
    return " ".join(value.split())[:limit]


def _traces(reply: _Traced) -> list[Trace]:
    """The inputs the reviewer really followed: one without an input or its steps is no trace."""
    return [
        Trace(
            input=_text(item.input, 300),
            edge_case=item.edge_case,
            steps=_text(item.steps, 1_200),
            expected=_text(item.expected, 300),
            actual=_text(item.actual, 300),
            correct=item.correct,
        )
        for item in reply.traces
        if item.input.strip() and item.steps.strip()
    ]


def _defects(reply: _Traced, quotes: CodeQuotes) -> tuple[list[Defect], bool]:
    """The defects whose line is in the code, once each; and whether one that would break
    ordinary inputs was dropped because its line isn't."""
    found: list[Defect] = []
    seen: set[tuple[int, str]] = set()
    unproven = False
    for item in reply.defects:
        problem = _text(item.problem, 400)
        evidence = quotes.locate_line(item.quote)
        if evidence is None or not problem:
            unproven = unproven or item.breaks == "ordinary"
            continue
        key = (evidence.line, problem.casefold())
        if key not in seen:
            seen.add(key)
            found.append(Defect(problem, item.breaks, evidence))
    return found, unproven


CheckRepair = Callable[[str], Awaitable[TestReport]]
"""Runs a repaired version of the code on the question's tests."""


def _accepted(case: CodingCase) -> list[dict[str, Any]]:
    """The accepted approaches as the review shows them; their solutions stay with the kit."""
    return [item.model_dump(exclude={"solution"}) for item in case.approaches]


def _approach(reply: _Compared, case: CodingCase) -> dict[str, Any]:
    """Which accepted approach the code follows. A name that isn't one of them is no match."""
    names = {item.name.casefold(): item for item in case.approaches}
    match = names.get(_text(reply.approach_match, 120).casefold())
    return {
        "used": _text(reply.approach_used, 160),
        "match": match.name if match else None,
        "valid": reply.approach_valid or match is not None,
        "note": _text(reply.approach_note, 400),
    }


class CodingEvaluator:
    """Scores one coding question's code. The prompt and rubric default to the versions in force;
    a pinned re-run passes the names an evaluation recorded."""

    def __init__(
        self,
        llm: LLMService,
        *,
        prompt_version: str = registry.ACTIVE_CODING_PROMPT,
        prompt_text: str | None = None,
        rubric_base: str = registry.ACTIVE_CODING_RUBRIC,
        rubric_text: str | None = None,
        evaluation_version: str = registry.EVALUATION_VERSION,
        weights: Mapping[str, Any] | None = None,
    ) -> None:
        """`weights`: a pinned re-run passes the ones its evaluation stored."""
        self._llm = llm
        self.prompt_version = prompt_version
        self.rubric_base = rubric_base
        self.weights = checked_weights(weights)
        self.rubric_version = coding_rubric_version(rubric_base, self.weights)
        self.evaluation_version = evaluation_version
        self.traced = prompt_version not in registry.UNTRACED_CODING_PROMPTS
        self.judges = prompt_version not in registry.NO_VERDICT_CODING_PROMPTS
        """Whether its answers get a verdict, from the tests first (ADR-0142)."""
        self.system = registry.system_message(
            prompt_text if prompt_text is not None else registry.load_prompt(prompt_version),
            rubric_text if rubric_text is not None else registry.load_rubric(rubric_base),
        )

    async def evaluate(
        self,
        organization_id: UUID,
        case: CodingCase,
        *,
        refs: Mapping[str, str],
        check_repair: CheckRepair | None = None,
    ) -> CodingScore:
        """Raises the provider layer's errors as they are; the caller decides what to retry."""
        if not self.judges:
            case = replace(case, tests=untested("no_tests"), approaches=())
        flags = [] if case.source == "submitted" else [f"code_{case.source}"]
        if not case.code.strip():
            excused = case.excused is not None
            return CodingScore(
                question_id=case.question_id,
                skill=case.skill,
                language=case.language,
                submission_id=case.submission_id,
                source=case.source,
                status="interrupted" if excused else "no_code",
                overall=0.0,
                criteria={},
                prompt_version=self.prompt_version,
                rubric_version=self.rubric_version,
                weights=dict(self.weights),
                flags=[*flags, "coding_interrupted" if excused else "coding_not_answered"],
                verdict=(rule.CUT_SHORT if excused else rule.NO_CODE) if self.judges else None,
                accepted=_accepted(case),
            )
        request = build_request(case)
        input_digest = _digest(request)
        messages: list[ChatMessage] = [
            {"role": "system", "content": self.system},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
        context = AiContext(
            organization_id=organization_id,
            purpose=PURPOSE,
            prompt_version=self.prompt_version,
            rubric_version=self.rubric_version,
            evaluation_version=self.evaluation_version,
            input_refs={**refs, "question": case.question_id, "input_sha256": input_digest},
        )
        # A model from before the trace is asked for the reply its prompt describes.
        schema: type[CodingReply] = (
            JudgedCodingReply if self.judges else TracedCodingReply if self.traced else CodingReply
        )
        result = await self._llm.complete(context, messages, schema, tier="strong")
        reply = result.value
        quotes = CodeQuotes(request["code"])
        traces: list[Trace] = []
        defects: list[Defect] = []
        unproven = False
        if isinstance(reply, _Traced):
            traces = _traces(reply)
            defects, unproven = _defects(reply, quotes)
        breaks_ordinary = any(defect.breaks == "ordinary" for defect in defects)
        speech_style = False

        def about_the_code(text: str, limit: int) -> str:
            nonlocal speech_style
            kept, dropped = without_speech_style(" ".join(text.split()))
            speech_style = speech_style or dropped
            return kept[:limit]

        criteria: dict[str, CriterionScore] = {}
        for name in CRITERIA:
            item: CriterionReply = getattr(reply, name)
            evidence = quotes.verify(item.quotes)
            supported = bool(evidence)
            value = item.score if supported else min(item.score, UNSUPPORTED_CAP)
            if name == "correctness" and breaks_ordinary:
                value = min(value, DEFECT_CAP)
            criteria[name] = CriterionScore(
                score=round(value, 1),
                raw_score=round(item.score, 1),
                supported=supported,
                evidence=evidence,
                rationale=about_the_code(item.rationale, 400),
                estimate=" ".join(item.estimate.split())[:40]
                if isinstance(item, ComplexityReply)
                else None,
            )
        unsupported = [name for name, c in criteria.items() if not c.supported]
        if unsupported:
            flags.append("coding_unsupported")
        if self.traced and (
            len(traces) < MIN_TRACES or not any(trace.edge_case for trace in traces)
        ):
            flags.append("coding_not_traced")
        if unproven:
            flags.append("coding_defect_unproven")
        if breaks_ordinary:
            flags.append("coding_defect")
        summary = about_the_code(reply.summary, 600)
        if speech_style:
            flags.append(SPEECH_STYLE_FLAG)
        if mentions_manipulation(case.code):
            flags.append("manipulation_attempt")
        score = CodingScore(
            question_id=case.question_id,
            skill=case.skill,
            language=case.language,
            submission_id=case.submission_id,
            source=case.source,
            status="scored",
            overall=round(weighted({n: c.score for n, c in criteria.items()}, self.weights), 2),
            criteria=criteria,
            prompt_version=self.prompt_version,
            rubric_version=self.rubric_version,
            weights=dict(self.weights),
            summary=summary,
            edge_cases_missed=[
                " ".join(e.split())[:200] for e in reply.edge_cases_missed if e.strip()
            ],
            flags=flags,
            unsupported=unsupported,
            model=result.model,
            input_digest=input_digest,
            requires=_text(reply.requires, 600) if isinstance(reply, _Traced) else "",
            traces=traces,
            defects=defects,
        )
        if not isinstance(reply, JudgedCodingReply):
            return score
        return await self._judged(score, reply, case, check_repair)

    async def _judged(
        self,
        score: CodingScore,
        reply: JudgedCodingReply,
        case: CodingCase,
        check_repair: CheckRepair | None,
    ) -> CodingScore:
        """The review with its verdict, and its score in the verdict's band."""
        tests = case.tests
        repair: dict[str, Any] | None = None
        repaired: TestReport | None = None
        mended = reply.repair.strip("\n")
        flags = list(score.flags)
        if tests.status == "compile_error" and mended.strip():
            if rule.small(case.code, mended):
                repaired = await check_repair(mended) if check_repair is not None else None
                repair = {
                    "code": mended[:CODE_MAX],
                    "note": _text(reply.repair_note, 300),
                    "tests": repaired.model_dump(mode="json") if repaired else None,
                }
            else:
                flags.append("coding_repair_too_large")
        breaks_ordinary = any(defect.breaks == "ordinary" for defect in score.defects)
        found = rule.decide(
            tests=tests,
            correctness=score.criteria["correctness"].score,
            breaks_ordinary=breaks_ordinary,
            traced_right=rule.traced_right(score.traces),
            supported=score.criteria["correctness"].supported,
            repaired=repaired,
        )
        if found.result == "correct" and found.basis == "tests" and breaks_ordinary:
            # The tests lead, but someone should look at what the reader saw.
            flags.append("coding_tests_and_reading_differ")
        if tests.status == "not_run":
            flags.append("coding_not_run")
        given = {name: item.score for name, item in score.criteria.items()}
        fitted = rule.fit(rule.lifted(given, tests), self.weights, found.result)
        criteria = {
            name: replace(item, score=round(fitted[name], 1))
            for name, item in score.criteria.items()
        }
        return replace(
            score,
            criteria=criteria,
            overall=round(weighted({n: c.score for n, c in criteria.items()}, self.weights), 2),
            flags=flags,
            verdict=found,
            tests=tests,
            approach=_approach(reply, case),
            accepted=_accepted(case),
            repair=repair,
            read_overall=score.overall,
        )


def coding_slot(scores: Sequence[CodingScore]) -> dict[str, Any]:
    """The evaluation's coding entry: each coding question's assessment and their mean (a
    question with no code counts as 0, one cut short with no code isn't counted)."""
    if not scores:
        return {"status": "not_asked", "score": None, "questions": []}
    counted = [s for s in scores if s.status != "interrupted"]
    scored = any(s.status == "scored" for s in counted)
    return {
        "status": "scored" if scored else "no_code" if counted else "interrupted",
        "score": round(sum(s.overall for s in counted) / len(counted), 2) if counted else None,
        "prompt_version": scores[0].prompt_version,
        "rubric_version": scores[0].rubric_version,
        "weights": dict(scores[0].weights),
        "questions": [s.as_json() for s in scores],
    }


def _mock_reply(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    return mockgrader.grade_coding(messages[0]["content"], json.loads(messages[-1]["content"]))


# The mock profile reads code deterministically, following the prompt as written (mockgrader).
respond_with(PURPOSE, _mock_reply)
