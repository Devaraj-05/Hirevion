"""Passages for semantic retrieval (C8-38; ADR-0096).

`document_passages`: a resume's summary, jobs and projects, or a job version's title,
responsibilities, skills and domain, each with its embedding and the model that made it. Owned by
a document or by a job and its version, never both. RLS like every tenant table; the app may read,
add and remove passages (removed when they are embedded again with another model).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0040"
down_revision: str | Sequence[str] | None = "0039"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "document_passages"
KINDS = ("summary", "position", "project", "title", "responsibility", "skill", "domain")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("job_version", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("section", sa.Text(), nullable=True),
        sa.Column("embedding", Vector(1536), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"kind IN ({', '.join(repr(kind) for kind in KINDS)})",
            name=op.f(f"ck_{TABLE}_kind"),
        ),
        sa.CheckConstraint(
            "(document_id IS NULL) <> (job_id IS NULL)", name=op.f(f"ck_{TABLE}_owner")
        ),
        sa.CheckConstraint(
            "(job_id IS NULL) = (job_version IS NULL)", name=op.f(f"ck_{TABLE}_job_version")
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["documents.organization_id", "documents.id"],
            name=op.f(f"fk_{TABLE}_organization_id_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "job_id"],
            ["jobs.organization_id", "jobs.id"],
            name=op.f(f"fk_{TABLE}_organization_id_job_id_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    op.create_index(
        "uq_document_passages_document",
        TABLE,
        ["organization_id", "document_id", "kind", "ordinal"],
        unique=True,
        postgresql_where=sa.text("document_id IS NOT NULL"),
    )
    op.create_index(
        "uq_document_passages_job",
        TABLE,
        ["organization_id", "job_id", "job_version", "kind", "ordinal"],
        unique=True,
        postgresql_where=sa.text("job_id IS NOT NULL"),
    )
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "DELETE"]))


def downgrade() -> None:
    op.drop_index("uq_document_passages_job", table_name=TABLE)
    op.drop_index("uq_document_passages_document", table_name=TABLE)
    op.drop_index(op.f(f"ix_{TABLE}_organization_id"), table_name=TABLE)
    op.drop_table(TABLE)
