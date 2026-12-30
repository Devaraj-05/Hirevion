"""Two to four candidates of one job, side by side (audit Q84).

Everything here is already in each person's own file; this lines it up. The order is the one the
reader asked for, and nothing says who is ahead: no rank between them, no total, no "best".

**What isn't there says why.** A missing score is never a zero or an empty cell: it is
`withheld` (too little was answered to be fair), `not_measured` (the interview didn't come to it),
`waiting` (not evaluated yet), `not_held` (the interview hasn't been completed), or `hidden` (the
reader is scoring that interview blind, ADR-0107, so they see nothing of it until their own scores
are in: not the AI's and not a colleague's).

What the reader's permissions don't cover is left out here, not hidden later."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.evaluation.sheets import open_sheets
from hirevion_core.hiring import inputs
from hirevion_core.hiring.scores import ScoreValue
from hirevion_core.interviews.assignment import InterviewFilters, interviews_statement
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateNote,
    Interview,
    Job,
    JobRound,
    ScreeningResult,
)
from hirevion_core.reports.coding import coding_questions, coding_signals
from hirevion_core.reports.coding import review as coding_review
from hirevion_core.reports.data import InterviewData, load_interview_data, user_names
from hirevion_core.reports.labels import HIRING_LABELS, RECOMMENDATION_LABELS
from hirevion_core.screening import verification

FEWEST, MOST = 2, 4
QUOTES = 4
NOTES = 5

ScoreState = Literal["scored", "withheld", "not_measured", "waiting", "not_held", "hidden"]
MustHaveStatus = Literal["pass", "fail", "needs_review"]
CodingState = Literal["not_asked", "waiting", "scored", "no_code", "interrupted", "hidden"]


@dataclass(frozen=True, slots=True)
class Score:
    state: ScoreState
    value: float | None = None
    changed: bool = False
    """A person changed what the AI gave."""


@dataclass(frozen=True, slots=True)
class MustHave:
    key: str
    label: str
    status: MustHaveStatus
    quote: str | None
    confirmed: bool
    """A recruiter's word, over what the resume showed."""


@dataclass(frozen=True, slots=True)
class ResumeSkill:
    name: str
    required: bool
    status: str
    months: int | None
    quote: str | None


@dataclass(frozen=True, slots=True)
class Resume:
    score: int
    category: str | None
    coverage: float | None
    """The share of what the job asks for that could be judged."""
    eligibility: str | None
    relevant_months: int | None
    must_haves: list[MustHave]
    skills: list[ResumeSkill]
    strengths: list[str]
    concerns: list[str]


@dataclass(frozen=True, slots=True)
class Quote:
    text: str
    at_ms: int | None
    about: str | None


@dataclass(frozen=True, slots=True)
class Finding:
    text: str
    at_ms: int | None


@dataclass(frozen=True, slots=True)
class InterviewSkill:
    name: str
    required: bool
    score: Score
    questions: int
    not_answered: int


@dataclass(frozen=True, slots=True)
class Coding:
    state: CodingState
    points: float | None
    questions: int
    worth_a_look: int
    """Questions whose signals are worth a look. They are never proof of anything."""


@dataclass(frozen=True, slots=True)
class Integrity:
    """What the checks noted, and what a person made of it. A note isn't proof."""

    watched: bool
    noted: int
    """Notes of some weight, without those a person set aside."""
    confirmed: int
    set_aside: int
    to_review: int


@dataclass(frozen=True, slots=True)
class Taken:
    """The latest interview of the application."""

    interview_id: UUID
    reference: str
    status: str
    completed_at: datetime | None
    overall: Score
    withheld_reason: str | None
    coverage: float | None
    """The share of the skills to assess that were assessed, by weight."""
    communication: Score
    skills: list[InterviewSkill]
    coding: Coding
    strengths: list[Finding]
    concerns: list[Finding]
    quotes: list[Quote]
    integrity: Integrity | None
    recorded: bool


@dataclass(frozen=True, slots=True)
class PersonScore:
    author: str
    recommendation: str
    ratings: dict[str, int]
    reason: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Note:
    author: str
    text: str
    at: datetime


@dataclass(frozen=True, slots=True)
class Compared:
    application_id: UUID
    candidate_id: UUID
    name: str
    applied_at: datetime
    stage: str
    decision: str
    round_name: str | None
    resume: Resume | None
    interview: Taken | None
    interviews: int
    people: list[PersonScore] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    people_hidden: bool = False
    """The reader is scoring one of their interviews blind: colleagues' views wait."""


@dataclass(frozen=True, slots=True)
class Comparison:
    job: Job
    candidates: list[Compared]
    sees_interviews: bool
    sees_integrity: bool


def _score(item: ScoreValue | None, missing: ScoreState) -> Score:
    if item is None or item.value is None:
        return Score(missing)
    return Score("scored", item.value, item.change is not None)


def _moment(evidence: Iterable[Mapping[str, Any]]) -> int | None:
    return next((int(e["start_ms"]) for e in evidence if e.get("start_ms") is not None), None)


def _findings(rows: Iterable[Mapping[str, Any]]) -> list[Finding]:
    """Each once, at its first moment: several answers can show the same thing."""
    found: dict[str, Finding] = {}
    for row in rows:
        text = str(row["text"])
        found.setdefault(text, Finding(text, _moment(row.get("evidence") or [])))
    return list(found.values())


def _quotes(data: InterviewData) -> list[Quote]:
    """A quote of each skill in turn, so one skill doesn't take them all."""
    if data.evaluation is None:
        return []
    by_skill = [
        (str(skill["skill"]), list(skill.get("evidence") or []))
        for skill in data.evaluation.skills
        if skill.get("evidence")
    ]
    out: list[Quote] = []
    seen: set[str] = set()
    for turn in range(max((len(found) for _, found in by_skill), default=0)):
        for name, found in by_skill:
            if turn >= len(found) or len(out) == QUOTES:
                continue
            text = str(found[turn].get("quote") or "").strip()
            if text and text not in seen:
                seen.add(text)
                out.append(Quote(text, _moment([found[turn]]), name))
    return out


def _coding(data: InterviewData) -> Coding:
    asked = len(coding_questions(data))
    if not asked:
        return Coding("not_asked", None, 0, 0)
    if data.scores_hidden:
        return Coding("hidden", None, asked, 0)
    slot = coding_review(data)
    status = slot.get("status")
    state: CodingState = "waiting"
    if status in ("scored", "no_code", "interrupted"):
        state = status
    points = slot.get("points") if state in ("scored", "no_code") else None
    look = sum(signals.notable for signals in coding_signals(data).values())
    return Coding(state, None if points is None else float(points), asked, look)


def _integrity(data: InterviewData) -> Integrity:
    counts = {"confirmed": 0, "aside": 0, "open": 0}
    for event in data.events:
        if event.severity == "INFO":
            continue
        review = data.reviews.get(event.id)
        outcome = review.outcome if review is not None else "open"
        counts[
            "aside"
            if outcome in ("false_positive", "not_relevant")
            else outcome
            if outcome == "confirmed"
            else "open"
        ] += 1
    return Integrity(
        watched=data.proctor is not None,
        noted=counts["confirmed"] + counts["open"],
        confirmed=counts["confirmed"],
        set_aside=counts["aside"],
        to_review=counts["open"],
    )


def _taken(data: InterviewData, *, integrity: bool) -> Taken:
    interview, view = data.interview, data.scores
    summary = (data.evaluation.summary or {}) if data.evaluation is not None else {}
    missing: ScoreState = "waiting" if interview.completed_at is not None else "not_held"
    if data.scores_hidden:
        missing = "hidden"
    if view is not None:
        missing = "withheld" if view.withheld_reason else "not_measured"
    skills = []
    if view is not None and data.evaluation is not None:
        for item in data.evaluation.skills:
            name = str(item["skill"])
            skills.append(
                InterviewSkill(
                    name,
                    bool(item.get("required")),
                    _score(view.skills.get(name), "not_measured"),
                    int(item.get("questions") or 0),
                    int(item.get("not_answered") or 0),
                )
            )
    covered = (summary.get("coverage") or {}).get("skill_weight")
    return Taken(
        interview_id=interview.id,
        reference=reference(interview.number),
        status=interview.status,
        completed_at=interview.completed_at,
        overall=_score(view.overall if view else None, missing),
        withheld_reason=view.withheld_reason if view else None,
        coverage=None if covered is None else float(covered),
        communication=_score(
            view.communication if view else None, "not_measured" if view else missing
        ),
        skills=skills,
        coding=_coding(data),
        strengths=_findings(summary.get("strengths") or []),
        concerns=_findings(summary.get("knowledge_gaps") or []),
        quotes=_quotes(data),
        integrity=_integrity(data) if integrity and not data.scores_hidden else None,
        recorded=any(r.status == "ready" for r in data.recordings),
    )


def _resume(result: ScreeningResult | None, found: Mapping[str, Any]) -> Resume | None:
    if result is None:
        return None
    seen = verification.view(result, found)
    must_haves = [
        MustHave(
            str(item["key"]),
            str(item["label"]),
            item["status"],
            item.get("quote"),
            item.get("verification") is not None,
        )
        for item in (seen or {}).get("items") or []
        if item.get("mandatory")
    ]
    skills = []
    for item in (result.criteria or {}).get("skills") or []:
        evidence = item.get("evidence") or []
        skills.append(
            ResumeSkill(
                str(item["name"]),
                item.get("importance") == "required",
                str(item.get("status")),
                None if item.get("months") is None else int(item["months"]),
                next((str(e["quote"]) for e in evidence if e.get("quote")), None),
            )
        )
    return Resume(
        score=result.score,
        category=result.match_category,
        coverage=None if result.evidence_coverage is None else float(result.evidence_coverage),
        eligibility=seen["status"] if seen else None,
        relevant_months=result.relevant_months,
        must_haves=must_haves,
        skills=skills,
        strengths=[str(text) for text in result.strengths],
        concerns=[str(text) for text in result.concerns],
    )


async def compare(
    session: AsyncSession,
    job: Job,
    applications: Sequence[UUID],
    scope: ResourceScope,
    permissions: Collection[str],
    *,
    reader: UUID,
) -> Comparison:
    """The candidates of `job` whose applications are named, in that order. The caller has checked
    that the reader reaches the job."""
    if len(set(applications)) != len(applications):
        raise Invalid("same-candidate-twice", "Choose different candidates", field="application")
    if not FEWEST <= len(applications) <= MOST:
        raise Invalid(
            "candidates-to-compare", f"Choose {FEWEST} to {MOST} candidates", field="application"
        )
    rows = {
        application.id: (application, candidate, result, round_name)
        for application, candidate, result, round_name in await session.execute(
            select(Application, Candidate, ScreeningResult, JobRound.name)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .outerjoin(ScreeningResult, ScreeningResult.id == Application.screening_result_id)
            .outerjoin(JobRound, JobRound.id == Application.round_id)
            .where(Application.job_id == job.id, Application.id.in_(applications))
        )
    }
    if len(rows) != len(applications):
        raise NotFound("application-not-found", "One of these candidates isn't in this job")
    confirmed = await verification.verifications(session, job_id=job.id)
    sees_interviews = "reports.interview.view" in permissions
    sees_integrity = sees_interviews and "reports.proctoring.view" in permissions
    held: dict[UUID, list[Interview]] = {}
    scoring: set[UUID] = set()
    if sees_interviews:
        for interview in await session.scalars(
            interviews_statement(scope, InterviewFilters(job_id=job.id))
            .where(Interview.application_id.in_(applications))
            .order_by(Interview.created_at.desc(), Interview.id.desc())
        ):
            held.setdefault(interview.application_id, []).append(interview)
        every = [interview.id for found in held.values() for interview in found]
        scoring = await open_sheets(session, reader, every) if every else set()
    out = []
    for application_id in applications:
        application, candidate, result, round_name = rows[application_id]
        found = held.get(application_id, [])
        # The one to compare is the latest that was held; else the latest there is.
        latest = next((i for i in found if i.completed_at is not None), found[0] if found else None)
        taken = None
        if latest is not None:
            data = await load_interview_data(
                session, latest, with_transcript=False, hide_scores=latest.id in scoring
            )
            taken = _taken(data, integrity=sees_integrity)
        blind = any(interview.id in scoring for interview in found)
        said = [] if blind else await inputs.current_inputs(session, application_id)
        notes: list[CandidateNote] = []
        if not blind:
            notes = list(
                (
                    await session.scalars(
                        select(CandidateNote)
                        .where(
                            CandidateNote.candidate_id == candidate.id,
                            CandidateNote.interview_id.is_(None)
                            | CandidateNote.interview_id.in_([i.id for i in found]),
                        )
                        .order_by(CandidateNote.created_at.desc(), CandidateNote.id.desc())
                        .limit(NOTES)
                    )
                ).all()
            )
        names = await user_names(
            session, [*(r.author_id for r in said), *(note.author_id for note in notes)]
        )
        out.append(
            Compared(
                application_id=application.id,
                candidate_id=candidate.id,
                name=candidate.name,
                applied_at=application.created_at,
                stage=application.stage,
                decision=application.hiring_status,
                round_name=round_name,
                resume=_resume(result, confirmed.get(application_id, {})),
                interview=taken,
                interviews=len(found),
                people=[
                    PersonScore(
                        names.get(row.author_id, "A colleague"),
                        row.recommendation,
                        {str(key): int(value) for key, value in (row.ratings or {}).items()},
                        row.rationale,
                        row.created_at,
                    )
                    for row in said
                ],
                notes=[
                    Note(names.get(row.author_id, "A colleague"), row.body, row.created_at)
                    for row in notes
                ],
                people_hidden=blind,
            )
        )
    return Comparison(job, out, sees_interviews, sees_integrity)


# As a file

_STATES = {
    "withheld": "Withheld: too little was answered to score fairly",
    "not_measured": "Not measured",
    "waiting": "Not evaluated yet",
    "not_held": "Interview not completed",
    "hidden": "Hidden until you send your own scores",
}
_MUST_HAVE = {"pass": "Met", "fail": "Not met", "needs_review": "Not clear: check it"}
_SKILL = {"match": "Shown", "partial": "Partly shown", "no_match": "Not shown"}
_CODING = {
    "not_asked": "No coding question",
    "waiting": "Not reviewed yet",
    "no_code": "No code was given",
    "interrupted": "Cut short before any code was written: not scored",
    "hidden": _STATES["hidden"],
}
NO_INTERVIEW = "No interview yet"


def _written(score: Score) -> str:
    return f"{score.value:g}" if score.value is not None else _STATES[score.state]


def _clock(ms: int | None) -> str:
    return "" if ms is None else f" ({ms // 60000}:{ms // 1000 % 60:02d})"


def _coding_words(coding: Coding) -> str:
    if coding.state == "scored" and coding.points is not None:
        return f"{coding.points:g} of 100"
    return _CODING.get(coding.state, _CODING["waiting"])


def _integrity_words(seen: Integrity | None, hidden: bool) -> str:
    if seen is None:
        return _STATES["hidden"] if hidden else ""
    if not seen.watched:
        return "No checks were on"
    if not seen.noted and not seen.set_aside:
        return "Nothing noted"
    return (
        f"{seen.noted} noted ({seen.confirmed} confirmed by a person, {seen.to_review} not "
        f"looked at yet), {seen.set_aside} set aside. A note isn't proof."
    )


def table(found: Comparison, *, names: bool = True) -> tuple[list[str], list[list[str]]]:
    """The comparison as a sheet: a row for each thing compared, a column for each candidate.
    `names=False` calls them Candidate 1, 2 and so on."""
    people = found.candidates
    header = ["Compared", *(p.name if names else f"Candidate {n}" for n, p in enumerate(people, 1))]
    rows: list[list[str]] = []

    def row(label: str, cells: Iterable[str | None]) -> None:
        rows.append([label, *(cell or "" for cell in cells)])

    def many(items: Iterable[str]) -> str:
        return "\n".join(items)

    row("Decision", (HIRING_LABELS.get(p.decision, p.decision) for p in people))
    row("Round", (p.round_name for p in people))
    row(
        "Resume score",
        (f"{p.resume.score}" if p.resume else "Not screened yet" for p in people),
    )
    row(
        "Resume: how much could be judged",
        (
            f"{100 * p.resume.coverage:.0f}%" if p.resume and p.resume.coverage is not None else ""
            for p in people
        ),
    )
    for key, label in lined_up((m.key, m.label) for p in people if p.resume for m in _musts(p)):
        cells = []
        for p in people:
            item = next((m for m in _musts(p) if m.key == key), None)
            cells.append(_MUST_HAVE.get(item.status, "") if item else "")
        row(f"Must have: {label}", cells)
    for key, name in lined_up(
        (s.name.casefold(), s.name) for p in people if p.resume for s in p.resume.skills
    ):
        cells = []
        for p in people:
            shown = [s for s in p.resume.skills if s.name.casefold() == key] if p.resume else []
            cells.append(_SKILL.get(shown[0].status, "Not clear") if shown else "")
        row(f"Resume skill: {name}", cells)
    if found.sees_interviews:
        row(
            "Interview score",
            (_written(p.interview.overall) if p.interview else NO_INTERVIEW for p in people),
        )
        row(
            "Interview: share of the skills assessed",
            (
                f"{100 * p.interview.coverage:.0f}%"
                if p.interview and p.interview.coverage is not None
                else ""
                for p in people
            ),
        )
        for key, name in lined_up(
            (s.name.casefold(), s.name) for p in people if p.interview for s in p.interview.skills
        ):
            cells = []
            for p in people:
                if p.interview is None:
                    cells.append(NO_INTERVIEW)
                    continue
                asked = [s for s in p.interview.skills if s.name.casefold() == key]
                unknown = p.interview.overall.state in ("hidden", "waiting", "not_held")
                cells.append(
                    _written(asked[0].score)
                    if asked
                    else _STATES[p.interview.overall.state if unknown else "not_measured"]
                )
            row(f"Interview skill: {name}", cells)
        row("Code", (_coding_words(p.interview.coding) if p.interview else "" for p in people))
    row("Strengths", (many(_said(p, "strengths")) for p in people))
    row("Concerns", (many(_said(p, "concerns")) for p in people))
    if found.sees_interviews:
        row(
            "What they said",
            (
                many(f"“{q.text}”{_clock(q.at_ms)}" for q in p.interview.quotes)
                if p.interview
                else ""
                for p in people
            ),
        )
    if found.sees_integrity:
        row(
            "Checks during the interview",
            (
                _integrity_words(p.interview.integrity, p.interview.overall.state == "hidden")
                if p.interview
                else ""
                for p in people
            ),
        )
    row(
        "People's recommendations",
        (
            _STATES["hidden"]
            if p.people_hidden
            else many(
                f"{s.author}: {RECOMMENDATION_LABELS[s.recommendation]}. {s.reason}"
                for s in p.people
            )
            for p in people
        ),
    )
    row(
        "Notes",
        (
            _STATES["hidden"] if p.people_hidden else many(f"{n.author}: {n.text}" for n in p.notes)
            for p in people
        ),
    )
    return header, rows


def _musts(person: Compared) -> list[MustHave]:
    return person.resume.must_haves if person.resume is not None else []


def _said(person: Compared, which: Literal["strengths", "concerns"]) -> list[str]:
    """What the interview showed when there was one; what the resume showed otherwise."""
    if person.interview is not None and (found := getattr(person.interview, which)):
        return [f"{item.text}{_clock(item.at_ms)}" for item in found]
    return list(getattr(person.resume, which)) if person.resume is not None else []


def lined_up(items: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Each key once with its first label, in the order they first come."""
    seen: dict[str, str] = {}
    for key, label in items:
        seen.setdefault(key, label)
    return list(seen.items())
