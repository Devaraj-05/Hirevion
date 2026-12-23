"""Makes an organisation's vectors again when the embedding model changes (C9, audit Q100;
ADR-0134).

New vectors come from the model that is set today; the stored ones name the model that made them.
Those of another model are found, and made again in batches in the background: jobs first, then
their passages, then resumes, their passages and the people. Each old vector stays until its new
one is there, and is compared with nothing of the new model meanwhile. When all are ready, the
similarities are worked out again from them and the people who tie are put in order.

The work costs money: every call goes through the budget as any other. When the budget is spent
or the AI doesn't answer, the rebuild waits where it is and says why."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.types import (
    AiBudgetExceeded,
    AiContext,
    AiOutputInvalid,
    AiRequestError,
    AiUnavailable,
    Embeddings,
    EmbeddingService,
)
from hirevion_core.ai.vectors import StoredVector
from hirevion_core.candidates.resumes import resume_profile
from hirevion_core.db.session import Database
from hirevion_core.documents.pipeline import EMBED_CHARACTERS, job_profile_text, profile_text
from hirevion_core.governance.retention import organizations
from hirevion_core.ids import uuid7
from hirevion_core.models import (
    Candidate,
    Document,
    DocumentPassage,
    EmbeddingRebuild,
    Job,
    JobSkill,
)
from hirevion_core.screening import passages
from hirevion_core.screening.runner import rerank

log = logging.getLogger(__name__)

OWNERS_AT_ONCE = 16
"""How many jobs, resumes or people go into one AI call: with their passages about a hundred
texts, which every provider takes."""
BATCHES_IN_A_TURN = 10
"""One organisation's turn; then the next one's, so a large one doesn't keep the others waiting."""
LEASE = timedelta(minutes=5)
WAIT = timedelta(minutes=10)
"""How long a rebuild rests when the budget is spent or the AI doesn't answer."""
CHARACTERS_PER_TOKEN = 4

Kind = Literal["job", "job-passages", "document", "document-passages", "candidate"]
KINDS: tuple[Kind, ...] = ("job", "job-passages", "document", "document-passages", "candidate")
PURPOSES: dict[Kind, str] = {
    "job": "job.embed",
    "job-passages": passages.JOB_PURPOSE,
    "document": "resume.embed",
    "document-passages": passages.RESUME_PURPOSE,
    "candidate": "resume.embed",
}


@dataclass(frozen=True, slots=True)
class Target:
    """The model every vector should be of."""

    model: str
    dimensions: int


@dataclass(frozen=True, slots=True)
class Piece:
    """What is made again together: one vector, or all the passages of one owner."""

    kind: Kind
    id: UUID
    texts: list[str]
    vectors: int
    version: int | None = None
    cut: tuple[passages.Passage, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


@dataclass(frozen=True, slots=True)
class Counts:
    total: int
    stale: int
    characters: int
    """About how much text the stale ones were made from."""


# Finding what is of another model


def _other(table: Any, target: Target) -> Any:
    """The rows that keep a vector of another model, or of another length."""
    model = table.model if table is DocumentPassage else table.embedding_model
    dimensions = table.dimensions if table is DocumentPassage else table.embedding_dimensions
    return and_(
        table.embedding.is_not(None),
        or_(model != target.model, dimensions != target.dimensions),
    )


def _of_job_now() -> Any:
    """A job's passages are kept for each of its versions; only the present one's are read."""
    return and_(DocumentPassage.job_id == Job.id, DocumentPassage.job_version == Job.version)


async def count(session: AsyncSession, target: Target) -> Counts:
    """The organisation's vectors, and how many of them are of another model."""
    whole = func.least(func.length(Document.text), EMBED_CHARACTERS)
    asked = (
        (Document, select(Document), whole, true()),
        (Job, select(Job), func.length(Job.description), true()),
        # A person's vector is their latest resume's: it is copied, not asked for again.
        (Candidate, select(Candidate), None, true()),
        (
            DocumentPassage,
            select(DocumentPassage),
            func.length(DocumentPassage.text),
            DocumentPassage.document_id.is_not(None),
        ),
        (
            DocumentPassage,
            select(DocumentPassage).join(Job, _of_job_now()),
            func.length(DocumentPassage.text),
            true(),
        ),
    )
    total = stale = characters = 0
    for table, rows, length, where in asked:
        other = _other(table, target)
        found = (
            await session.execute(
                rows.where(table.embedding.is_not(None), where).with_only_columns(
                    func.count(),
                    func.count().filter(other),
                    func.coalesce(func.sum(length).filter(other), 0)
                    if length is not None
                    else text("0"),
                )
            )
        ).one()
        total, stale = total + int(found[0]), stale + int(found[1])
        characters += int(found[2] or 0)
    return Counts(total, stale, characters)


def _left(kind: Kind, failed: Sequence[str]) -> list[UUID]:
    """The ones of this kind that the AI refused in this rebuild."""
    start = f"{kind}:"
    return [UUID(key[len(start) :]) for key in failed if key.startswith(start)]


async def _next(
    session: AsyncSession, target: Target, kind: Kind, failed: Sequence[str]
) -> list[Piece]:
    """Up to `OWNERS_AT_ONCE` of the ones still to make again, with the words to make them from."""
    refused = _left(kind, failed)
    if kind == "job":
        jobs = await session.scalars(
            select(Job)
            .where(_other(Job, target), Job.id.not_in(refused))
            .order_by((Job.status == "open").desc(), Job.id.desc())
            .limit(OWNERS_AT_ONCE)
        )
        pieces = []
        for job in jobs.all():
            skills = await session.scalars(
                select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
            )
            words = job_profile_text(job, list(skills.all()))
            pieces.append(Piece(kind, job.id, [words[:EMBED_CHARACTERS]], 1))
        return pieces
    if kind == "document":
        documents = await session.scalars(
            select(Document)
            .where(_other(Document, target), Document.id.not_in(refused))
            .order_by(Document.id.desc())
            .limit(OWNERS_AT_ONCE)
        )
        return [
            Piece(
                kind,
                document.id,
                [
                    (profile_text(resume_profile(document) or {}) or document.text or "")[
                        :EMBED_CHARACTERS
                    ]
                ],
                1,
            )
            for document in documents.all()
        ]
    if kind == "candidate":
        people = await session.scalars(
            select(Candidate)
            .where(_other(Candidate, target), Candidate.id.not_in(refused))
            .order_by(Candidate.id.desc())
            .limit(OWNERS_AT_ONCE)
        )
        return [
            Piece(kind, person.id, [profile_text(person.profile or {})[:EMBED_CHARACTERS]], 1)
            for person in people.all()
        ]
    return await _next_passages(session, target, kind, refused)


async def _next_passages(
    session: AsyncSession, target: Target, kind: Kind, refused: Sequence[UUID]
) -> list[Piece]:
    of_job = kind == "job-passages"
    owner = DocumentPassage.job_id if of_job else DocumentPassage.document_id
    owners = select(owner).where(
        owner.is_not(None), owner.not_in(refused), _other(DocumentPassage, target)
    )
    if of_job:
        owners = owners.join(Job, _of_job_now())
    ids = (await session.scalars(owners.distinct().order_by(owner).limit(OWNERS_AT_ONCE))).all()
    rows = select(DocumentPassage).where(owner.in_(ids))
    if of_job:
        rows = rows.join(Job, _of_job_now())
    kept: dict[UUID, list[DocumentPassage]] = {}
    for row in await session.scalars(rows.order_by(DocumentPassage.kind, DocumentPassage.ordinal)):
        held = row.job_id if of_job else row.document_id
        if held is not None:
            kept.setdefault(held, []).append(row)
    return [
        Piece(
            kind,
            identifier,
            [row.text for row in found],
            len(found),
            version=found[0].job_version,
            cut=tuple(
                passages.Passage(row.kind, row.ordinal, row.text, row.page, row.section)
                for row in found
            ),
        )
        for identifier, found in kept.items()
    ]


# Keeping the new ones


async def _keep(
    session: AsyncSession,
    organization_id: UUID,
    target: Target,
    piece: Piece,
    vectors: Sequence[list[float]],
) -> None:
    """Puts the new vectors in the old ones' place, all of an owner's at once. One that was made
    again meanwhile (the job was edited, the resume read again) is left as it is."""
    if piece.cut:
        of_job = piece.kind == "job-passages"
        where: dict[str, Any] = (
            {"job_id": piece.id, "job_version": piece.version}
            if of_job
            else {"document_id": piece.id}
        )
        if await passages.stored_model(session, **where) in (None, target.model):
            return
        await passages.replace(
            session,
            organization_id,
            piece.cut,
            Embeddings(list(vectors), target.model, 0),
            **where,
        )
        return
    table: Any = {"job": Job, "document": Document, "candidate": Candidate}[piece.kind]
    vector = StoredVector(vectors[0], target.model)
    values: dict[str, Any] = {
        "embedding": vector.values,
        "embedding_model": vector.model,
        "embedding_dimensions": vector.dimensions,
    }
    if hasattr(table, "updated_at"):
        values["updated_at"] = table.updated_at  # nothing about the job or the person changed
    await session.execute(
        update(table).where(table.id == piece.id, _other(table, target)).values(values)
    )


_COPY_TO_PEOPLE = text(
    """
    UPDATE candidates c SET embedding = d.embedding, embedding_model = d.embedding_model,
        embedding_dimensions = d.embedding_dimensions
    FROM documents d
    WHERE d.organization_id = c.organization_id AND d.id = c.resume_document_id
      AND d.embedding_model = :model AND d.embedding_dimensions = :dimensions
      AND c.embedding IS NOT NULL
      AND (c.embedding_model <> :model OR c.embedding_dimensions <> :dimensions)
    """
)

# The figure beside each person of a job: from the job's vector and their resume's, both of
# today's model. A vector without a direction gives none.
_SIMILARITIES = text(
    """
    UPDATE screening_results r
    SET semantic_similarity = now_.value, similarity_model = :model,
        versions = r.versions - 'similarity'
    FROM (
        SELECT a.screening_result_id AS id,
               round((1 - (j.embedding <=> d.embedding))::numeric, 4)::float8 AS value
        FROM applications a
        JOIN jobs j ON j.organization_id = a.organization_id AND j.id = a.job_id
        JOIN documents d ON d.organization_id = a.organization_id AND d.id = a.document_id
        WHERE j.embedding_model = :model AND j.embedding_dimensions = :dimensions
          AND d.embedding_model = :model AND d.embedding_dimensions = :dimensions
          AND vector_norm(j.embedding) > 0 AND vector_norm(d.embedding) > 0
    ) now_
    WHERE r.id = now_.id AND r.similarity_model IS DISTINCT FROM :model
    RETURNING r.job_id
    """
)

# What is left has no two vectors to compare: a figure of an earlier model would stand beside
# figures of today's.
_NO_SIMILARITY = text(
    """
    UPDATE screening_results r
    SET semantic_similarity = NULL, similarity_model = NULL, versions = r.versions - 'similarity'
    FROM applications a
    WHERE a.organization_id = r.organization_id AND a.screening_result_id = r.id
      AND (r.similarity_model <> :model OR r.versions ? 'similarity')
    RETURNING r.job_id
    """
)


async def similarities(session: AsyncSession, target: Target) -> set[UUID]:
    """Works the similarities out again, now that both sides are of today's model, and puts the
    people who tie in order. Returns the jobs it changed."""
    values = {"model": target.model, "dimensions": target.dimensions}
    changed = {row.job_id for row in await session.execute(_SIMILARITIES, values)}
    left = await session.execute(_NO_SIMILARITY, {"model": target.model})
    changed |= {row.job_id for row in left}
    for job_id in sorted(changed):
        await rerank(session, job_id)
    return changed


# The rebuild


class VectorRebuild:
    """Looks through every organisation at the start and then every `interval` seconds."""

    def __init__(
        self,
        db: Database,
        embeddings: EmbeddingService,
        *,
        prices: PriceBook | None = None,
        interval: float = 60,
        look_again: timedelta = timedelta(hours=1),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._db, self._embeddings, self._interval = db, embeddings, interval
        self._prices = prices or PriceBook.load()
        self._clock, self._look_again = clock, look_again
        self._clean: dict[UUID, datetime] = {}
        """When an organisation was last found to have nothing left to do."""

    @property
    def target(self) -> Target:
        return Target(self._embeddings.embedding_model, self._embeddings.embedding_dimensions)

    async def run_once(self) -> bool:
        """One turn for each organisation. True while some have more to do."""
        more = False
        for organization_id in await organizations(self._db):
            seen = self._clean.get(organization_id)
            if seen is not None and self._clock() - seen < self._look_again:
                continue
            try:
                more = await self.turn(organization_id) or more
            except Exception:
                log.exception("Vectors of organisation %s weren't made again", organization_id)
        return more

    async def turn(self, organization_id: UUID) -> bool:
        """Up to `BATCHES_IN_A_TURN` batches. True when more is left and can go on at once."""
        target = self.target
        rebuild = await self._start(organization_id, target)
        if rebuild is None:
            return False
        try:
            for _ in range(BATCHES_IN_A_TURN):
                if not await self._batch(organization_id, target, rebuild):
                    await self._finish(organization_id, target, rebuild)
                    return False
        except AiBudgetExceeded:
            await self._wait(organization_id, rebuild, "budget-exceeded")
            return False
        except AiUnavailable:
            await self._wait(organization_id, rebuild, "ai-unavailable")
            return False
        await self._note(organization_id, rebuild, leased_until=None)
        return True

    async def _start(self, organization_id: UUID, target: Target) -> UUID | None:
        """The rebuild to go on with, or None when nothing is left or another worker has it."""
        now = self._clock()
        async with self._db.tenant(organization_id) as session:
            counts = await count(session, target)
            row = await session.scalar(
                select(EmbeddingRebuild)
                .where(
                    EmbeddingRebuild.model == target.model,
                    EmbeddingRebuild.dimensions == target.dimensions,
                )
                .with_for_update(skip_locked=True)
            )
            if not counts.stale:
                # Nothing to make again; a figure from before may still wait for its two vectors.
                await similarities(session, target)
                if row is not None and row.status != "done":
                    row.status, row.reason, row.leased_until = "done", None, None
                    row.done, row.finished_at = row.total, now
                self._clean[organization_id] = now
                return None
            if row is not None and row.leased_until is not None and row.leased_until > now:
                return None
            if row is None or row.status == "done":
                if (
                    row is not None
                    and len(row.failed)
                    and await self._only_refused(session, target, row.failed)
                ):
                    self._clean[organization_id] = now
                    return None
                started: dict[str, Any] = {
                    "status": "running",
                    "reason": None,
                    "total": counts.stale,
                    "done": 0,
                    "failed": [],
                    "input_tokens": 0,
                    "cost_usd": Decimal(0),
                    "estimated_usd": self._prices.cost(
                        target.model, input_tokens=counts.characters // CHARACTERS_PER_TOKEN
                    ),
                    "started_at": now,
                    "finished_at": None,
                    "leased_until": now + LEASE,
                }
                made = insert(EmbeddingRebuild).values(
                    id=uuid7(),
                    organization_id=organization_id,
                    model=target.model,
                    dimensions=target.dimensions,
                    **started,
                )
                identifier: UUID | None = await session.scalar(
                    made.on_conflict_do_update(
                        index_elements=["organization_id", "model", "dimensions"],
                        set_=started,
                        where=EmbeddingRebuild.status == "done",
                    ).returning(EmbeddingRebuild.id)
                )
                if identifier is not None:
                    log.info(
                        "Making %d vectors of organisation %s again with %s",
                        counts.stale,
                        organization_id,
                        target.model,
                    )
                return identifier
            row.status, row.reason, row.leased_until = "running", None, now + LEASE
            # What was uploaded or deleted meanwhile moves the end, never what is done.
            row.total = row.done + counts.stale
            return row.id

    async def _only_refused(
        self, session: AsyncSession, target: Target, failed: Sequence[str]
    ) -> bool:
        for kind in KINDS:
            if await _next(session, target, kind, failed):
                return False
        return True

    async def _batch(self, organization_id: UUID, target: Target, rebuild: UUID) -> bool:
        """Makes the next few again. False when none is left."""
        async with self._db.tenant(organization_id) as session:
            row = await session.get_one(EmbeddingRebuild, rebuild)
            failed = list(row.failed)
            pieces: list[Piece] = []
            for kind in KINDS:
                if kind == "candidate":
                    copied = await session.execute(
                        _COPY_TO_PEOPLE,
                        {"model": target.model, "dimensions": target.dimensions},
                    )
                    row.done += max(0, int(getattr(copied, "rowcount", 0)))
                pieces = await _next(session, target, kind, failed)
                if pieces:
                    break
        if not pieces:
            return False
        await self._make(organization_id, target, rebuild, pieces)
        return True

    async def _make(
        self, organization_id: UUID, target: Target, rebuild: UUID, pieces: Sequence[Piece]
    ) -> None:
        """One AI call, outside any transaction, and then the new vectors in the old ones' place.
        When the AI refuses the lot, each is asked for alone, so one doesn't hold up the rest."""
        texts = [words or "-" for piece in pieces for words in piece.texts]
        context = AiContext(
            organization_id=organization_id,
            purpose=PURPOSES[pieces[0].kind],
            input_refs={"rebuild": str(rebuild)},
        )
        try:
            made = await self._embeddings.embed(context, texts)
        except (AiOutputInvalid, AiRequestError):
            if len(pieces) > 1:
                for piece in pieces:
                    await self._make(organization_id, target, rebuild, [piece])
                return
            async with self._db.tenant(organization_id) as session:
                row = await session.get_one(EmbeddingRebuild, rebuild, with_for_update=True)
                row.failed = [*row.failed, pieces[0].key]
            return
        cost = self._prices.cost(target.model, input_tokens=made.input_tokens) or Decimal(0)
        at = 0
        async with self._db.tenant(organization_id) as session:
            for piece in pieces:
                vectors = made.vectors[at : at + len(piece.texts)]
                at += len(piece.texts)
                await _keep(session, organization_id, target, piece, vectors)
            row = await session.get_one(EmbeddingRebuild, rebuild, with_for_update=True)
            row.done = min(row.total, row.done + sum(piece.vectors for piece in pieces))
            row.input_tokens += made.input_tokens
            row.cost_usd += cost
            row.leased_until = self._clock() + LEASE

    async def _finish(self, organization_id: UUID, target: Target, rebuild: UUID) -> None:
        async with self._db.tenant(organization_id) as session:
            await similarities(session, target)
            row = await session.get_one(EmbeddingRebuild, rebuild, with_for_update=True)
            row.status, row.reason, row.leased_until = "done", None, None
            row.done, row.finished_at = max(0, row.total - len(row.failed)), self._clock()
            log.info(
                "Vectors of organisation %s are all of %s now: %d made, %d refused, $%s",
                organization_id,
                target.model,
                row.done,
                len(row.failed),
                row.cost_usd,
            )
        self._clean[organization_id] = self._clock()

    async def _wait(self, organization_id: UUID, rebuild: UUID, reason: str) -> None:
        await self._note(
            organization_id,
            rebuild,
            status="waiting",
            reason=reason,
            leased_until=self._clock() + WAIT,
        )
        log.warning("Vectors of organisation %s wait: %s", organization_id, reason)

    async def _note(self, organization_id: UUID, rebuild: UUID, **values: Any) -> None:
        async with self._db.tenant(organization_id) as session:
            await session.execute(
                update(EmbeddingRebuild).where(EmbeddingRebuild.id == rebuild).values(**values)
            )

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            more = False
            try:
                more = await self.run_once()
            except Exception:
                log.exception("Looking for vectors of another model failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), 0.1 if more else self._interval)


# What the settings page shows


async def state(session: AsyncSession, target: Target) -> dict[str, Any]:
    """The organisation's vectors: how many, of which model, and how far a rebuild is."""
    counts = await count(session, target)
    row = await session.scalar(
        select(EmbeddingRebuild).where(
            EmbeddingRebuild.model == target.model,
            EmbeddingRebuild.dimensions == target.dimensions,
        )
    )
    going = row is not None and row.status != "done"
    status = "current"
    if row is not None and going:
        status = "waiting" if row.status == "waiting" else "rebuilding"
    elif counts.stale and (row is None or not row.failed):
        status = "rebuilding"  # found at the worker's next look
    return {
        "model": target.model,
        "dimensions": target.dimensions,
        "vectors": counts.total,
        "of_another_model": counts.stale,
        "status": status,
        "reason": row.reason if row is not None and going else None,
        "total": row.total if row is not None else counts.stale,
        "done": row.done if row is not None else 0,
        "refused": len(row.failed) if row is not None else 0,
        "cost_usd": float(row.cost_usd) if row is not None else 0.0,
        "estimated_usd": (
            float(row.estimated_usd) if row is not None and row.estimated_usd is not None else None
        ),
        "started_at": row.started_at if row is not None else None,
        "finished_at": row.finished_at if row is not None else None,
    }
