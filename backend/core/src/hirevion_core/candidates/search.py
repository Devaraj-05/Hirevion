"""One search over every candidate the reader reaches (ADR-0125): name, email, phone, skills and
the words of their resumes, with the job, round, decision and skills as filters.

- What is typed is taken apart as what is stored was (`search_text` in the database), so "C++",
  "Node.js" and "react/redux" are found however they are written. Every word has to be there; the
  start of a word is enough from three letters on.
- Someone found by who they are comes before someone whose resume holds the words.
- A resume only counts for a reader who reaches the job it was sent for.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    ColumnElement,
    Select,
    Uuid,
    and_,
    cast,
    column,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    text,
    tuple_,
)
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.scope import ResourceScope, job_scope_clause
from hirevion_core.candidates.candidates import CandidateFilters, candidates_statement
from hirevion_core.models import (
    Application,
    Candidate,
    CandidateSearch,
    CandidateSkill,
    Document,
    Job,
    JobRound,
)
from hirevion_core.models.listed import LISTED_CANDIDATE

MAX_WORDS = 200
MAX_SKILLS = 10
COUNT_TO = 1000
"""How far matches are counted: beyond it the answer is "more than 1,000"."""

# A run of digits with the marks people put between them, as one number.
_NUMBER = re.compile(r"(?<!\w)\+?\d[\d\s().-]{2,}\d(?!\w)")
_HIT = re.compile("\ue000(.*?)\ue001", re.DOTALL)
# Words are matched whole up to two letters: "go" isn't "google".
_QUERY = text(
    """
    SELECT string_agg(
        quote_literal(lexeme) || CASE WHEN length(lexeme) > 2 THEN ':*' ELSE '' END, ' & ')
    FROM unnest(to_tsvector('simple', search_text(:words)))
    """
)


@dataclass(frozen=True, slots=True)
class SearchFilters:
    words: str = ""
    job_id: UUID | None = None
    round_id: UUID | None = None
    statuses: Sequence[str] = ()
    skills: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class Position:
    """Where a page ended, to go on from."""

    who: bool
    updated_at: datetime
    candidate_id: UUID


@dataclass(frozen=True, slots=True)
class FoundApplication:
    application: Application
    job: Job
    round_name: str | None


@dataclass(frozen=True, slots=True)
class Found:
    candidate: Candidate
    who: bool
    """Found by their name, email or phone."""
    applications: list[FoundApplication] = field(default_factory=list)
    excerpt: list[tuple[str, bool]] | None = None
    """The place in a resume where the words are, in pieces; True marks a word found."""


@dataclass(frozen=True, slots=True)
class SearchPage:
    found: list[Found]
    total: int
    """How many match, counted up to `COUNT_TO` + 1."""
    after: Position | None


async def refresh(session: AsyncSession, candidate_id: UUID) -> None:
    """Makes the candidate's search rows anew, once what is known about them has changed."""
    await session.execute(select(func.refresh_candidate_search(candidate_id)))


async def _query(session: AsyncSession, words: str) -> str | None:
    """What was typed as a `tsquery`; None when nothing in it can be searched for."""
    # The last ten digits are the number itself, with or without its country code.
    joined = _NUMBER.sub(lambda m: re.sub(r"\D", "", m.group())[-10:], words[:MAX_WORDS])
    built = await session.scalar(_QUERY, {"words": joined.replace("\x00", " ")})
    return str(built) if built else None


def _reachable_jobs(scope: ResourceScope) -> Select[UUID]:
    return select(Job.id).where(job_scope_clause(scope))


def _applied(scope: ResourceScope, filters: SearchFilters) -> ColumnElement[bool] | None:
    """The candidate has one application for which every filter about an application is true."""
    if filters.job_id is None and filters.round_id is None and not filters.statuses:
        return None
    applied = select(Application.id).where(Application.candidate_id == Candidate.id)
    if not scope.organization_wide:
        # A filter must not show that somebody applied to a job the reader can't see.
        applied = applied.where(Application.job_id.in_(_reachable_jobs(scope)))
    if filters.job_id is not None:
        applied = applied.where(Application.job_id == filters.job_id)
    if filters.round_id is not None:
        applied = applied.where(Application.round_id == filters.round_id)
    if filters.statuses:
        applied = applied.where(Application.hiring_status.in_(filters.statuses))
    return exists(applied)


async def search(
    session: AsyncSession,
    scope: ResourceScope,
    filters: SearchFilters,
    *,
    limit: int,
    after: Position | None = None,
) -> SearchPage:
    query = await _query(session, filters.words) if filters.words.strip() else None
    if filters.words.strip() and query is None:
        return SearchPage([], 0, None)  # only marks were typed: that finds nobody
    who: ColumnElement[bool] = false()
    matching = candidates_statement(scope, CandidateFilters())
    if query is not None:
        hits = (
            func.candidate_search_hits(cast(literal(query), TSQUERY))
            .table_valued(
                column("candidate_id", Uuid), column("document_id", Uuid), column("who", Boolean)
            )
            .alias("hits")
        )
        found = select(hits.c.candidate_id, func.bool_or(hits.c.who).label("who"))
        if not scope.organization_wide:
            found = found.outerjoin(Document, Document.id == hits.c.document_id).where(
                or_(hits.c.document_id.is_(None), Document.job_id.in_(_reachable_jobs(scope)))
            )
        named = found.group_by(hits.c.candidate_id).subquery("found")
        matching = matching.join(named, named.c.candidate_id == Candidate.id)
        who = named.c.who
    applied = _applied(scope, filters)
    if applied is not None:
        matching = matching.where(applied)
    for skill in list(dict.fromkeys(s.strip().lower() for s in filters.skills if s.strip()))[
        :MAX_SKILLS
    ]:
        matching = matching.where(
            exists(
                select(CandidateSkill.candidate_id).where(
                    CandidateSkill.candidate_id == Candidate.id,
                    func.lower(CandidateSkill.name) == skill,
                )
            )
        )
    keys = matching.with_only_columns(Candidate.id, who.label("who"), Candidate.updated_at)
    counted = keys.with_only_columns(Candidate.id).limit(COUNT_TO + 1).subquery("counted")
    total = await session.scalar(select(func.count()).select_from(counted)) or 0
    newest = (Candidate.updated_at, Candidate.id)
    order: list[ColumnElement[Any]] = [column.desc() for column in newest]
    if query is None:  # found by filters alone: nobody by who they are
        if after is not None:
            keys = keys.where(
                tuple_(*newest) < tuple_(literal(after.updated_at), literal(after.candidate_id))
            )
    else:
        order.insert(0, who.desc())
        if after is not None:
            keys = keys.where(
                tuple_(who, *newest)
                < tuple_(literal(after.who), literal(after.updated_at), literal(after.candidate_id))
            )
    rows = (await session.execute(keys.order_by(*order).limit(limit + 1))).all()
    shown = rows[:limit]
    ids = [row.id for row in shown]
    people = {
        person.id: person
        for person in (
            await session.scalars(
                select(Candidate).options(*LISTED_CANDIDATE).where(Candidate.id.in_(ids))
            )
        ).all()
    }
    applications = await _applications(session, scope, ids)
    excerpts = (
        await _excerpts(session, scope, [row.id for row in shown if not row.who], query)
        if query is not None
        else {}
    )
    last = shown[-1] if len(rows) > limit else None
    return SearchPage(
        [
            Found(
                people[row.id],
                bool(row.who),
                applications.get(row.id, []),
                excerpts.get(row.id),
            )
            for row in shown
        ],
        total,
        Position(bool(last.who), last.updated_at, last.id) if last is not None else None,
    )


async def _applications(
    session: AsyncSession, scope: ResourceScope, ids: Sequence[UUID]
) -> dict[UUID, list[FoundApplication]]:
    """What each of them applied for, newest first, as far as the reader reaches it."""
    if not ids:
        return {}
    statement = (
        select(Application, Job, JobRound.name)
        .join(Job, Job.id == Application.job_id)
        .outerjoin(JobRound, JobRound.id == Application.round_id)
        .where(Application.candidate_id.in_(ids), job_scope_clause(scope))
        .order_by(Application.created_at.desc(), Application.id.desc())
    )
    found: dict[UUID, list[FoundApplication]] = {}
    for application, job, round_name in await session.execute(statement):
        found.setdefault(application.candidate_id, []).append(
            FoundApplication(application, job, round_name)
        )
    return found


async def _excerpts(
    session: AsyncSession, scope: ResourceScope, ids: Sequence[UUID], query: str
) -> dict[UUID, list[tuple[str, bool]]]:
    """Where a resume says it, for those found by their resume and not by who they are."""
    if not ids:
        return {}
    wanted = cast(literal(query), TSQUERY)
    options = "StartSel=\ue000, StopSel=\ue001, MaxWords=22, MinWords=12, MaxFragments=1"
    # A resume in another language is also found by its English (ADR-0136).
    said = func.concat_ws("\n", Document.text, Document.extraction["english"].astext)
    statement = (
        select(
            CandidateSearch.candidate_id,
            func.ts_headline(text("'simple'"), func.left(said, 200_000), wanted, options).label(
                "part"
            ),
        )
        .distinct(CandidateSearch.candidate_id)
        .join(
            Document,
            and_(
                Document.id == CandidateSearch.document_id,
                Document.organization_id == CandidateSearch.organization_id,
            ),
        )
        .where(CandidateSearch.candidate_id.in_(ids), CandidateSearch.words.op("@@")(wanted))
        .order_by(CandidateSearch.candidate_id, Document.created_at.desc())
    )
    if not scope.organization_wide:
        statement = statement.where(Document.job_id.in_(_reachable_jobs(scope)))
    found: dict[UUID, list[tuple[str, bool]]] = {}
    for candidate_id, part in await session.execute(statement):
        if part and "\ue000" in part:
            found[candidate_id] = _pieces(str(part))
    return found


def _pieces(marked: str) -> list[tuple[str, bool]]:
    pieces: list[tuple[str, bool]] = []
    clean = re.sub(r"\s+", " ", marked)
    at = 0
    for hit in _HIT.finditer(clean):
        if hit.start() > at:
            pieces.append((clean[at : hit.start()], False))
        pieces.append((hit.group(1), True))
        at = hit.end()
    if at < len(clean):
        pieces.append((clean[at:], False))
    return pieces
