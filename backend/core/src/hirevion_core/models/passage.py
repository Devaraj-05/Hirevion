from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, Integer, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from hirevion_core.db.base import Base, IdMixin, TenantMixin
from hirevion_core.models.job import EMBEDDING_DIMENSIONS

RESUME_PASSAGE_KINDS = ("summary", "position", "project")
JOB_PASSAGE_KINDS = ("title", "responsibility", "skill", "domain")
PASSAGE_KINDS = RESUME_PASSAGE_KINDS + JOB_PASSAGE_KINDS


class DocumentPassage(IdMixin, TenantMixin, Base):
    """A piece of a resume or of a job version, embedded for semantic retrieval (C8-38, ADR-0096):
    a resume's summary, jobs and projects, each in the resume's own words, or a job version's
    title, responsibilities, skills and domain. Retrieval proposes evidence; it never proves it.
    `model` says which embedding model made `embedding`: only passages of one model are compared,
    and a trigger keeps the passages of one resume, or of one job version, to one model (ADR-0134).
    """

    __tablename__ = "document_passages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "job_id"], ["jobs.organization_id", "jobs.id"], ondelete="CASCADE"
        ),
        CheckConstraint(
            f"kind IN ({', '.join(repr(kind) for kind in PASSAGE_KINDS)})", name="kind"
        ),
        CheckConstraint("(document_id IS NULL) <> (job_id IS NULL)", name="owner"),
        CheckConstraint("(job_id IS NULL) = (job_version IS NULL)", name="job_version"),
        CheckConstraint(
            "model NOT IN ('', 'unknown') AND dimensions = vector_dims(embedding)",
            name="embedding_model",
        ),
        Index(
            "uq_document_passages_document",
            "organization_id",
            "document_id",
            "kind",
            "ordinal",
            unique=True,
            postgresql_where=text("document_id IS NOT NULL"),
        ),
        Index(
            "uq_document_passages_job",
            "organization_id",
            "job_id",
            "job_version",
            "kind",
            "ordinal",
            unique=True,
            postgresql_where=text("job_id IS NOT NULL"),
        ),
    )

    document_id: Mapped[UUID | None]
    job_id: Mapped[UUID | None]
    job_version: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text)
    ordinal: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    page: Mapped[int | None] = mapped_column(Integer)
    section: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    model: Mapped[str] = mapped_column(Text)
    dimensions: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
