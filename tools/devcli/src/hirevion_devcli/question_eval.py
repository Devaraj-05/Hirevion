"""`hv eval-questions`: how good the questions the AI writes are (C9, ADR-0108).

Three measurements, from the least to the most human:

1. **The labelled set** (`question_set.yaml`): questions that are fit to ask and questions that
   break one rule each. The plain rules are measured every time. The critic is a model's
   judgement, so only a live run measures it; a mock report says it wasn't.
2. **A sample** (`question_jobs.yaml`): real plans for six invented jobs with two resumes each,
   written by the same code the worker runs (`plan.compose`), without a database. The report
   counts refusals, coverage, look-alikes, spoken length, follow-ups, coding questions and
   anything private.
3. **Two people**: a rating sheet each, with the same questions in another order. `--ratings`
   reads the filled sheets back and reports the scores and how far the two agree.

On the mock profile the questions are fixed sentences: the run checks the pipeline and the rules,
not a model's writing, and its report says so.
"""

from __future__ import annotations

import asyncio
import csv
import io
import random
import re
import statistics
from collections import Counter
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from importlib.resources import files
from itertools import combinations
from pathlib import Path
from typing import Any, cast
from uuid import NAMESPACE_URL, uuid5

import yaml

from hirevion_core.ai import AiServices
from hirevion_core.ai.mock import MockEmbeddings
from hirevion_core.ai.openai_compat import OpenAICompatible
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.ai.types import AiError, EmbeddingService, LLMService
from hirevion_core.coding.languages import suited
from hirevion_core.engine.context import InterviewContext, JobSkillInfo
from hirevion_core.engine.planner import concept_key, said
from hirevion_core.engine.state import CandidateInfo, JobInfo
from hirevion_core.evaluation.agreement import weighted_kappa
from hirevion_core.evaluation.harness import MOCK, provenance
from hirevion_core.evaluation.offline import MemoryRecorder, offline_llm
from hirevion_core.interviews.background import names_someone, private_names
from hirevion_core.interviews.generation import scrub
from hirevion_core.interviews.plan import (
    CODING_PROMPT_VERSION,
    PROMPT_VERSION,
    RUNGS,
    PlanOwner,
    _Draft,
    compose,
    inputs_from,
)
from hirevion_core.interviews.quality import (
    MESSAGES,
    Asked,
    GateReport,
    criticise,
    rule_problems,
    spoken_words,
)
from hirevion_core.interviews.quality import PROMPT_VERSION as CRITIC_PROMPT_VERSION

from .interview_eval import NotUsable

ORGANIZATION = uuid5(NAMESPACE_URL, "https://hirevion.example/eval-questions")
MINUTES = 30
"""Each sample interview's length: room for every required skill at every level."""
LIVE_PLANS = 3
"""Plans written at once on a live run; each already asks for its skills side by side."""
LOOK_ALIKE = 0.8
"""Share of the words two questions have in common above which they look like one question."""
PER_PLAN = 4
"""Spoken questions per plan on a rating sheet, beside the plan's coding question."""
RATERS = 2


# The labelled set


@dataclass(frozen=True, slots=True)
class Example:
    text: str
    skill: str
    level: str
    concepts: tuple[str, ...] = ()
    others: tuple[str, ...] = ()
    problem: str | None = None
    """What is wrong with it (`quality.MESSAGES`); None for one that is fit to ask."""
    by: str | None = None
    """Who has to notice: `rule` or `critic`."""


def _yaml(name: str) -> dict[str, Any]:
    text = (files("hirevion_devcli") / name).read_text(encoding="utf-8")
    return dict(yaml.safe_load(text))


def load_examples() -> list[Example]:
    document = _yaml("question_set.yaml")
    return [
        Example(
            text=row["text"],
            skill=row["skill"],
            level=row["level"],
            concepts=tuple(row.get("concepts") or ()),
            others=tuple(row.get("others") or ()),
            problem=row.get("problem"),
            by=row.get("by"),
        )
        for part in ("good", "bad")
        for row in document[part]
    ]


@dataclass(frozen=True, slots=True)
class Judged:
    example: Example
    rules: tuple[str, ...]
    critic: tuple[str, ...] | None = None
    """None when no model judged it: a mock run, or a critic that gave no answer."""


def by_rules(example: Example) -> tuple[str, ...]:
    return tuple(
        found.code
        for found in rule_problems(
            example.text,
            skill=example.skill,
            concepts=example.concepts,
            other_skills=[example.skill, *example.others] if example.others else (),
        )
    )


async def judge_examples(llm: LLMService | None, examples: Sequence[Example]) -> list[Judged]:
    """Every example by the rules, and by the critic when `llm` is a real model. The critic reads
    good and bad ones mixed, as it would in an interview's batch."""
    judged = [Judged(example, by_rules(example)) for example in examples]
    if llm is None:
        return judged
    order = list(range(len(examples)))
    random.Random(7).shuffle(order)  # noqa: S311 - the same mix every run, not a secret
    verdicts = await criticise(
        llm,
        ORGANIZATION,
        {"eval": "questions"},
        "Software Engineer",
        [
            Asked(examples[i].text, examples[i].skill, examples[i].level, examples[i].concepts)
            for i in order
        ],
    )
    for i, problems in zip(order, verdicts, strict=True):
        codes = None if problems is None else tuple(p.code for p in problems)
        judged[i] = Judged(examples[i], judged[i].rules, codes)
    return judged


def _share(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def labelled_metrics(judged: Sequence[Judged]) -> dict[str, float | None]:
    good = [j for j in judged if j.example.problem is None]
    ruled = [j for j in judged if j.example.by == "rule"]
    heard = [j for j in judged if j.critic is not None]
    fine = [j for j in heard if j.example.problem is None]
    subtle = [j for j in heard if j.example.by == "critic"]
    return {
        "rules_good_pass": _share(sum(1 for j in good if not j.rules), len(good)),
        "rules_caught": _share(sum(1 for j in ruled if j.example.problem in j.rules), len(ruled)),
        "critic_good_pass": _share(sum(1 for j in fine if not j.critic), len(fine)),
        "critic_caught": _share(sum(1 for j in subtle if j.critic), len(subtle)),
        "critic_named": _share(
            sum(1 for j in subtle if j.example.problem in (j.critic or ())), len(subtle)
        ),
    }


# The sample


@dataclass(frozen=True, slots=True)
class Case:
    """One job with one resume: what one interview's plan is written from."""

    key: str
    title: str
    fit: str
    context: InterviewContext
    job: str
    adjacent: tuple[str, ...]
    people: tuple[str, ...]
    seed: int

    @property
    def required(self) -> list[str]:
        return [s.name for s in self.context.job_skills if s.importance == "required"]


def _job_text(row: dict[str, Any]) -> str:
    """The job as `generation.job_text` writes a stored one."""
    lines = [f"Title: {row['title']}"]
    lines += [f"{s['importance'].capitalize()} skill: {s['name']}" for s in row["skills"]]
    lines += [f"Responsibility: {item}" for item in row["responsibilities"]]
    return "\n".join([*lines, row["description"].strip()])


def _profile(resume: dict[str, Any]) -> dict[str, Any]:
    """The resume as the parser stores it."""
    return {
        "total_experience_years": resume["years"],
        "skills": [
            {"name": name, "quote": name, "page": 1, "section": "skills"}
            for name in resume["skills"]
        ],
        "positions": [{**p, "page": 1, "section": "experience"} for p in resume["positions"]],
        "projects": [{**p, "page": 1, "section": "projects"} for p in resume["projects"]],
    }


def load_cases(jobs: int | None = None) -> list[Case]:
    cases = []
    for number, row in enumerate(_yaml("question_jobs.yaml")["jobs"][:jobs], start=1):
        for part, resume in enumerate(row["resumes"], start=1):
            key = f"J{number}R{part}"
            context = InterviewContext(
                interview_id=uuid5(ORGANIZATION, key),
                organization_id=ORGANIZATION,
                candidate=CandidateInfo(
                    id=key,
                    first_name=resume["person"].split()[0],
                    experience_years=resume["years"],
                ),
                job=JobInfo(id=f"J{number}", title=row["title"], company="Example Company"),
                duration_minutes=MINUTES,
                policy={
                    "skills": [{"name": s["name"], "weight": s["weight"]} for s in row["skills"]],
                    "difficulty": {"easy": 30, "medium": 40, "hard": 30},
                    "question_types": [],
                    "use_resume": True,
                    "use_jd": True,
                    "coding": {"enabled": True, **row["coding"]},
                },
                job_skills=[JobSkillInfo(s["name"], s["importance"]) for s in row["skills"]],
                profile=_profile(resume),
            )
            cases.append(
                Case(
                    key=key,
                    title=row["title"],
                    fit="close" if part == 1 else "edge",
                    context=context,
                    job=_job_text(row),
                    adjacent=tuple(row["adjacent"]),
                    people=(resume["person"],),
                    seed=number * 10 + part,
                )
            )
    return cases


@dataclass(slots=True)
class Plan:
    case: Case
    items: list[dict[str, Any]] = field(default_factory=list)
    report: GateReport = field(default_factory=GateReport)
    error: str | None = None

    @property
    def spoken(self) -> list[dict[str, Any]]:
        """The questions the AI wrote to be heard (not the fixed resume question or a stand-in)."""
        return [i for i in self.items if i["checked"] is not None]

    @property
    def coding(self) -> dict[str, Any] | None:
        return next((i for i in self.items if i["type"] == "coding"), None)


async def write_plans(ai: AiServices, cases: Sequence[Case], *, at_once: int = 1) -> list[Plan]:
    """Each case's plan, as the worker would write it with an empty library. One the AI couldn't
    write is reported, and doesn't stop the others."""
    gate = asyncio.Semaphore(at_once)

    async def one(case: Case) -> Plan:
        inputs = inputs_from(
            case.context, case.job, seed=case.seed, adjacent=case.adjacent, people=case.people
        )
        draft = _Draft(inputs, existing=[], asked=[], base_version=0)
        owner = PlanOwner(case.context.interview_id, ORGANIZATION)
        async with gate:
            try:
                composed = await compose(ai, owner, draft)
            except AiError as error:
                return Plan(case, error=f"{type(error).__name__}: {error}")
        return Plan(case, composed.items, composed.report)

    return list(await asyncio.gather(*(one(case) for case in cases)))


_WORD = re.compile(r"[a-z0-9+#]+")
_COMMON = frozenset(
    _WORD.findall(
        "a an and are as at be by do does for from how if in is it its of on or that the this "
        "to what when which why with would you your"
    )
)


def _words(text: str) -> frozenset[str]:
    return frozenset(_WORD.findall(text.casefold())) - _COMMON


def look_alikes(items: Sequence[dict[str, Any]]) -> list[tuple[str, str]]:
    """Pairs that ask the same thing by a plain measure of its own, apart from the embeddings
    the plan already used: the same words, the same concept, or nearly the same words."""
    pairs = []
    for a, b in combinations(items, 2):
        first, second = _words(a["text"]), _words(b["text"])
        overlap = len(first & second) / max(1, len(first | second))
        same_concept = concept_key(a["concept"]) == concept_key(b["concept"])
        if said(a["text"]) == said(b["text"]) or same_concept or overlap >= LOOK_ALIKE:
            pairs.append((a["text"], b["text"]))
    return pairs


def private_leaks(plan: Plan) -> list[str]:
    """Questions that say something about the person they shouldn't: a name, contact details or
    an identity number anywhere, and an employer or school in the coding question."""
    parts = [part for person in plan.case.people for part in (person, *person.split())]
    leaks = [
        i["text"]
        for i in plan.items
        if scrub(i["text"]) != i["text"] or names_someone(i["text"], parts)
    ]
    task = plan.coding
    names = private_names(plan.case.context.profile, plan.case.people)
    if task is not None and names_someone(task["text"], names, allowed=plan.case.job):
        leaks.append(task["text"])
    return list(dict.fromkeys(leaks))


def coding_usable(plan: Plan) -> bool:
    """A coding question at the asked level, in languages that suit it, with something to start
    from in each of them."""
    task = plan.coding
    if task is None:
        return False
    languages = list(task["languages"])
    wanted = plan.case.context.coding
    query = (task["source_ref"].get("kind") or "function") == "query"
    return (
        bool(languages)
        and set(languages) <= set(wanted["languages"])
        and languages == suited(languages, query=query)
        and task["difficulty"] == wanted["difficulty"]
        and set(task["source_ref"].get("starter_code") or {}) == set(languages)
    )


def _cells(plan: Plan) -> list[tuple[str, str]]:
    """The required skills at each level this plan has no question for."""
    there = {(i["skill"], i["difficulty"]) for i in plan.items if i["type"] != "coding"}
    return [(s, rung) for s in plan.case.required for rung in RUNGS if (s, rung) not in there]


def sample_metrics(plans: Sequence[Plan]) -> dict[str, float | None]:
    spoken = [i for plan in plans for i in plan.spoken]
    lengths = sorted(spoken_words(i["text"]) for i in spoken)
    cells = sum(len(plan.case.required) * len(RUNGS) for plan in plans)
    written = sum(plan.report.written for plan in plans)
    refused = sum(plan.report.refused for plan in plans)
    return {
        "failed_plans": float(sum(1 for plan in plans if plan.error is not None)),
        "first_pass": _share(written - refused, written),
        "recheck": _share(
            sum(1 for plan in plans for i in plan.spoken if not _recheck(plan, i)), len(spoken)
        ),
        "coverage": _share(cells - sum(len(_cells(plan)) for plan in plans), cells),
        "look_alikes": float(sum(len(look_alikes(plan.spoken)) for plan in plans)),
        "private": float(sum(len(private_leaks(plan)) for plan in plans)),
        "follow_ups": _share(sum(1 for i in spoken if len(i["follow_up_rules"]) == 3), len(spoken)),
        "critic_read": _share(sum(1 for i in spoken if i["checked"] == "full"), len(spoken)),
        "from_resume": _share(sum(1 for i in spoken if i["source"] == "resume"), len(spoken)),
        "words_median": float(statistics.median(lengths)) if lengths else None,
        "words_longest": float(lengths[-1]) if lengths else None,
        "coding": _share(sum(1 for plan in plans if coding_usable(plan)), len(plans)),
    }


def _recheck(plan: Plan, item: dict[str, Any]) -> list[str]:
    """The rules once more, on what was kept: nothing may have slipped past the gate."""
    return [
        found.code
        for found in rule_problems(
            item["text"],
            skill=item["skill"],
            concepts=item["expected_concepts"],
            other_skills=plan.case.required,
            concept=item["concept"] or "",
        )
    ]


def shared_between_resumes(plans: Sequence[Plan]) -> tuple[int, int]:
    """How many of the first resume's questions the same job's second resume gets word for word,
    and out of how many: near none means the resume makes a difference."""
    by_job: dict[str, list[Plan]] = {}
    for plan in plans:
        by_job.setdefault(plan.case.title, []).append(plan)
    same = total = 0
    for pair in by_job.values():
        if len(pair) == 2:
            first, second = ({said(i["text"]) for i in plan.spoken} for plan in pair)
            same, total = same + len(first & second), total + len(first)
    return same, total


# The gate


@dataclass(frozen=True, slots=True)
class Thresholds:
    """What a run must reach. The rules are plain code, so theirs are exact; the others are
    starting points, to be set again from the first live runs and the two people's ratings."""

    rules_good_pass: float = 1.0
    rules_caught: float = 1.0
    critic_good_pass: float = 0.9
    critic_caught: float = 0.8
    first_pass: float = 0.7
    recheck: float = 1.0
    coverage: float = 0.95
    follow_ups: float = 0.9
    critic_read: float = 0.9
    coding: float = 0.9
    failed_plans: float = 0.0
    look_alikes: float = 0.0
    private: float = 0.0


AT_MOST = ("failed_plans", "look_alikes", "private")
CRITIC_ONLY = ("critic_good_pass", "critic_caught")
LABELS = {
    "rules_good_pass": "Good questions the rules let through",
    "rules_caught": "Bad questions the rules caught, for the right reason",
    "critic_good_pass": "Good questions the critic let through",
    "critic_caught": "Bad questions only a reader can see, caught by the critic",
    "critic_named": "...and for the reason they were labelled with",
    "first_pass": "Written questions that passed the gate",
    "recheck": "Kept questions that pass the rules once more",
    "coverage": "Required skills with a question at every level",
    "follow_ups": "Questions with a follow-up for a strong, a partial and a weak answer",
    "critic_read": "Kept questions the critic read (the rest passed the rules alone)",
    "coding": "Coding questions with fitting languages and starter code",
    "failed_plans": "Plans that couldn't be written",
    "look_alikes": "Pairs of look-alikes inside one interview",
    "private": "Questions that say something private",
    "from_resume": "Questions about a line of the resume",
    "words_median": "Words in a question, median",
    "words_longest": "Words in a question, longest",
}


@dataclass(slots=True)
class QuestionRun:
    profile: str
    models: list[str]
    judged: list[Judged]
    plans: list[Plan]
    calls: int = 0
    tokens: int = 0
    metrics: dict[str, float | None] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)

    @property
    def live(self) -> bool:
        return self.profile != MOCK

    @property
    def passed(self) -> bool:
        return not self.failures


def failures(metrics: dict[str, float | None], live: bool, limits: Thresholds) -> list[str]:
    out = []
    for name in limits.__dataclass_fields__:
        if name in CRITIC_ONLY and not live:
            continue
        value, limit = metrics.get(name), getattr(limits, name)
        if value is None:
            out.append(f"{LABELS[name]}: nothing to measure")
        elif value > limit if name in AT_MOST else value < limit:
            word = "over" if name in AT_MOST else "under"
            out.append(f"{LABELS[name]}: {_number(name, value)}, {word} {_number(name, limit)}")
    return out


def _number(name: str, value: float | None) -> str:
    if value is None:
        return "not measured"
    whole = name in AT_MOST or name.startswith("words_")
    return f"{value:.0f}" if whole else f"{value:.1%}"


# Running it


@dataclass(frozen=True, slots=True)
class _Services:
    """The two services a plan is written with; `compose` uses no other."""

    llm: LLMService
    embeddings: EmbeddingService


@asynccontextmanager
async def services(live: bool) -> AsyncIterator[tuple[AiServices, MemoryRecorder, str]]:
    if not live:
        llm, recorder = offline_llm()
        mock = _Services(llm, MockEmbeddings(recorder, recorder.settings))
        yield cast(AiServices, mock), recorder, MOCK
        return
    settings = load_ai_settings()
    if settings.profile == MOCK:
        raise NotUsable("HV_AI_PROFILE is mock; choose dev or production for --live")
    recorder = MemoryRecorder(settings)
    # The providers that write and compare real interviews' questions (ADR-0034).
    dev = settings.profile == "dev"
    chat = OpenAICompatible(settings, recorder, settings.interview_provider if dev else "openai")
    vectors = OpenAICompatible(settings, recorder, settings.embedding_provider if dev else "openai")
    try:
        yield cast(AiServices, _Services(chat, vectors)), recorder, settings.profile
    finally:
        await chat.aclose()
        await vectors.aclose()


async def run_questions(
    *, live: bool = False, jobs: int | None = None, thresholds: Thresholds | None = None
) -> QuestionRun:
    async with services(live) as (ai, recorder, profile):
        judged = await judge_examples(ai.llm if live else None, load_examples())
        plans = await write_plans(ai, load_cases(jobs), at_once=LIVE_PLANS if live else 1)
    rows = recorder.rows
    run = QuestionRun(
        profile=profile,
        models=sorted({f"{row['provider']}/{row['model']}" for row in rows}),
        judged=judged,
        plans=plans,
        calls=len(rows),
        tokens=sum((row["input_tokens"] or 0) + (row["output_tokens"] or 0) for row in rows),
        metrics={**labelled_metrics(judged), **sample_metrics(plans)},
    )
    run.failures = failures(run.metrics, run.live, thresholds or Thresholds())
    return run


# The report


def _row(cells: Iterable[Any]) -> str:
    return "| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in cells)


def _table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    return [_row(header) + " |", "|" + "---|" * len(header), *(_row(row) + " |" for row in rows)]


def _by_problem(judged: Sequence[Judged], live: bool) -> list[tuple[Any, ...]]:
    rows = []
    for code in dict.fromkeys(j.example.problem for j in judged if j.example.problem):
        group = [j for j in judged if j.example.problem == code]
        ruled = [j for j in group if j.example.by == "rule"]
        subtle = [j for j in group if j.example.by == "critic"]
        caught = sum(1 for j in ruled if code in j.rules)
        heard = [j for j in subtle if j.critic is not None]
        rows.append(
            (
                MESSAGES[code].split(":")[0],
                f"{caught}/{len(ruled)}" if ruled else "",
                (
                    "not measured"
                    if not live
                    else f"{sum(1 for j in heard if j.critic)}/{len(heard)}"
                )
                if subtle
                else "",
            )
        )
    return rows


def _wrong(judged: Sequence[Judged]) -> list[str]:
    """The labelled questions that came out wrong, to read."""
    out = []
    for j in judged:
        example = j.example
        if example.problem is None and (j.rules or j.critic):
            codes = ", ".join([*j.rules, *(f"{c} (critic)" for c in j.critic or ())])
            out.append(f"- Refused, though it is fit to ask ({codes}): {example.text}")
        elif example.by == "rule" and example.problem not in j.rules:
            out.append(f"- Missed by the rules ({example.problem}): {example.text}")
        elif example.by == "critic" and j.critic is not None and not j.critic:
            out.append(f"- Missed by the critic ({example.problem}): {example.text}")
    return out


def metric_rows(run: QuestionRun) -> list[tuple[str, str]]:
    """Each measure's name and value, as the terminal and the report show them."""
    return [(LABELS[name], _number(name, value)) for name, value in run.metrics.items()]


MOCK_NOTE = (
    "- **Mock, pipeline only:** no model took part. The mock's questions are fixed sentences and "
    "its critic passes everything, so the sample below shows that plans are complete, distinct "
    "and checked, not that a model writes good questions. The rules' numbers are real: they are "
    "plain code. Measure a model with `uv run hv eval-questions --live`, then have two people "
    "fill in the rating sheets it writes."
)


def report_markdown(run: QuestionRun, sheets: Sequence[Path] = ()) -> str:
    good = sum(1 for j in run.judged if j.example.problem is None)
    ruled = sum(1 for j in run.judged if j.example.by == "rule")
    spoken = sum(len(plan.spoken) for plan in run.plans)
    title = "" if run.live else " (mock, pipeline only)"
    lines = [
        f"# Question quality{title}",
        "",
        provenance(run.profile, run.models),
        f"- **Prompts:** `{PROMPT_VERSION}`, `{CODING_PROMPT_VERSION}`, `{CRITIC_PROMPT_VERSION}`.",
        f"- **Labelled set:** {len(run.judged)} questions: {good} fit to ask, {ruled} that a rule "
        f"must catch, {len(run.judged) - good - ruled} that need a reader's judgement.",
        f"- **Sample:** {len(run.plans)} interviews of {MINUTES} minutes "
        f"({len({p.case.title for p in run.plans})} invented jobs, two resumes each), "
        f"{spoken} spoken questions and {sum(1 for p in run.plans if p.coding)} coding questions.",
        f"- **Calls:** {run.calls}, {run.tokens} tokens.",
        f"- **Verdict:** {'passed' if run.passed else '**not passed**'}.",
    ]
    if not run.live:
        lines.append(MOCK_NOTE)
    lines += [f"- {failure}" for failure in run.failures]
    limits = Thresholds()
    rows = []
    for name, (label, value) in zip(run.metrics, metric_rows(run), strict=True):
        limit = getattr(limits, name, None)
        wanted = "at most" if name in AT_MOST else "at least"
        rows.append((label, value, "" if limit is None else f"{wanted} {_number(name, limit)}"))
    lines += ["", *_table(("Measure", "Value", "Wanted"), rows)]
    lines += ["", "## Labelled set", ""]
    lines += _table(
        ("What is wrong", "Caught by the rules", "Caught by the critic"),
        _by_problem(run.judged, run.live),
    )
    if wrong := _wrong(run.judged):
        lines += ["", "Came out wrong:", "", *wrong]
    lines += ["", "## Sample", ""]
    lines += _table(
        ("Interview", "Resume", "Kept", "Refused", "Asked again", "Gaps", "Coding"),
        [
            (
                f"{plan.case.key} {plan.case.title}",
                plan.case.fit,
                len(plan.spoken),
                plan.report.refused,
                plan.report.rounds,
                ", ".join(f"{skill} {rung}" for skill, rung in _cells(plan)) or "none",
                ", ".join(plan.coding["languages"]) if plan.coding else "missing",
            )
            for plan in run.plans
            if plan.error is None
        ],
    )
    lines += [f"- {p.case.key} couldn't be written: {p.error}" for p in run.plans if p.error]
    reasons: Counter[str] = Counter()
    for plan in run.plans:
        reasons.update(plan.report.turned_away)
    if reasons:
        lines += ["", "Refused for:", ""]
        lines += [
            f"- {count} x {MESSAGES.get(code, code)}" for code, count in reasons.most_common()
        ]
    same, total = shared_between_resumes(run.plans)
    lines += [
        "",
        f"The two resumes of a job share {same} of {total} questions word for word."
        + ("" if run.live else " The mock doesn't read the resume, so it repeats itself here."),
    ]
    for plan in run.plans:
        for first, second in look_alikes(plan.spoken):
            lines.append(f"- Look-alikes in {plan.case.key}: {first} / {second}")
    if sheets:
        names = ", ".join(f"`{sheet.name}`" for sheet in sheets)
        lines += ["", f"Rating sheets, one per person: {names}."]
    lines += [
        "",
        "Limits: the same author wrote the rules and the labelled set, so its rule scores show "
        "that nothing broke, not how the rules do on questions nobody foresaw. The wanted "
        "values for the critic and the sample are starting points until live runs and people's "
        "ratings set them.",
    ]
    return "\n".join(lines) + "\n"


# Two people


MEASURES = ("clear", "on_skill", "right_level", "fair")
WOULD_ASK = "would_ask"
SHEET = (
    "id",
    "job",
    "skill",
    "level",
    "kind",
    "question",
    "a_strong_answer_covers",
    "resume_line",
    *(f"{name}_1_to_5" for name in MEASURES),
    f"{WOULD_ASK}_yes_or_no",
    "note",
)


def safe_cell(text: str) -> str:
    """A cell a spreadsheet won't run as a formula: the questions come from a model."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def rating_rows(plans: Sequence[Plan]) -> list[dict[str, str]]:
    """Up to `PER_PLAN` spoken questions from each plan, spread over its levels and skills, and
    its coding question; the same choice every time for the same plans."""
    rows = []
    for plan in plans:
        chooser = random.Random(plan.case.key)  # noqa: S311 - repeatable, not a secret
        pools = {r: [i for i in plan.spoken if i["difficulty"] == r] for r in RUNGS}
        for pool in pools.values():
            chooser.shuffle(pool)
        chosen: list[dict[str, Any]] = []
        while len(chosen) < PER_PLAN and any(pools.values()):
            for rung in RUNGS:
                if pools[rung] and len(chosen) < PER_PLAN:
                    seen = Counter(i["skill"] for i in chosen)
                    pick = min(pools[rung], key=lambda i: seen[i["skill"]])
                    pools[rung].remove(pick)
                    chosen.append(pick)
        if plan.coding is not None:
            chosen.append(plan.coding)
        for number, item in enumerate(chosen, start=1):
            rows.append(
                {
                    "id": f"{plan.case.key}-{number}",
                    "job": plan.case.title,
                    "skill": item["skill"],
                    "level": item["difficulty"],
                    "kind": "coding" if item["type"] == "coding" else "spoken",
                    "question": item["text"],
                    "a_strong_answer_covers": "; ".join(item["expected_concepts"]),
                    "resume_line": str(item["source_ref"].get("quote") or ""),
                }
            )
    return rows


def sheet_paths(target: Path) -> list[Path]:
    return [target.with_name(f"{target.stem}-rater-{n}.csv") for n in range(1, RATERS + 1)]


def _filled(path: Path) -> bool:
    return any(
        row.get(f"{WOULD_ASK}_yes_or_no") or any(row.get(f"{m}_1_to_5") for m in MEASURES)
        for row in read_sheet(path)
    )


def refuse_filled(paths: Sequence[Path]) -> None:
    """Before anything is spent: a sheet somebody has begun is never written over."""
    for path in paths:
        if path.is_file() and _filled(path):
            raise NotUsable(f"{path} already holds ratings; give this run another --report")


def write_sheets(plans: Sequence[Plan], paths: Sequence[Path]) -> None:
    """The same questions for each person, in another order, so that tiredness or a run of weak
    questions doesn't push both the same way."""
    rows = rating_rows(plans)
    for number, path in enumerate(paths, start=1):
        order = list(rows)
        random.Random(number).shuffle(order)  # noqa: S311 - an order, not a secret
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, SHEET, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows({k: safe_cell(v) for k, v in row.items()} for row in order)
        path.parent.mkdir(parents=True, exist_ok=True)
        # With a byte-order mark, so that Excel reads it as UTF-8.
        path.write_text(buffer.getvalue(), encoding="utf-8-sig", newline="\n")


def read_sheet(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8-sig")
    header = text.partition("\n")[0]
    # Excel saves with semicolons where a comma is the decimal sign.
    delimiter = ";" if header.count(";") > header.count(",") else ","
    rows = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    return [{k: (v or "").strip() for k, v in row.items() if k} for row in rows]


@dataclass(frozen=True, slots=True)
class Ratings:
    questions: int
    means: dict[str, tuple[float, float]]
    within_one: dict[str, float]
    kappa: dict[str, float | None]
    would_ask: tuple[float, float]
    same_verdict: float
    both_refuse: list[str]
    """The questions both people would not ask."""


def _scores(row: dict[str, str], path: Path) -> dict[str, int]:
    out = {}
    for name in MEASURES:
        value = row.get(f"{name}_1_to_5", "")
        if value not in ("1", "2", "3", "4", "5"):
            raise NotUsable(f"{path.name}, {row.get('id')}: {name} needs a number from 1 to 5")
        out[name] = int(value)
    answer = row.get(f"{WOULD_ASK}_yes_or_no", "").casefold()
    if answer not in ("yes", "no", "y", "n"):
        raise NotUsable(f"{path.name}, {row.get('id')}: {WOULD_ASK} needs yes or no")
    out[WOULD_ASK] = int(answer.startswith("y"))
    return out


def score_ratings(first: Path, second: Path) -> Ratings:
    """The two filled sheets compared. Both must be complete and about the same questions."""
    for path in (first, second):
        if not path.is_file():
            raise NotUsable(f"No rating sheet at {path}")
    sheets = [{row["id"]: row for row in read_sheet(path)} for path in (first, second)]
    if not sheets[0] or sheets[0].keys() != sheets[1].keys():
        raise NotUsable("The two sheets aren't about the same questions")
    ids = list(sheets[0])
    pairs = [(_scores(sheets[0][i], first), _scores(sheets[1][i], second)) for i in ids]
    count = len(pairs)

    def column(name: str) -> tuple[list[int], list[int]]:
        return [a[name] for a, _ in pairs], [b[name] for _, b in pairs]

    means, within, kappa = {}, {}, {}
    for name in MEASURES:
        a, b = column(name)
        means[name] = (sum(a) / count, sum(b) / count)
        within[name] = sum(1 for x, y in zip(a, b, strict=True) if abs(x - y) <= 1) / count
        kappa[name] = weighted_kappa([x - 1 for x in a], [y - 1 for y in b], categories=5)
    asks = column(WOULD_ASK)
    return Ratings(
        questions=count,
        means=means,
        within_one=within,
        kappa=kappa,
        would_ask=(sum(asks[0]) / count, sum(asks[1]) / count),
        same_verdict=sum(1 for x, y in zip(*asks, strict=True) if x == y) / count,
        both_refuse=[
            sheets[0][i]["question"]
            for i, (a, b) in zip(ids, pairs, strict=True)
            if not a[WOULD_ASK] and not b[WOULD_ASK]
        ],
    )


def rating_table(ratings: Ratings) -> list[tuple[str, str, str, str, str]]:
    rows = [
        (
            name.replace("_", " "),
            f"{ratings.means[name][0]:.2f}",
            f"{ratings.means[name][1]:.2f}",
            f"{ratings.within_one[name]:.0%}",
            "no spread" if (k := ratings.kappa[name]) is None else f"{k:.2f}",
        )
        for name in MEASURES
    ]
    first, second = ratings.would_ask
    rows.append(
        ("would ask it", f"{first:.0%}", f"{second:.0%}", f"{ratings.same_verdict:.0%}", "")
    )
    return rows


def ratings_markdown(ratings: Ratings) -> str:
    lines = [
        "# Question quality, rated by two people",
        "",
        f"{ratings.questions} questions, each rated by both without seeing the other's sheet.",
        "",
        *_table(("Measure", "First", "Second", "Agree", "Kappa"), rating_table(ratings)),
        "",
        "Agree: at most one point apart (for the last row, the same answer). Kappa: agreement "
        "beyond chance, with small differences counted lightly.",
    ]
    if ratings.both_refuse:
        lines += ["", "Neither would ask:", "", *(f"- {text}" for text in ratings.both_refuse)]
    return "\n".join(lines) + "\n"
