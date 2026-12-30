"""Answers and bodies of the evaluation routes (SP-10; PRD §44, §70, §79)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

EvaluationState = Literal["none", "evaluating", "ready", "failed"]
WithheldReason = Literal["low_coverage", "required_skill_not_assessed", "too_few_answers"]
"""Why there is no overall score (ADR-0107): too little of the required skills' weight was
assessed, a required skill never was, or nothing was answered."""


class EvaluationEvidence(BaseModel):
    """A quote of the candidate's words, checked against the stored transcript."""

    quote: str
    seq: int
    start_ms: int
    end_ms: int
    question_id: UUID | None
    translation: str | None = None
    """What the quote says in English, by the AI, when it isn't in English (ADR-0161). Show it as
    a translation: the quote is the evidence."""


class EvaluationDimension(BaseModel):
    dimension: str
    weight: int
    score: float
    """After the cap: a dimension with no verified evidence can't score above 5."""
    raw_score: float
    """As the model gave it."""
    supported: bool
    evidence: list[EvaluationEvidence]
    rationale: str


class QuestionEvaluationBrief(BaseModel):
    question_id: UUID
    position: int
    kind: str
    skill: str | None
    text: str
    weight: float
    overall_score: float
    scores: dict[str, float]
    unsupported: list[str]
    flags: list[str]
    answered: bool = True
    """False for a question that was asked and not answered: it counts 0 in its skill."""
    transcript_confidence: float | None = None
    """How sure speech recognition was of the answer, 0 to 1, weighted by its words; null when it
    isn't known. Under the evaluation's minimum the flags hold `low_transcript_confidence`."""


class QuestionEvaluationDetail(QuestionEvaluationBrief):
    dimensions: list[EvaluationDimension]
    missing_concepts: list[str]
    note: str
    model: str


class SkillEvaluation(BaseModel):
    skill: str
    weight: float
    required: bool
    score: float | None
    questions: int
    not_answered: int = 0
    """How many of those questions were asked and not answered; each counts 0."""
    dimensions: dict[str, float]
    evidence: list[EvaluationEvidence]
    supported: bool


class EvaluationFinding(BaseModel):
    text: str
    skill: str | None
    evidence: list[EvaluationEvidence]
    supported: bool


class EvaluationStatement(BaseModel):
    summary: str
    evidence: list[EvaluationEvidence]
    supported: bool


class CommunicationEvaluation(BaseModel):
    score: float | None
    evidence: list[EvaluationEvidence]
    supported: bool
    summary: EvaluationStatement


class FollowUpPerformance(BaseModel):
    asked: int
    mean: float | None
    main_mean: float | None
    delta: float | None
    summary: EvaluationStatement


class CodingEvidence(BaseModel):
    """A verified quote from the code and the lines it spans."""

    quote: str
    line: int
    end_line: int


class CodingCriterion(BaseModel):
    score: float
    raw_score: float
    supported: bool
    evidence: list[CodingEvidence]
    rationale: str
    estimate: str | None = None
    """Time and space complexity: the reviewer's big-O estimate from reading the code."""
    estimated: bool = False
    points: float | None = None
    """What the score is worth out of the question's 100: score / 10 x the criterion's weight."""
    max_points: float | None = None


class CodingTrace(BaseModel):
    """An input the reviewer followed through the code, step by step."""

    input: str
    edge_case: bool
    steps: str
    expected: str
    actual: str
    correct: bool


class CodingDefect(CodingEvidence):
    """Something wrong in the code, with the lines that show it."""

    problem: str
    breaks: Literal["ordinary", "edge", "none"]
    """`ordinary` inputs give a wrong result (correctness is capped), only an `edge` case does,
    or `none` does but the code is unsafe or wasteful."""


class CodingVerdict(BaseModel):
    """Correct, partially correct or incorrect, by one stated rule (ADR-0142)."""

    result: Literal["correct", "partially_correct", "incorrect", "not_enough"]
    basis: Literal["tests", "reading", "none"]
    """The tests decide when the code was run; else the AI's reading does."""
    code: str
    """Which of the rule's cases it was."""
    reason: str
    rule: str


class CodingTestResult(BaseModel):
    name: str
    kind: Literal["visible", "hidden", "edge", "large"]
    status: Literal[
        "passed", "wrong", "error", "timeout", "memory", "output", "crashed", "not_reached"
    ]
    args: str = ""
    """What it was given, what it should give and what it gave, as text, cut to a length."""
    expected: str = ""
    got: str = ""
    error: str = ""


class CodingTestResults(BaseModel):
    """How the code did in the sandbox (ADR-0141)."""

    status: Literal["ran", "compile_error", "not_run"]
    reason: str = ""
    """Why it wasn't run: `no_tests`, `runner_away`, `busy`, `language` or `runner_error`."""
    error: str = ""
    cases: list[CodingTestResult] = Field(default_factory=list)
    passed: int = 0
    total: int = 0
    printed: str = ""
    renamed: bool = False
    """The function had another name than the one asked for; it was run all the same."""


class CodingAcceptedApproach(BaseModel):
    name: str
    how: str
    time: str
    space: str
    key_ideas: list[str] = Field(default_factory=list)
    mistakes: list[str] = Field(default_factory=list)


class CodingApproachUsed(BaseModel):
    """The candidate's approach beside the question's accepted ones."""

    used: str
    match: str | None
    """The accepted approach it follows; null when it is another one."""
    valid: bool
    note: str


class CodingRepair(BaseModel):
    """Code that didn't start, with the one small slip mended. Not the candidate's own code."""

    code: str
    note: str
    tests: CodingTestResults | None = None


class CodingQuestionEvaluation(BaseModel):
    question_id: str
    skill: str | None
    language: str | None
    submission_id: str | None
    source: str
    """`submitted`, `time_limit`, `closed`, `snapshot` or `none` (nothing was typed)."""
    status: Literal["scored", "no_code", "interrupted"]
    """`no_code` counts 0; `interrupted` (the interview was cut short before anything was
    written) isn't scored."""
    score: float | None
    points: float | None = None
    """Out of 100; the criteria's points add up to it."""
    verdict: CodingVerdict | None = None
    """Null for an evaluation from before there was one."""
    tests: CodingTestResults | None = None
    approach: CodingApproachUsed | None = None
    accepted_approaches: list[CodingAcceptedApproach] = Field(default_factory=list)
    repair: CodingRepair | None = None
    read_score: float | None = None
    """The reviewer's score from reading alone, before the tests and the verdict's rule."""
    requires: str = ""
    """What the reviewer understood the task to require, stated before scoring."""
    traces: list[CodingTrace] = Field(default_factory=list)
    defects: list[CodingDefect] = Field(default_factory=list)
    criteria: dict[str, CodingCriterion]
    summary: str
    edge_cases_missed: list[str]
    flags: list[str]
    unsupported: list[str]
    model: str | None


class EvaluationCoding(BaseModel):
    """The coding questions' review (SP-16, PRD §47): run on the question's tests where it can be,
    and read. An evaluation from before SP-16 has `status: pending` and `source: sp-16`."""

    status: str
    score: float | None
    points: float | None = None
    """The coding total out of 100: the mean of its questions' points."""
    source: str | None = None
    prompt_version: str | None = None
    rubric_version: str | None = None
    weights: dict[str, int] = Field(default_factory=dict)
    questions: list[CodingQuestionEvaluation] = Field(default_factory=list)


class EvaluationParts(BaseModel):
    """What the overall score is made of (ADR-0107): (1 - w) x answers + w x coding / 10."""

    answers: float | None
    """The answers' part, 0 to 10."""
    coding_points: float | None
    """The coding total out of 100; null when no coding was reviewed."""
    coding_weight: int
    """The interview's coding weight in percent, 0 to 50."""
    coding_counted: bool
    """Whether that weight was used: a coding question was asked and reviewed."""
    provisional: float | None
    """Only while the overall is withheld: what the assessed part alone would come to. Always
    label it provisional; never sort, compare or average by it."""


class ExcusedQuestion(BaseModel):
    """A question that was asked, not answered and not counted, with why."""

    question_id: str
    how: str
    excused: str


class EvaluationCoverage(BaseModel):
    """How much of what was planned the scores rest on."""

    skill_weight: float
    """The assessed share, 0 to 1, of the required skills' weight."""
    minimum: float
    """Under this share there is no overall score."""
    basis: Literal["required", "planned"]
    not_assessed: list[str]
    required_not_assessed: list[str]
    questions: float | None
    """The assessed share of the planned questions."""
    planned_questions: int | None
    asked: int
    answered: int
    not_answered: int
    excused: list[ExcusedQuestion]


class TranscriptConfidence(BaseModel):
    minimum: float
    low: list[str]
    """The questions whose answers a person should listen to."""


class EvaluationVersions(BaseModel):
    """The §79 versions this evaluation was made with (and a re-run repeats)."""

    prompt: str
    synthesis_prompt: str | None
    rubric: str
    evaluation: str
    model: str | None
    models: list[str]


class EvaluationBody(BaseModel):
    id: UUID
    sequence: int
    versions: EvaluationVersions
    rubric_weights: dict[str, int]
    created_at: datetime
    completed_at: datetime | None
    overall_score: float | None
    """0 to 10; null when it is withheld. Show "not enough to score" then, never 0."""
    withheld_reason: WithheldReason | None = None
    overall_parts: EvaluationParts | None = None
    """Null for an evaluation from before `evaluation-v2`, like the three below."""
    coverage: EvaluationCoverage | None = None
    transcript_confidence: TranscriptConfidence | None = None
    live_fallback: list[str] = Field(default_factory=list)
    """Questions the live interview judged with its backup rules; the full model judged their
    answers again for these scores."""
    communication: CommunicationEvaluation
    skills: list[SkillEvaluation]
    strengths: list[EvaluationFinding]
    knowledge_gaps: list[EvaluationFinding]
    follow_up_performance: FollowUpPerformance
    coding: EvaluationCoding
    flags: list[str]
    questions: list[QuestionEvaluationBrief]


class EvaluationResponse(BaseModel):
    interview_id: UUID
    interview_status: str
    state: EvaluationState
    evaluation: EvaluationBody | None
    next_try_at: datetime | None = None
    """When a `failed` evaluation is asked for again by itself: the interview waits for the full
    model. Null when a person has to ask."""


class RerunResponse(BaseModel):
    id: UUID
    sequence: int
    status: str
    created_at: datetime
    completed_at: datetime | None
    requested_by: UUID | None
    rerun_of: UUID | None
    prompt_version: str
    rubric_version: str
    evaluation_version: str
    within_tolerance: bool | None
    overall_score: float | None
    diff: dict[str, Any] | None
    error: str | None


class RerunQueued(BaseModel):
    action: Literal["evaluate", "rerun"]
    """`evaluate` retries an evaluation that never finished; `rerun` repeats a finished one
    with its pinned versions."""


class HumanScoreBody(BaseModel):
    dimensions: dict[str, float] = Field(min_length=1, max_length=8)
    note: str = Field("", max_length=1000)


class HumanScoreResponse(BaseModel):
    question_id: UUID
    dimensions: dict[str, float]
    note: str
    updated_at: datetime


class EvaluationAgreement(BaseModel):
    n: int
    spearman: float | None
    weighted_kappa: float | None
    mean_abs_diff: float | None
    within_one: float | None


class CalibrationResponse(BaseModel):
    pairs: int
    questions: int
    reviewers: int
    overall: EvaluationAgreement
    by_dimension: dict[str, EvaluationAgreement]
    bias: float | None
    """The AI's mean score minus the reviewers' (positive: the AI scores higher)."""
