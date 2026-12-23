"""`hv eval-screening --labels` and `hv eval-resumes --labels` (Q30; ADR-0131): your own resumes
through the real reading and screening, compared with what people said about them.

- **What runs:** the files go through the document pipeline and the screening as uploads do, in an
  organisation made for the run, on in-memory file storage. Afterwards everything of that
  organisation is deleted, whatever happened.
- **What is compared:** the category, whether the must-haves are met, the job's skills and the
  years of work; and, where a labeller typed them, how the name, address, phone and companies were
  read. Each labeller is compared with the tool, and with the other labellers: people don't always
  agree, and the tool can't agree with both.
- **What is written:** counts and shares only. No name, no file name, nothing from a resume.
- **With stand-ins for the AI it isn't an accuracy result,** and the report says so first."""

from __future__ import annotations

import asyncio
import math
import random
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select, text

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import AccessError
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.db.base import Base
from hirevion_core.db.session import Database, create_database
from hirevion_core.documents import intake
from hirevion_core.documents.pii import normalise_phone
from hirevion_core.documents.pipeline import DocumentServices, process_document
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.models import Application, Document, ScreeningResult
from hirevion_core.screening import evidence, scoring
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.runner import rerank
from hirevion_core.settings import load_core_settings

from .labelled_set import CATEGORIES, GRADES, Label, OwnJob, OwnSet
from .resume_eval import (
    FieldScore,
    _fuzzy,
    _MemoryBlobs,
    _scanner,
    _value,
    _values,
    score_list,
    score_value,
)
from .screening_eval import Counts, K, ndcg_at, organisation, skill_counts, stand_in_ai

FEW = 30
"""Below this many labelled resumes the report says that its numbers are only a hint."""
ROUNDS = 2000

Interval = tuple[float, float]


# Measures


def wilson(k: int, n: int) -> Interval:
    """The 95% interval of a share: right for small counts and for 0 of n, where the usual one
    claims to be certain."""
    if n == 0:
        return 0.0, 1.0
    z, share = 1.959964, k / n
    middle = share + z * z / (2 * n)
    spread = z * math.sqrt(share * (1 - share) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)


def kappa(pairs: Sequence[tuple[str, str]], *, weighted: bool = False) -> float | None:
    """Cohen's kappa: the agreement beyond what chance gives, 1 for full and 0 for none. With
    `weighted`, one category apart counts less than three (quadratic weights). None when it can't
    be said: no pairs, or everyone in one category."""
    if not pairs:
        return None
    n, last = len(pairs), len(CATEGORIES) - 1

    def off(a: str, b: str) -> float:
        if weighted:
            return ((GRADES[a] - GRADES[b]) / last) ** 2
        return float(a != b)

    first, second = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    seen = sum(off(a, b) for a, b in pairs) / n
    chance = sum(first[a] * second[b] * off(a, b) for a in first for b in second) / (n * n)
    return None if chance == 0 else 1 - seen / chance


def resampled[T](items: Sequence[T], measure: Callable[[Sequence[T]], float | None]) -> Interval:
    """The 95% interval of any measure, by drawing the same number of items again and again. The
    draws are the same on every run."""
    draw = random.Random(7)  # noqa: S311
    found = sorted(
        value
        for _ in range(ROUNDS)
        if (value := measure(draw.choices(items, k=len(items)))) is not None
    )
    if not found:
        return 0.0, 0.0
    return found[int(0.025 * (len(found) - 1))], found[math.ceil(0.975 * (len(found) - 1))]


def tau_b(pairs: Sequence[tuple[float, float]]) -> float | None:
    """Kendall's tau-b: whether two orders agree, where many people share a grade."""
    agree = ties_a = ties_b = total = 0
    for i, (a, b) in enumerate(pairs):
        for c, d in pairs[i + 1 :]:
            total += 1
            ties_a += a == c
            ties_b += b == d
            agree += ((a > c) - (a < c)) * ((b > d) - (b < d))
    under = math.sqrt((total - ties_a) * (total - ties_b))
    return agree / under if under else None


# One resume through the tool


@dataclass(frozen=True, slots=True)
class Found:
    """What the tool made of one resume."""

    job: str
    kind: str
    read: bool
    category: str | None = None
    """`review` when it left the resume to a person."""
    eligibility: str | None = None
    rank: int | None = None
    skills: Sequence[Mapping[str, Any]] = ()
    years: float | None = None
    fields: Mapping[str, Any] = field(default_factory=dict)
    seconds: float = 0.0


@dataclass
class Compared:
    """The tool against one labeller."""

    labelled: int = 0
    unread: int = 0
    left_to_a_person: int = 0
    categories: list[tuple[str, str]] = field(default_factory=list)
    """(the person's, the tool's), where both gave one."""
    qualified_turned_away: tuple[int, int] = (0, 0)
    """Of those the person says meet the must-haves: how many the tool says don't."""
    unqualified_let_through: tuple[int, int] = (0, 0)
    must_haves_left_open: int = 0
    skills: Counts = field(default_factory=Counts)
    skills_judged: int = 0
    year_errors: list[float] = field(default_factory=list)
    reading: dict[str, FieldScore] = field(default_factory=dict)
    order: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    """By job: (the person's grade, the tool's rank)."""
    by_kind: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    by_job: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    @property
    def agreed(self) -> int:
        return sum(a == b for a, b in self.categories)

    def ndcg(self) -> float | None:
        values = [
            ndcg_at([grade for grade, _ in sorted(pairs, key=lambda pair: pair[1])])
            for pairs in self.order.values()
            if len(pairs) > 1
        ]
        return statistics.fmean(values) if values else None

    def tau(self) -> float | None:
        # A better rank is a smaller number.
        values = [
            value
            for pairs in self.order.values()
            if (value := tau_b([(grade, -rank) for grade, rank in pairs])) is not None
        ]
        return statistics.fmean(values) if values else None


def _reading(label: Label, fields: Mapping[str, Any]) -> dict[str, FieldScore]:
    """Only what the labeller typed: an empty cell says nothing."""
    out: dict[str, FieldScore] = {}
    read = dict(fields)
    if label.name:
        out["name"] = score_value(label.name, _value(read, "name"), _fuzzy)
    if label.email:
        out["email"] = score_value(
            label.email, _value(read, "email"), lambda a, b: a.lower() == b.lower()
        )
    if label.phone:
        out["phone"] = score_value(
            normalise_phone(label.phone),
            normalise_phone(_value(read, "phone") or ""),
            lambda a, b: a == b,
        )
    if label.companies is not None:
        out["companies"] = score_list(
            label.companies, _values(read.get("positions"), "company"), _fuzzy
        )
    return out


def compare(
    labels: Mapping[tuple[str, str], Label],
    found: Mapping[tuple[str, str], Found],
    jobs_by_key: Mapping[str, OwnJob],
) -> Compared:
    out = Compared()
    turned_away = qualified = let_through = unqualified = 0
    for key, label in labels.items():
        if key not in found:
            continue
        tool = found[key]
        out.labelled += 1
        for name, score in _reading(label, tool.fields).items():
            out.reading.setdefault(name, FieldScore()).add(score)
        if not tool.read:
            out.unread += 1
            continue
        if label.category is not None:
            if tool.category in CATEGORIES:
                pair = (label.category, str(tool.category))
                out.categories.append(pair)
                out.by_kind.setdefault(tool.kind, []).append(pair)
                out.by_job.setdefault(tool.job, []).append(pair)
            else:
                out.left_to_a_person += 1
            if tool.rank is not None:
                out.order.setdefault(tool.job, []).append((GRADES[label.category], tool.rank))
        if label.must_haves_met is not None:
            if label.must_haves_met:
                qualified += 1
                turned_away += tool.eligibility == "fail"
            else:
                unqualified += 1
                let_through += tool.eligibility == "pass"
            out.must_haves_left_open += tool.eligibility not in ("pass", "fail")
        if label.skills is not None:
            truth = {
                skill.name: "shown" if skill.name in label.skills else None
                for skill in jobs_by_key[tool.job].skills
            }
            out.skills.add(skill_counts(truth, tool.skills)[0])
            out.skills_judged += len(truth)
        if label.years is not None and tool.years is not None:
            out.year_errors.append(abs(label.years - tool.years))
    out.qualified_turned_away = (turned_away, qualified)
    out.unqualified_let_through = (let_through, unqualified)
    return out


def between_people(
    sheets: Sequence[Mapping[tuple[str, str], Label]],
) -> list[tuple[int, int, list[tuple[str, str]]]]:
    """Every two labellers' categories for the resumes both labelled."""
    out = []
    for i, one in enumerate(sheets):
        for j in range(i + 1, len(sheets)):
            pairs = [
                (str(label.category), str(sheets[j][key].category))
                for key, label in one.items()
                if label.category and key in sheets[j] and sheets[j][key].category
            ]
            out.append((i + 1, j + 1, pairs))
    return out


# Running


@dataclass
class Outcome:
    accuracy: bool
    """False when stand-ins or the mock took the AI's place."""
    profile: str
    model: str
    files: int
    jobs: int
    found: dict[tuple[str, str], Found]
    compared: list[Compared]
    people: list[tuple[int, int, list[tuple[str, str]]]]
    seconds: float
    cost: Decimal
    refused: Counter[str] = field(default_factory=Counter)


async def wipe(admin: Database, organization_id: UUID) -> None:
    """Deletes everything of the run's own organisation, its audit log included. Only an
    organisation this tool made is ever passed here; its slug is checked all the same."""
    async with admin.unscoped() as session:
        slug = await session.scalar(
            text("SELECT slug FROM organizations WHERE id = :o"), {"o": organization_id}
        )
        if not str(slug or "").startswith("screening-eval-"):
            raise RuntimeError("this isn't an evaluation's organisation")
        # The tables refer to each other in circles, and the audit log refuses deletion.
        await session.execute(text("SET LOCAL session_replication_role = replica"))
        for table in reversed(Base.metadata.sorted_tables):
            if "organization_id" in table.c:
                await session.execute(
                    table.delete().where(table.c.organization_id == organization_id)
                )
        await session.execute(
            text("DELETE FROM organizations WHERE id = :o"), {"o": organization_id}
        )


def _changes(job: OwnJob) -> JobChanges:
    return JobChanges(
        title=job.title,
        experience_min=Decimal(job.experience_min),
        responsibilities=list(job.responsibilities),
        skills=[
            SkillInput(skill.name, skill.importance, mandatory=skill.mandatory)
            for skill in job.skills
        ],
    )


def _years(extraction: Mapping[str, Any]) -> float | None:
    experience = (extraction.get("intelligence") or {}).get("experience") or {}
    months = (experience.get("professional") or {}).get("estimate")
    return None if months is None else round(float(months) / 12, 1)


async def _run_job(
    db: Database,
    ai: AiServices,
    actor: Actor,
    job: OwnJob,
    own: OwnSet,
    *,
    screening: bool,
    parallel: int,
    refused: Counter[str],
    log: Callable[[str], None],
) -> dict[tuple[str, str], Found]:
    org = actor.organization_id
    blobs = _MemoryBlobs()
    scanner, _ = await _scanner()
    services = DocumentServices(db=db, blobs=blobs, scanner=scanner, ai=ai, queue_entries=False)
    async with db.tenant(org) as session:
        job_id = (await jobs.create_job(session, actor, _changes(job))).id
    mine = [file for file in own.files if file.job == job.key]
    log(f"{job.key}: reading {len(mine)} resumes")
    ids: dict[UUID, Any] = {}
    out: dict[tuple[str, str], Found] = {}
    for file in mine:
        try:
            async with db.tenant(org) as session:
                document = await intake.submit_resume_file(
                    session,
                    actor,
                    job_id,
                    file.path.read_bytes(),
                    file.path.name,
                    blobs,
                    publish=False,
                )
                ids[document.id] = file
        except AccessError as error:
            refused[error.code] += 1
            out[file.key] = Found(job.key, file.kind, read=False)
    gate = asyncio.Semaphore(parallel)
    timing: dict[UUID, float] = defaultdict(float)

    async def read(document_id: UUID) -> None:
        async with gate:
            started = time.perf_counter()
            for attempt in range(3):
                try:
                    await process_document(services, org, document_id)
                    break
                except Exception as error:  # an outage: try again, as the consumer would
                    log(f"  trying one again after {type(error).__name__}")
                    await asyncio.sleep(5 * (attempt + 1))
            timing[document_id] += time.perf_counter() - started

    await asyncio.gather(*(read(document_id) for document_id in ids))
    async with db.tenant(org) as session:
        documents = {
            row.id: row
            for row in await session.scalars(select(Document).where(Document.job_id == job_id))
        }
        applications = {
            row.document_id: row.id
            for row in await session.scalars(
                select(Application).where(Application.job_id == job_id)
            )
        }
    if screening:
        log(f"{job.key}: screening {len(applications)}")
        for document_id, application_id in applications.items():
            started = time.perf_counter()
            await screen_application(db, ai, org, application_id)
            if document_id is not None:
                timing[document_id] += time.perf_counter() - started
        async with db.tenant(org) as session:
            await rerank(session, job_id)
    async with db.tenant(org) as session:
        results = {
            application.document_id: (application, result)
            for application, result in (
                await session.execute(
                    select(Application, ScreeningResult)
                    .outerjoin(
                        ScreeningResult, ScreeningResult.id == Application.screening_result_id
                    )
                    .where(Application.job_id == job_id)
                )
            ).all()
        }
    for document_id, file in ids.items():
        document = documents[document_id]
        extraction = dict(document.extraction or {})
        read_well = document.status == "parsed" and bool(extraction)
        if not read_well:
            refused[str(document.error_code or document.status)] += 1
        application, result = results.get(document_id, (None, None))
        out[file.key] = Found(
            job=job.key,
            kind=file.kind,
            read=read_well,
            category=result.match_category if result is not None else None,
            eligibility=str((result.eligibility or {}).get("status") or "") or None
            if result is not None
            else None,
            rank=application.rank if application is not None else None,
            skills=list((result.criteria or {}).get("skills") or []) if result is not None else [],
            years=_years(extraction),
            fields=extraction,
            seconds=timing[document_id],
        )
    return out


async def evaluate(
    own: OwnSet,
    *,
    live: bool,
    screening: bool = True,
    parallel: int = 2,
    database: str | None = None,
    log: Callable[[str], None],
) -> Outcome:
    core = load_core_settings()
    admin = create_database(core, "admin", database)
    db = create_database(core, "app", database)
    settings = load_ai_settings()
    ai = build_ai(settings, db) if live else stand_in_ai(db)
    real = live and settings.profile != "mock"
    actor: Actor | None = None
    try:
        actor = await organisation(admin)
        started = time.perf_counter()
        found: dict[tuple[str, str], Found] = {}
        refused: Counter[str] = Counter()
        for job in own.jobs.values():
            if any(file.job == job.key for file in own.files):
                found |= await _run_job(
                    db,
                    ai,
                    actor,
                    job,
                    own,
                    screening=screening,
                    parallel=parallel,
                    refused=refused,
                    log=log,
                )
        async with admin.unscoped() as session:
            cost = await session.scalar(
                text(
                    "SELECT coalesce(sum(cost_usd), 0) FROM ai_invocations "
                    "WHERE organization_id = :o"
                ),
                {"o": actor.organization_id},
            )
            models = (
                await session.scalars(
                    text(
                        "SELECT DISTINCT model FROM ai_invocations WHERE organization_id = :o "
                        "ORDER BY model"
                    ),
                    {"o": actor.organization_id},
                )
            ).all()
        return Outcome(
            accuracy=real,
            profile=settings.profile if live else "stand-ins",
            model=", ".join(str(model) for model in models) or "none",
            files=len(own.files),
            jobs=len({file.job for file in own.files}),
            found=found,
            compared=[compare(sheet, found, own.jobs) for sheet in own.labels],
            people=between_people(own.labels),
            seconds=time.perf_counter() - started,
            cost=Decimal(str(cost or 0)),
            refused=refused,
        )
    finally:
        try:
            if actor is not None:
                await wipe(admin, actor.organization_id)
                log("Everything of this run has been deleted from the database")
        finally:
            await ai.aclose()
            await db.dispose()
            await admin.dispose()


# The report


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


def _share(k: int, n: int) -> str:
    if n == 0:
        return "none labelled"
    low, high = wilson(k, n)
    return f"{k} of {n} ({_pct(k / n)}; 95% between {_pct(low)} and {_pct(high)})"


def _two(value: float) -> str:
    return f"{round(value, 2) + 0.0:.2f}"  # never "-0.00"


def _number(value: float | None, interval: Interval | None = None) -> str:
    if value is None:
        return "can't be said"
    if interval is None:
        return _two(value)
    return f"{_two(value)} (95% between {_two(interval[0])} and {_two(interval[1])})"


def _kappas(pairs: Sequence[tuple[str, str]]) -> tuple[str, str]:
    plain = kappa(pairs)
    weighted = kappa(pairs, weighted=True)
    return (
        _number(plain, resampled(pairs, kappa) if plain is not None else None),
        _number(
            weighted,
            resampled(pairs, lambda drawn: kappa(drawn, weighted=True))
            if weighted is not None
            else None,
        ),
    )


def _screening_part(compared: Compared) -> list[str]:
    plain, weighted = _kappas(compared.categories)
    given = len(compared.categories)
    lines = [
        "**Must-haves, the dangerous mistake first**",
        "",
        "| | |",
        "|---|---|",
        f"| Qualified, and the tool says not | **{_share(*compared.qualified_turned_away)}** |",
        f"| Not qualified, and the tool says yes | {_share(*compared.unqualified_let_through)} |",
        f"| Left to a person | {compared.must_haves_left_open} |",
        "",
        "**Category**",
        "",
        "| | |",
        "|---|---|",
        f"| The same category | {_share(compared.agreed, given)} |",
        f"| Cohen's kappa | {plain} |",
        f"| Kappa, near misses counting less | {weighted} |",
        f"| Left to a person | {compared.left_to_a_person} |",
        "",
        "**Order, skills and years**",
        "",
        "| | |",
        "|---|---|",
        f"| Ranking: NDCG@{K}, mean of the jobs | {_number(compared.ndcg())} |",
        f"| Ranking: Kendall's tau-b, mean of the jobs | {_number(compared.tau())} |",
    ]
    if compared.skills_judged:
        lines += [
            f"| Skills found that are there (precision) | {compared.skills.precision:.2f} |",
            f"| Skills there that are found (recall) | {compared.skills.recall:.2f} |",
        ]
    if compared.year_errors:
        close = sum(error <= 1 for error in compared.year_errors)
        lines += [
            f"| Years of work, mean error | {statistics.fmean(compared.year_errors):.1f} years |",
            f"| Years of work, within one year | {_share(close, len(compared.year_errors))} |",
        ]
    if given:
        lines += ["", "| The person says | The tool says | Resumes |", "|---|---|---|"]
        counted = Counter(compared.categories)
        lines += [
            f"| {a} | {b} | {counted[a, b]} |"
            for a in CATEGORIES
            for b in CATEGORIES
            if counted[a, b]
        ]
        for title, groups in (("Job", compared.by_job), ("File", compared.by_kind)):
            lines += ["", f"| {title} | The same category |", "|---|---|"]
            lines += [
                f"| {name} | {_share(sum(a == b for a, b in pairs), len(pairs))} |"
                for name, pairs in sorted(groups.items())
            ]
    return [*lines, ""]


def _reading_part(compared: Compared) -> list[str]:
    if not compared.reading:
        return ["Nobody typed a name, an address, a phone number or companies to compare.", ""]
    return [
        "| Read from the resume | Precision | Recall |",
        "|---|---|---|",
        *(
            f"| {name} | {score.precision:.2f} | {score.recall:.2f} |"
            for name, score in sorted(compared.reading.items())
        ),
        "",
    ]


def _timing(found: Iterable[Found]) -> str:
    seconds = sorted(one.seconds for one in found if one.seconds)
    if not seconds:
        return "none was read"
    slow = seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))]
    return (
        f"half of the resumes took {statistics.median(seconds):.1f} s or less, 95% took "
        f"{slow:.1f} s or less"
    )


def markdown(outcome: Outcome, *, screening: bool = True) -> str:
    what = "Screening" if screening else "Reading resumes"
    title = (
        f"# {what} on your own resumes" if outcome.accuracy else f"# {what}: a trial of the tool"
    )
    unread = sum(not one.read for one in outcome.found.values())
    labelled = max((one.labelled for one in outcome.compared), default=0)
    lines = [title, ""]
    if not outcome.accuracy:
        lines += [
            "> **This is not an accuracy result.** Simple stand-ins took the AI's place, so these "
            "numbers only show that the set and the tool work. Run it with `--ai live` and a real "
            "AI profile to measure the screening.",
            "",
        ]
    elif labelled < FEW:
        lines += [
            f"> **Too few to conclude from.** With {labelled} labelled resumes the true figures "
            f"can lie anywhere in the ranges given. Label at least {FEW}, better 100 or more.",
            "",
        ]
    lines += [
        f"- **Run:** {datetime.now(UTC):%Y-%m-%d %H:%M} UTC. AI profile: {outcome.profile}; "
        f"models: {outcome.model}.",
        f"- **Set:** {outcome.files} resumes for {outcome.jobs} job(s), labelled by "
        f"{len(outcome.compared)} person(s).",
        f"- **Couldn't be read:** {unread}"
        + (
            f" ({', '.join(f'{code} {n}' for code, n in sorted(outcome.refused.items()))})."
            if outcome.refused
            else "."
        ),
        f"- **Time and cost:** {outcome.seconds / 60:.1f} minutes in all; "
        f"{_timing(outcome.found.values())}; ${outcome.cost:.4f} of AI.",
        f"- **Versions:** evidence prompt `{evidence.PROMPT_VERSION}`, scoring "
        f"v{scoring.SCORING_VERSION}.",
        "",
    ]
    for number, compared in enumerate(outcome.compared, start=1):
        lines += [f"## Against labeller {number} ({compared.labelled} resumes)", ""]
        if screening:
            lines += _screening_part(compared)
        lines += _reading_part(compared)
    if outcome.people and screening:
        lines += [
            "## Between the people",
            "",
            "How often two people agree is the most the tool can be asked for.",
            "",
            "| Labellers | The same category | Cohen's kappa | Near misses counting less |",
            "|---|---|---|---|",
        ]
        for first, second, pairs in outcome.people:
            plain, weighted = _kappas(pairs)
            lines.append(
                f"| {first} and {second} | {_share(sum(a == b for a, b in pairs), len(pairs))} | "
                f"{plain} | {weighted} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
