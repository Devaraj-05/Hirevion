"""`hv eval-screening` (C8-41, ADR-0099): the v2 screening measured on the labelled scenarios.

Each scenario candidate is the parse a perfect reader would make, so this measures matching,
eligibility, scoring and ranking apart from parsing (`hv eval-resumes` measures that). The AI
steps use stand-ins unless the configured AI is asked for (`--ai live`):

- **embeddings:** bags of words, so passages that share words are close;
- **evidence:** a lexical reader that judges each criterion from the passages offered: a
  responsibility by the share of its words a line has, a skill by its name or another spelling
  (a related skill is partial), projects by the job skills they name. It quotes the line it
  judged from, so its answers pass the same checks as the AI's.

The run screens dev with the current settings, calibrates credits (for the ranking) and then
thresholds (for the categories) on dev alone, and screens test once with what dev chose.
"""

from __future__ import annotations

import hashlib
import math
import re
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from datetime import time as clock
from decimal import Decimal
from importlib.resources import files
from itertools import product
from typing import Any
from uuid import UUID

import yaml
from sqlalchemy import select, text

from hirevion_core.access.actor import Actor
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockEmbeddings, MockLLM
from hirevion_core.ai.settings import AiSettings, load_ai_settings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database, create_database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.roles import ensure_system_roles
from hirevion_core.ids import uuid7
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput
from hirevion_core.models import Application, Candidate, Document, ScreeningResult
from hirevion_core.screening import config, evidence, passages, scoring
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.runner import BUCKET_ORDER, rerank
from hirevion_core.settings import load_core_settings

from .screening_scenarios import AS_OF, JOB_BY_KEY, JOBS, JobSpec, Scenario

K = 10
RELEVANT = 2
"""The grade from which a candidate counts as relevant (good or strong)."""
TARGET_NDCG = 0.80
"""ADR-0016, kept by ADR-0099."""
TARGET_SKILLS = 0.95
"""Precision and recall of skill matches on a perfect parse (ADR-0099)."""
TARGET_ELIGIBILITY = 0.95
"""Eligibility accuracy on a perfect parse (ADR-0099)."""
CREDIT_GRID: dict[str, tuple[float, ...]] = {
    "mentioned": (0.25, 0.35, 0.5),
    "project": (0.6, 0.7, 0.8),
    "related": (0.2, 0.3, 0.4),
}
THRESHOLD_GRID: dict[str, tuple[float, ...]] = {
    "strong": (70, 75, 80, 85, 90),
    "good": (55, 60, 65, 70, 75),
    "partial": (35, 40, 45, 50, 55),
}


# Ranking measures


def ndcg_at(grades_in_order: Sequence[float], k: int = K) -> float:
    """Normalised discounted cumulative gain of a ranking, from graded labels (0 to 3)."""

    def dcg(grades: Sequence[float]) -> float:
        return sum((2**grade - 1) / math.log2(at + 2) for at, grade in enumerate(grades[:k]))

    ideal = dcg(sorted(grades_in_order, reverse=True))
    return dcg(grades_in_order) / ideal if ideal else 1.0


def precision_at(grades_in_order: Sequence[float], k: int = K, relevant: int = RELEVANT) -> float:
    top = grades_in_order[:k]
    return sum(1 for grade in top if grade >= relevant) / len(top) if top else 0.0


def recall_at(grades_in_order: Sequence[float], k: int = K, relevant: int = RELEVANT) -> float:
    wanted = sum(1 for grade in grades_in_order if grade >= relevant)
    found = sum(1 for grade in grades_in_order[:k] if grade >= relevant)
    return found / wanted if wanted else 1.0


def kendall_tau(first: Sequence[str], second: Sequence[str]) -> float:
    """How alike two orders of the same items are: 1 the same, -1 reversed."""
    at = {item: index for index, item in enumerate(second)}
    common = [item for item in first if item in at]
    pairs = concordant = 0
    for i, a in enumerate(common):
        for b in common[i + 1 :]:
            pairs += 1
            concordant += 1 if at[a] < at[b] else -1
    return concordant / pairs if pairs else 1.0


def top_overlap(first: Sequence[str], second: Sequence[str], k: int = K) -> float:
    top = set(first[:k])
    return len(top & set(second[:k])) / len(top) if top else 1.0


# Criterion measures


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: Counts) -> None:
        self.tp, self.fp, self.fn = self.tp + other.tp, self.fp + other.fp, self.fn + other.fn

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0


def skill_counts(
    truth: Mapping[str, str | None], records: Sequence[Mapping[str, Any]]
) -> tuple[Counts, int, int]:
    """A skill found is one the screening finds on the resume: shown, or itself shown below
    the evidence the job asks (partly shown); a related skill partly shown isn't the skill.
    Found rightly, it's one the resume has; the level is right when the best level found is the
    true one."""
    by_name = {str(record.get("name")): record for record in records}
    counts, right, judged = Counts(), 0, 0
    for name, level in truth.items():
        record = by_name.get(name) or {}
        found = record.get("status") == "match" or (
            record.get("status") == "partial" and record.get("match") in ("direct", "alternative")
        )
        if found and level is not None:
            counts.tp += 1
            judged += 1
            right += record.get("level") == level
        elif found:
            counts.fp += 1
        elif level is not None:
            counts.fn += 1
    return counts, right, judged


def duty_counts(truth: Sequence[str], criteria: Sequence[Mapping[str, Any]]) -> Counts:
    """A responsibility found is one judged shown or partly shown."""
    judged = {
        int(item["ordinal"]): str(item.get("status"))
        for item in criteria
        if item.get("kind") == "responsibility" and item.get("ordinal") is not None
    }
    counts = Counts()
    for index, wanted in enumerate(truth):
        found = judged.get(index) in ("match", "partial")
        shown = wanted != "absent"
        if found and shown:
            counts.tp += 1
        elif found:
            counts.fp += 1
        elif shown:
            counts.fn += 1
    return counts


# The stand-in AI

_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "and",
        "the",
        "for",
        "with",
        "into",
        "from",
        "that",
        "this",
        "their",
        "them",
        "was",
        "were",
        "are",
        "has",
        "have",
        "our",
        "who",
        "its",
    ]
)
_IRREGULAR = {"ran": "run", "built": "build", "wrote": "write", "led": "lead", "made": "make"}


def _stem(word: str) -> str:
    """A rough stem, so "tuned" and "tune", "queries" and "query" meet."""
    word = _IRREGULAR.get(word, word)
    for suffix, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)] + keep
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower()) if len(w) > 2 and w not in _STOP}


def bag(texts: Sequence[str], dimensions: int = 1536) -> list[list[float]]:
    """Bag-of-words vectors: texts that share words are close."""
    out = []
    for passage in texts:
        vector = [0.0] * dimensions
        vector[0] = 0.05  # never the zero vector
        for word in words(passage):
            slot = 1 + int(hashlib.sha256(word.encode()).hexdigest(), 16) % (dimensions - 1)
            vector[slot] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        out.append([value / norm for value in vector])
    return out


def _taxonomy() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Each curated skill's spellings, and the skills that relate to or imply it."""
    data = files("hirevion_core.jobs") / "data"
    spellings: dict[str, list[str]] = {}
    for name, _category, aliases in yaml.safe_load(
        (data / "skills.yaml").read_text(encoding="utf-8")
    ):
        spellings[str(name).lower()] = [str(name), *(str(alias) for alias in aliases or [])]
    near: dict[str, list[str]] = defaultdict(list)
    relations = yaml.safe_load((data / "skill_relations.yaml").read_text(encoding="utf-8"))
    for kind in ("implies", "related"):
        for first, second in relations.get(kind) or []:
            near[str(second).lower()].append(str(first))
            if kind == "related":
                near[str(first).lower()].append(str(second))
    return spellings, dict(near)


def _names_in(line: str, names: Iterable[str]) -> bool:
    lowered = line.lower()
    return any(
        re.search(rf"(?<![\w+#]){re.escape(name.lower())}(?![\w+#])", lowered) for name in names
    )


class LexicalReader:
    """Stands in for the evidence call: judges each criterion from the passages offered, and
    quotes the line it judged from."""

    _CRITERION = re.compile(r"^(C\d+) \| (\w+) \| (.*?) \| passages: (.*)$", re.M)
    _PASSAGE = re.compile(r'<passage id="(P\d+)" kind="\w+">\n(.*?)\n</passage>', re.S)

    def __init__(self) -> None:
        self.spellings, self.near = _taxonomy()

    def _spelled(self, name: str) -> list[str]:
        return self.spellings.get(name.lower(), [name])

    def _job_names(self, criterion: str) -> list[str]:
        job = next((j for j in JOBS if j.title in criterion or j.role in criterion), None)
        if job is None:
            return []
        return [spelling for skill in job.skills for spelling in self._spelled(skill.name)]

    def __call__(self, messages: Sequence[ChatMessage]) -> dict[str, Any]:
        sent = messages[-1]["content"]
        texts = dict(self._PASSAGE.findall(sent))
        verdicts = []
        for identifier, kind, criterion, offered in self._CRITERION.findall(sent):
            lines = [
                (passage, line.strip())
                for passage in offered.split(", ")
                if passage in texts
                for line in texts[passage].splitlines()
                if line.strip()
            ]
            status, cited = self.judge(kind, criterion, lines)
            verdicts.append(
                {
                    "criterion": identifier,
                    "status": status,
                    "evidence": [{"passage": cited[0], "quote": cited[1]}] if cited else [],
                    "reasoning": "Judged from the words of the passage",
                    "confidence": "medium",
                }
            )
        return {"verdicts": verdicts}

    def judge(
        self, kind: str, criterion: str, lines: Sequence[tuple[str, str]]
    ) -> tuple[str, tuple[str, str] | None]:
        if not lines:
            return "unknown", None
        if kind == "skill":
            name = criterion.split(" (")[0]
            for passage, line in lines:
                if _names_in(line, self._spelled(name)):
                    return "match", (passage, line)
            near = [s for other in self.near.get(name.lower(), []) for s in self._spelled(other)]
            for passage, line in lines:
                if near and _names_in(line, near):
                    return "partial", (passage, line)
            return "no_match", None
        if kind == "projects":
            names = self._job_names(criterion)

            def hits(pair: tuple[str, str]) -> int:
                return sum(_names_in(pair[1], [name]) for name in names)

            best = max(lines, key=hits)
            if hits(best) >= 2:
                return "match", best
            return ("partial", best) if hits(best) == 1 else ("no_match", None)
        if kind == "seniority":
            return "unknown", None
        wanted = words(criterion)
        best = max(lines, key=lambda pair: len(wanted & words(pair[1])))
        share = len(wanted & words(best[1])) / len(wanted) if wanted else 0.0
        if share >= 0.75:
            return "match", best
        return ("partial", best) if share >= 0.4 else ("no_match", None)


def stand_in_ai(db: Database) -> AiServices:
    ai = build_ai(AiSettings(profile="mock"), db)  # type: ignore[call-arg]
    if not isinstance(ai.llm, MockLLM) or not isinstance(ai.embeddings, MockEmbeddings):
        raise TypeError("the stand-ins script the mock AI")
    ai.llm.scripted[evidence.PURPOSE] = LexicalReader()
    dimensions = ai.embeddings.settings.embedding_dimensions
    for purpose in (passages.RESUME_PURPOSE, passages.JOB_PURPOSE):
        ai.embeddings.scripted[purpose] = lambda texts: bag(texts, dimensions)
    return ai


# One screened scenario


@dataclass
class Row:
    scenario: Scenario
    rank: int | None
    bucket: str | None
    score: int
    category: str | None
    eligibility: str | None
    coverage: float | None
    relevant_months: int | None
    seconds: float
    matching: dict[str, Any] = field(default_factory=dict)
    assessed: dict[str, Any] | None = None
    contexts: dict[int, str] = field(default_factory=dict)


def ranked(rows: Sequence[Row]) -> list[Row]:
    """As the job's ranking ordered them (`runner.rerank`); the unranked last."""
    return sorted(rows, key=lambda row: (row.rank is None, row.rank or 0, row.scenario.id))


def offline_order(rows: Sequence[Row], scores: Mapping[str, Mapping[str, Any]]) -> list[Row]:
    """The ranking with other scores: bucket first, then score, must-have score and relevant
    months, as `runner.rerank` orders them."""

    def key(row: Row) -> tuple[Any, ...]:
        scored = scores[row.scenario.id]
        return (
            BUCKET_ORDER.get(row.bucket or "eligible", 0),
            -int(scored["score"]),
            -float(scored.get("must_have_score") or 0.0),
            -(row.relevant_months or 0),
            row.scenario.id,
        )

    return sorted(rows, key=key)


# Measures of a run


@dataclass
class Measures:
    screened: int = 0
    ndcg: float = 0.0
    precision: float = 0.0
    recall: float = 0.0
    skills: Counts = field(default_factory=Counts)
    levels_right: int = 0
    levels_judged: int = 0
    duties: Counts = field(default_factory=Counts)
    eligibility_right: int = 0
    confusion: Counter[tuple[str, str]] = field(default_factory=Counter)
    categories: Counter[tuple[str, str]] = field(default_factory=Counter)
    """(the category the match calls for, the one given): candidates."""
    coverage: float = 0.0
    review_share: float = 0.0
    per_job: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    per_family: dict[str, tuple[float, float, str]] = field(default_factory=dict)
    seconds: list[float] = field(default_factory=list)

    @property
    def eligibility(self) -> float:
        return self.eligibility_right / self.screened if self.screened else 0.0

    @property
    def level_accuracy(self) -> float:
        return self.levels_right / self.levels_judged if self.levels_judged else 1.0

    def met(self) -> bool:
        return (
            self.screened > 0
            and self.ndcg >= TARGET_NDCG
            and self.skills.precision >= TARGET_SKILLS
            and self.skills.recall >= TARGET_SKILLS
            and self.eligibility >= TARGET_ELIGIBILITY
        )


def measure(rows: Sequence[Row]) -> Measures:
    out = Measures(screened=len(rows))
    by_job: dict[str, list[Row]] = defaultdict(list)
    by_family: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        by_job[row.scenario.job].append(row)
        by_family[row.scenario.family].append(row)
        counts, right, judged = skill_counts(row.scenario.skills, row.matching.get("skills") or [])
        out.skills.add(counts)
        out.levels_right += right
        out.levels_judged += judged
        out.duties.add(duty_counts(row.scenario.duties, row.matching.get("criteria") or []))
        out.eligibility_right += row.eligibility == row.scenario.eligibility
        out.confusion[(row.scenario.eligibility, row.eligibility or "none")] += 1
        out.categories[(row.scenario.category, row.category or "none")] += 1
        out.seconds.append(row.seconds)
    for job, mine in sorted(by_job.items()):
        grades = [row.scenario.grade for row in ranked(mine)]
        out.per_job[job] = (ndcg_at(grades), precision_at(grades), recall_at(grades))
    if out.per_job:
        out.ndcg = statistics.fmean(values[0] for values in out.per_job.values())
        out.precision = statistics.fmean(values[1] for values in out.per_job.values())
        out.recall = statistics.fmean(values[2] for values in out.per_job.values())
    covered = [row.coverage for row in rows if row.coverage is not None]
    out.coverage = statistics.fmean(covered) if covered else 0.0
    out.review_share = sum(row.category == "review" for row in rows) / len(rows) if rows else 0.0
    for family, mine in by_family.items():
        usual = Counter(row.category or "none" for row in mine).most_common(1)[0][0]
        out.per_family[family] = (
            statistics.fmean(row.score for row in mine),
            sum(row.eligibility == row.scenario.eligibility for row in mine) / len(mine),
            usual,
        )
    return out


def stability(first: Sequence[Row], second: Sequence[Row]) -> tuple[float, float]:
    """Mean top-10 overlap and Kendall's tau of two runs' rankings, job by job."""
    overlaps, taus = [], []
    for job in sorted({row.scenario.job for row in first}):
        a = [row.scenario.id for row in ranked([r for r in first if r.scenario.job == job])]
        b = [row.scenario.id for row in ranked([r for r in second if r.scenario.job == job])]
        overlaps.append(top_overlap(a, b))
        taus.append(kendall_tau(a, b))
    return (statistics.fmean(overlaps), statistics.fmean(taus)) if overlaps else (1.0, 1.0)


# Calibration (dev only)


@dataclass
class Calibration:
    settings: config.Config
    credits_table: list[tuple[dict[str, float], float, float]]
    """Each credit setting tried, with its NDCG@10 and category agreement on dev."""
    thresholds_table: list[tuple[dict[str, float], float]]
    ndcg_before: float
    ndcg_after: float
    agreement_before: float
    agreement_after: float


def rescore(rows: Sequence[Row], settings: config.Config) -> dict[str, dict[str, Any]]:
    """Each row scored again from its matching record, as `scoring.score` would with
    `settings` (no AI: the record holds the evidence)."""
    return {
        row.scenario.id: scoring.score(
            row.matching,
            row.assessed,
            experience_min=float(JOB_BY_KEY[row.scenario.job].experience_min),
            settings=settings,
            project_contexts=row.contexts,
        )
        for row in rows
    }


def category_of(score: float, coverage: float | None, thresholds: Mapping[str, float]) -> str:
    if coverage is not None and coverage < float(thresholds.get("coverage", 0.0)):
        return "review"
    for name in ("strong", "good", "partial"):
        if score >= float(thresholds[name]):
            return name
    return "limited"


def agreement(
    rows: Sequence[Row], scores: Mapping[str, Mapping[str, Any]], thresholds: Mapping[str, float]
) -> float:
    """The share of candidates whose category is the one their match calls for."""
    if not rows:
        return 0.0
    right = sum(
        category_of(
            float(scores[row.scenario.id]["score"]),
            scores[row.scenario.id].get("evidence_coverage"),
            thresholds,
        )
        == row.scenario.category
        for row in rows
    )
    return right / len(rows)


def ranking_ndcg(rows: Sequence[Row], scores: Mapping[str, Mapping[str, Any]]) -> float:
    by_job: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        by_job[row.scenario.job].append(row)
    values = [
        ndcg_at([row.scenario.grade for row in offline_order(mine, scores)])
        for mine in by_job.values()
    ]
    return statistics.fmean(values) if values else 0.0


def _distance(chosen: Mapping[str, float], base: Mapping[str, float]) -> float:
    return sum(abs(float(chosen[name]) - float(base[name])) for name in chosen)


def _thresholds(base: config.Config) -> list[dict[str, float]]:
    return [
        {**base.thresholds, "strong": strong, "good": good, "partial": partial}
        for strong, good, partial in product(*THRESHOLD_GRID.values())
        if strong > good > partial
    ]


def calibrate(rows: Sequence[Row], base: config.Config) -> Calibration:
    """Credits and thresholds together, on `rows` (dev): the best ranking first, then the most
    categories as the match calls for. Ties go to the setting nearest `base`, so nothing moves
    without a reason."""
    before = rescore(rows, base)
    candidates = _thresholds(base)

    def best_thresholds(scores: Mapping[str, Mapping[str, Any]]) -> tuple[dict[str, float], float]:
        return max(
            ((values, agreement(rows, scores, values)) for values in candidates),
            key=lambda entry: (round(entry[1], 4), -_distance(entry[0], base.thresholds)),
        )

    credit_table: list[tuple[dict[str, float], float, float]] = []
    for values in product(*CREDIT_GRID.values()):
        credits = {**base.credits, **dict(zip(CREDIT_GRID, values, strict=True))}
        if credits["project"] < credits["mentioned"]:
            continue
        scores = rescore(rows, replace(base, credits=credits))
        credit_table.append((credits, ranking_ndcg(rows, scores), best_thresholds(scores)[1]))
    credit_table.sort(
        key=lambda entry: (
            -round(entry[1], 4),
            -round(entry[2], 4),
            _distance(entry[0], base.credits),
        )
    )
    best_credits = credit_table[0][0]
    tuned = rescore(rows, replace(base, credits=best_credits))
    threshold_table = sorted(
        ((values, agreement(rows, tuned, values)) for values in candidates),
        key=lambda entry: (-round(entry[1], 4), _distance(entry[0], base.thresholds)),
    )
    best_thresholds_found = threshold_table[0][0]
    return Calibration(
        settings=replace(base, credits=best_credits, thresholds=best_thresholds_found),
        credits_table=credit_table,
        thresholds_table=threshold_table,
        ndcg_before=ranking_ndcg(rows, before),
        ndcg_after=ranking_ndcg(rows, tuned),
        agreement_before=agreement(rows, before, base.thresholds),
        agreement_after=agreement(rows, tuned, best_thresholds_found),
    )


# Running the screening


def job_changes(spec: JobSpec) -> JobChanges:
    return JobChanges(
        title=spec.title,
        experience_min=Decimal(spec.experience_min),
        responsibilities=[duty.asked for duty in spec.duties],
        skills=[
            SkillInput(
                skill.name,
                skill.importance,
                mandatory=skill.mandatory,
                min_evidence=skill.min_evidence,
                weight=skill.weight,
            )
            for skill in spec.skills
        ],
        requirements=[
            RequirementInput(
                requirement.kind,
                requirement.statement,
                dict(requirement.rule),
                mandatory=True,
                on_fail=requirement.on_fail,
                if_absent=requirement.if_absent,
            )
            for requirement in spec.requirements
        ],
    )


async def organisation(admin: Database) -> Actor:
    """A new evaluation organisation with a recruiter of its own."""
    org_id, user_id = uuid7(), uuid7()
    async with admin.unscoped() as session:
        await session.execute(
            text("INSERT INTO organizations (id, name, slug) VALUES (:id, :name, :slug)"),
            {
                "id": org_id,
                "name": "Screening evaluation",
                "slug": f"screening-eval-{org_id.hex[-12:]}",
            },
        )
        await ensure_system_roles(session, org_id)
        await session.execute(
            text(
                "INSERT INTO users (id, organization_id, email, name, status) "
                "VALUES (:id, :org, :email, 'Screening Evaluator', 'active')"
            ),
            {"id": user_id, "org": org_id, "email": f"eval-{user_id.hex[-12:]}@example.test"},
        )
    return Actor(user_id, org_id, frozenset(permissions_for(["recruiter"])))


def _row(
    item: Scenario,
    application: Application,
    result: ScreeningResult | None,
    seconds: float,
) -> Row:
    contexts = {
        at: str(project.get("context") or "")
        for at, project in enumerate(item.profile.get("projects") or [])
    }
    if result is None:
        return Row(item, application.rank, application.bucket, 0, None, None, None, None, seconds)
    return Row(
        scenario=item,
        rank=application.rank,
        bucket=application.bucket,
        score=int(result.score),
        category=result.match_category,
        eligibility=str((result.eligibility or {}).get("status") or "") or None,
        coverage=None if result.evidence_coverage is None else float(result.evidence_coverage),
        relevant_months=result.relevant_months,
        seconds=seconds,
        matching=dict(result.criteria or {}),
        assessed=dict(result.eligibility) if result.eligibility else None,
        contexts=contexts,
    )


async def screen(
    db: Database,
    ai: AiServices,
    actor: Actor,
    items: Sequence[Scenario],
    *,
    settings: config.Config | None,
    label: str,
    log: Callable[[str], None],
) -> list[Row]:
    """Makes each scenario job afresh (so no result is reused from another run), applies its
    candidates as the pipeline does, screens and ranks them."""
    org = actor.organization_id
    uploaded = datetime.combine(AS_OF, clock(9), tzinfo=UTC)
    rows: list[Row] = []
    for spec in JOBS:
        mine = {item.email.lower(): item for item in items if item.job == spec.key}
        if not mine:
            continue
        async with db.tenant(org) as session:
            job = await jobs.create_job(session, actor, job_changes(spec))
            if settings is not None:
                await config.save(
                    session, actor, job.id, credits=settings.credits, thresholds=settings.thresholds
                )
            for item in mine.values():
                document = Document(
                    organization_id=org,
                    kind="resume",
                    job_id=job.id,
                    sha256=hashlib.sha256(f"{label}:{job.id}:{item.id}".encode()).hexdigest(),
                    filename=f"{item.id}.txt",
                    content_type="text/plain",
                    size=len(item.text.encode()),
                    text=item.text,
                    status="parsed",
                    created_by=actor.user_id,
                    created_at=uploaded,
                )
                session.add(document)
                await session.flush()
                parsed = ResumeResult(dict(item.profile), 0, "oracle")
                await profiles.build(session, document, parsed, flags={}, embedding=None)
                document.extraction = dict(item.profile)
            job_id = job.id
            applications = list(
                (
                    await session.scalars(
                        select(Application.id).where(Application.job_id == job_id)
                    )
                ).all()
            )
        log(f"{label}: screening {len(applications)} candidates for {spec.title}")
        timing: dict[UUID, float] = {}
        for application_id in applications:
            started = time.perf_counter()
            await screen_application(db, ai, org, application_id)
            timing[application_id] = time.perf_counter() - started
        async with db.tenant(org) as session:
            await rerank(session, job_id)
            found = (
                await session.execute(
                    select(Application, ScreeningResult, Candidate.email)
                    .join(Candidate, Candidate.id == Application.candidate_id)
                    .outerjoin(
                        ScreeningResult, ScreeningResult.id == Application.screening_result_id
                    )
                    .where(Application.job_id == job_id)
                )
            ).all()
        for application, result, email in found:
            item = mine[str(email).lower()]
            rows.append(_row(item, application, result, timing.get(application.id, 0.0)))
    return rows


@dataclass
class Outcome:
    ai: str
    dev: Measures
    calibration: Calibration | None
    test: Measures | None
    stable: tuple[float, float] | None
    base: config.Config
    model: str = "stand-ins"


async def evaluate(
    items: Sequence[Scenario],
    *,
    live: bool,
    calibrate_on_dev: bool,
    runs: int,
    log: Callable[[str], None],
) -> Outcome:
    """Dev with the current settings (twice when `runs` is 2), calibration on dev, then test
    once with what dev chose."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    ai = build_ai(load_ai_settings(), db) if live else stand_in_ai(db)
    try:
        actor = await organisation(admin)
        base = config.built_in()
        dev_items = [item for item in items if item.split == "dev"]
        test_items = [item for item in items if item.split == "test"]
        dev = await screen(db, ai, actor, dev_items, settings=None, label="dev", log=log)
        stable = None
        if runs > 1 and dev_items:
            again = await screen(db, ai, actor, dev_items, settings=None, label="dev-2", log=log)
            stable = stability(dev, again)
        calibration = calibrate(dev, base) if calibrate_on_dev and dev else None
        test = None
        if test_items:
            chosen = calibration.settings if calibration is not None else None
            rows = await screen(db, ai, actor, test_items, settings=chosen, label="test", log=log)
            test = measure(rows)
        model = next((str(row.matching.get("model")) for row in dev if row.matching), "none")
        return Outcome(
            ai="live" if live else "stand-ins",
            dev=measure(dev),
            calibration=calibration,
            test=test,
            stable=stable,
            base=base,
            model="stand-ins" if not live else model,
        )
    finally:
        await ai.aclose()
        await db.dispose()
        await admin.dispose()


# The report


_ORDER = {"strong": 0, "good": 1, "partial": 2, "limited": 3, "review": 4, "none": 5}


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _measures_table(measures: Measures) -> list[str]:
    seconds = sorted(measures.seconds)
    p50 = statistics.median(seconds) if seconds else 0.0
    p95 = seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))] if seconds else 0.0
    return [
        "| Measure | Value |",
        "|---|---|",
        f"| Candidates screened | {measures.screened} |",
        f"| NDCG@{K} (mean of the jobs) | {measures.ndcg:.3f} |",
        f"| P@{K} / R@{K} (grade 2 and up) | {measures.precision:.2f} / {measures.recall:.2f} |",
        f"| Skill matches: precision / recall | {measures.skills.precision:.3f} / "
        f"{measures.skills.recall:.3f} |",
        f"| Skill level right, of those found | {_pct(measures.level_accuracy)} |",
        f"| Responsibilities: precision / recall | {measures.duties.precision:.3f} / "
        f"{measures.duties.recall:.3f} |",
        f"| Eligibility accuracy | {_pct(measures.eligibility)} |",
        f"| Evidence coverage (mean) / in review | {_pct(measures.coverage)} / "
        f"{_pct(measures.review_share)} |",
        f"| Seconds per candidate: p50 / p95 / total | {p50:.2f} / {p95:.2f} / "
        f"{sum(seconds):.0f} |",
        "",
        f"| Job | NDCG@{K} | P@{K} | R@{K} |",
        "|---|---|---|---|",
        *(
            f"| {job} | {values[0]:.3f} | {values[1]:.2f} | {values[2]:.2f} |"
            for job, values in measures.per_job.items()
        ),
        "",
        "| Family | Mean score | Eligibility right | Usual category |",
        "|---|---|---|---|",
        *(
            f"| {family} | {values[0]:.0f} | {_pct(values[1])} | {values[2]} |"
            for family, values in sorted(measures.per_family.items())
        ),
        "",
        "| True eligibility | Found | Candidates |",
        "|---|---|---|",
        *(
            f"| {truth} | {found} | {count} |"
            for (truth, found), count in sorted(measures.confusion.items())
        ),
        "",
        "| The match calls for | Category given | Candidates |",
        "|---|---|---|",
        *(
            f"| {wanted} | {given} | {count} |"
            for (wanted, given), count in sorted(
                measures.categories.items(),
                key=lambda entry: (_ORDER.get(entry[0][0], 9), _ORDER.get(entry[0][1], 9)),
            )
        ),
        "",
    ]


def _setting(values: Mapping[str, float], names: Iterable[str]) -> str:
    return ", ".join(f"{name} {float(values[name]):g}" for name in names)


def markdown(outcome: Outcome) -> str:
    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    final = outcome.test or outcome.dev
    verdict = "met" if final.met() else "**not met**"
    how = (
        " (bag-of-words embeddings and a lexical reader stand in for the AI; `--ai live` uses "
        "the configured AI)"
        if outcome.ai == "stand-ins"
        else f" ({outcome.model})"
    )
    lines = [
        "# Screening evaluation (v2)",
        "",
        f"- **Run:** {when}. AI steps: {outcome.ai}{how}.",
        "- **Set:** the labelled scenarios of `hv synth-resumes --scenarios`: 4 jobs, 12 "
        "families, 4 variants. Each candidate is the parse a perfect reader would make, as of "
        f"{AS_OF}, so parsing is left out (`hv eval-resumes` measures it). Dev is variants 0 and "
        "1, test 2 and 3.",
        f"- **Targets (ADR-0099), on {'test' if outcome.test else 'dev'}:** NDCG@{K} ≥ "
        f"{TARGET_NDCG:.2f}, skill matches precision and recall ≥ {TARGET_SKILLS:.2f}, "
        f"eligibility accuracy ≥ {TARGET_ELIGIBILITY:.2f}: {verdict}.",
        f"- **Versions:** evidence prompt `{evidence.PROMPT_VERSION}`, scoring "
        f"v{scoring.SCORING_VERSION}.",
        "",
        "## Dev, with the settings before calibration",
        "",
        *_measures_table(outcome.dev),
    ]
    if outcome.stable is not None:
        overlap, tau = outcome.stable
        lines += [
            "## Stability",
            "",
            f"Dev screened twice, on new jobs: top-{K} overlap {overlap:.2f}, Kendall's tau "
            f"{tau:.2f}.",
            "",
        ]
    calibration = outcome.calibration
    if calibration is not None:
        base = outcome.base
        names = list(CREDIT_GRID)
        lines += [
            "## Calibration, on dev only",
            "",
            f"- **Credits, for the ranking:** {_setting(calibration.settings.credits, names)} "
            f"(before: {_setting(base.credits, names)}). Dev NDCG@{K} "
            f"{calibration.ndcg_before:.3f} → {calibration.ndcg_after:.3f}.",
            "- **Thresholds, for the categories:** "
            f"{_setting(calibration.settings.thresholds, THRESHOLD_GRID)} (before: "
            f"{_setting(base.thresholds, THRESHOLD_GRID)}). Categories as the match calls for "
            f"{_pct(calibration.agreement_before)} → {_pct(calibration.agreement_after)}.",
            "",
            f"| Credits ({', '.join(names)}) | Dev NDCG@{K} | Category agreement |",
            "|---|---|---|",
            *(
                f"| {', '.join(f'{credits[name]:g}' for name in names)} | {ndcg:.3f} | "
                f"{_pct(agree)} |"
                for credits, ndcg, agree in calibration.credits_table[:8]
            ),
            "",
            "| Thresholds (strong, good, partial) | Category agreement |",
            "|---|---|",
            *(
                f"| {', '.join(f'{values[name]:g}' for name in THRESHOLD_GRID)} | {_pct(agree)} |"
                for values, agree in calibration.thresholds_table[:8]
            ),
            "",
        ]
    if outcome.test is not None:
        lines += [
            "## Test, once, with the settings dev chose",
            "",
            *_measures_table(outcome.test),
        ]
    return "\n".join(lines).rstrip() + "\n"
