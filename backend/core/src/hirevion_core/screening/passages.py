"""Passages for semantic retrieval (C8-38, ADR-0096): a resume cut into its summary, jobs and
projects, in its own words (the verified quotes), and a job version cut into its title,
responsibilities, skills and domain. Each is embedded once and kept in `document_passages`.

A resume's passages are embedded as passages and a job's as queries (`resume.passages`,
`job.passages`: the embedding layer treats `job.*` as queries). pgvector then proposes the
closest resume passages for each of the job's. It proposes evidence; it never proves it. Only
passages of one embedding model are ever compared."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import and_, delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from hirevion_core.ai import AiServices
from hirevion_core.ai.types import AiContext, Embeddings
from hirevion_core.ids import uuid7
from hirevion_core.models import DocumentPassage, Job, JobSkill

RESUME_PURPOSE = "resume.passages"
JOB_PURPOSE = "job.passages"
PASSAGE_CHARACTERS = 1_500
TOP_K = 3


@dataclass(frozen=True, slots=True)
class Passage:
    kind: str
    ordinal: int
    text: str
    page: int | None = None
    section: str | None = None


@dataclass(frozen=True, slots=True)
class Found:
    """One resume passage proposed for one of the job's."""

    query_kind: str
    query_ordinal: int
    passage_id: UUID
    kind: str
    ordinal: int
    similarity: float


# Cutting


def _items(owner: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [item for item in owner.get(key) or [] if isinstance(item, Mapping)]


def _joined(lines: Iterable[Any]) -> str:
    """Each line once, in order, as one passage of at most `PASSAGE_CHARACTERS`."""
    kept: list[str] = []
    for line in lines:
        cleaned = " ".join(str(line or "").split())
        if cleaned and cleaned not in kept:
            kept.append(cleaned)
    return "\n".join(kept)[:PASSAGE_CHARACTERS]


def _page(item: Mapping[str, Any]) -> int | None:
    page = item.get("page")
    return page if isinstance(page, int) and not isinstance(page, bool) else None


def _section(item: Mapping[str, Any]) -> str | None:
    section = item.get("section")
    return str(section) if section else None


def resume_passages(profile: Mapping[str, Any]) -> list[Passage]:
    """The resume's summary, each job and each project, each from the resume's own words: the
    quotes the parse verified, never the parse's paraphrase, so a quote checked against a passage
    is checked against the resume. A job's ordinal is its place in the profile's positions, as
    the intelligence numbers it."""
    out: list[Passage] = []
    summary = profile.get("summary")
    if isinstance(summary, Mapping):
        words = _joined([summary.get("quote") or summary.get("value")])
        if words:
            out.append(Passage("summary", 0, words, _page(summary), _section(summary)))
    for at, position in enumerate(_items(profile, "positions")):
        heading = position.get("quote") or ", ".join(
            str(position.get(key)) for key in ("title", "company") if position.get(key)
        )
        lines = [heading]
        for key in ("responsibilities", "achievements"):
            lines += [entry.get("quote") for entry in _items(position, key)]
        lines.append(position.get("technologies_quote"))
        words = _joined(lines)
        if words:
            out.append(Passage("position", at, words, _page(position), _section(position)))
    for at, project in enumerate(_items(profile, "projects")):
        words = _joined(
            [project.get("quote") or project.get("name"), project.get("technologies_quote")]
        )
        if words:
            out.append(Passage("project", at, words, _page(project), _section(project)))
    return out


def job_passages(job: Job, skills: Sequence[JobSkill]) -> list[Passage]:
    """The job version's title (with its other titles), each responsibility, each skill (with
    the description's words for it) and its domain and industry."""
    titles = [job.title, *(job.alternative_titles or [])]
    out = [Passage("title", 0, " / ".join(title.strip() for title in titles if title.strip()))]
    for at, responsibility in enumerate(job.responsibilities or []):
        if responsibility.strip():
            out.append(Passage("responsibility", at, _joined([responsibility])))
    for skill in sorted(skills, key=lambda item: item.position):
        words = f"{skill.name}: {skill.quote}" if skill.quote else skill.name
        out.append(Passage("skill", skill.position, _joined([words])))
    domain = [*(job.domain or []), *([job.industry] if job.industry else [])]
    if domain:
        out.append(Passage("domain", 0, _joined(["; ".join(domain)])))
    return out


# Embedding and keeping


async def embed_resume(
    ai: AiServices, organization_id: UUID, passages: Sequence[Passage], document_id: UUID
) -> Embeddings:
    """A resume's passages, embedded as passages."""
    context = AiContext(
        organization_id=organization_id,
        purpose=RESUME_PURPOSE,
        input_refs={"document": str(document_id)},
    )
    return await ai.embeddings.embed(context, [passage.text for passage in passages])


async def embed_job(
    ai: AiServices, organization_id: UUID, passages: Sequence[Passage], job_id: UUID, version: int
) -> Embeddings:
    """A job version's passages, embedded as queries."""
    context = AiContext(
        organization_id=organization_id,
        purpose=JOB_PURPOSE,
        input_refs={"job": str(job_id), "version": str(version)},
    )
    return await ai.embeddings.embed(context, [passage.text for passage in passages])


def _owner(document_id: UUID | None, job_id: UUID | None, job_version: int | None) -> list[Any]:
    if document_id is not None:
        return [DocumentPassage.document_id == document_id]
    return [DocumentPassage.job_id == job_id, DocumentPassage.job_version == job_version]


async def save(
    session: AsyncSession,
    organization_id: UUID,
    passages: Sequence[Passage],
    embedded: Embeddings,
    *,
    document_id: UUID | None = None,
    job_id: UUID | None = None,
    job_version: int | None = None,
) -> None:
    """Keeps the passages with their vectors. One already kept (another worker got there
    first) is left as it is."""
    if not passages:
        return
    rows = [
        {
            "id": uuid7(),
            "organization_id": organization_id,
            "document_id": document_id,
            "job_id": job_id,
            "job_version": job_version,
            "kind": passage.kind,
            "ordinal": passage.ordinal,
            "text": passage.text,
            "page": passage.page,
            "section": passage.section,
            "embedding": vector,
            "model": embedded.model,
            "dimensions": len(vector),
        }
        for passage, vector in zip(passages, embedded.vectors, strict=True)
    ]
    statement = insert(DocumentPassage).values(rows)
    if document_id is not None:
        statement = statement.on_conflict_do_nothing(
            index_elements=["organization_id", "document_id", "kind", "ordinal"],
            index_where=text("document_id IS NOT NULL"),
        )
    else:
        statement = statement.on_conflict_do_nothing(
            index_elements=["organization_id", "job_id", "job_version", "kind", "ordinal"],
            index_where=text("job_id IS NOT NULL"),
        )
    await session.execute(statement)


async def replace(
    session: AsyncSession,
    organization_id: UUID,
    passages: Sequence[Passage],
    embedded: Embeddings,
    *,
    document_id: UUID | None = None,
    job_id: UUID | None = None,
    job_version: int | None = None,
) -> None:
    """Swaps the owner's passages for these: embedded again, with another model."""
    await session.execute(delete(DocumentPassage).where(*_owner(document_id, job_id, job_version)))
    await save(
        session,
        organization_id,
        passages,
        embedded,
        document_id=document_id,
        job_id=job_id,
        job_version=job_version,
    )


async def stored_model(
    session: AsyncSession,
    *,
    document_id: UUID | None = None,
    job_id: UUID | None = None,
    job_version: int | None = None,
) -> str | None:
    """The embedding model of the owner's passages, or None when it has none."""
    found: str | None = await session.scalar(
        select(DocumentPassage.model).where(*_owner(document_id, job_id, job_version)).limit(1)
    )
    return found


async def copy(session: AsyncSession, *, source: UUID, target: UUID) -> None:
    """A reused copy of a resume takes its original's passages (the same words, so the same
    vectors): no AI call."""
    rows = (
        await session.scalars(select(DocumentPassage).where(DocumentPassage.document_id == source))
    ).all()
    session.add_all(
        DocumentPassage(
            organization_id=row.organization_id,
            document_id=target,
            kind=row.kind,
            ordinal=row.ordinal,
            text=row.text,
            page=row.page,
            section=row.section,
            embedding=row.embedding,
            model=row.model,
            dimensions=row.dimensions,
        )
        for row in rows
    )


async def of_document(session: AsyncSession, document_id: UUID) -> list[DocumentPassage]:
    return list(
        (
            await session.scalars(
                select(DocumentPassage)
                .where(DocumentPassage.document_id == document_id)
                .order_by(DocumentPassage.kind, DocumentPassage.ordinal)
            )
        ).all()
    )


# Retrieval


def _of_one_model(found: Any, query: Any, document_id: UUID) -> Any:
    """The document's passages that can be compared with `query`: of its model and its length."""
    return and_(
        found.document_id == document_id,
        found.model == query.model,
        found.dimensions == query.dimensions,
    )


async def retrieve(
    session: AsyncSession, *, job_id: UUID, job_version: int, document_id: UUID, k: int = TOP_K
) -> dict[tuple[str, int], list[Found]]:
    """For each of the job version's passages, the `k` closest of the resume's by cosine, in one
    pgvector query; passages of another embedding model are never compared."""
    query = aliased(DocumentPassage)
    found = aliased(DocumentPassage)
    distance = found.embedding.cosine_distance(query.embedding)
    ranked = (
        select(
            query.kind.label("query_kind"),
            query.ordinal.label("query_ordinal"),
            found.id.label("passage_id"),
            found.kind.label("kind"),
            found.ordinal.label("ordinal"),
            (1 - distance).label("similarity"),
            func.row_number()
            .over(partition_by=query.id, order_by=(distance, found.kind, found.ordinal))
            .label("rank"),
        )
        .select_from(query)
        .join(found, _of_one_model(found, query, document_id))
        .where(query.job_id == job_id, query.job_version == job_version)
        .subquery()
    )
    rows = await session.execute(
        select(ranked)
        .where(ranked.c.rank <= k)
        .order_by(ranked.c.query_kind, ranked.c.query_ordinal, ranked.c.rank)
    )
    out: dict[tuple[str, int], list[Found]] = {}
    for row in rows:
        out.setdefault((row.query_kind, row.query_ordinal), []).append(
            Found(
                row.query_kind,
                row.query_ordinal,
                row.passage_id,
                row.kind,
                row.ordinal,
                round(float(row.similarity), 4),
            )
        )
    return out


async def similarities(
    session: AsyncSession, *, job_id: UUID, job_version: int, document_id: UUID
) -> dict[int, float]:
    """How close each of the resume's jobs is to the job's title: the cosine of each job passage
    with the title passage, by the job's place in the profile."""
    query = aliased(DocumentPassage)
    found = aliased(DocumentPassage)
    rows = await session.execute(
        select(found.ordinal, 1 - found.embedding.cosine_distance(query.embedding))
        .select_from(query)
        .join(found, _of_one_model(found, query, document_id))
        .where(
            query.job_id == job_id,
            query.job_version == job_version,
            query.kind == "title",
            found.kind == "position",
        )
    )
    return {int(ordinal): round(float(similarity), 4) for ordinal, similarity in rows}
