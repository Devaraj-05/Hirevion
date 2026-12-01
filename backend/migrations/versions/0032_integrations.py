"""ATS integrations (D6-2 SP-20; ADR-0064).

- `integrations`: one connection to an applicant tracking system: its provider, its non-secret
  configuration (base URL, field mapping), its credentials sealed with AES-GCM, and its state.
- `integration_links`: external id to local id, per integration and kind (job, candidate,
  application), so every sync is idempotent; the evaluation last pushed for an application.
- `integration_runs`: what each sync did (counts, error).
- Applications may now come from an ATS (`source = 'ats'`).
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0032"
down_revision: str | Sequence[str] | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, *, nullable: bool = False) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def _tenant(table: str) -> list[Any]:
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{table}_organization_id_organizations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def upgrade() -> None:
    op.create_table(
        "integrations",
        *_tenant("integrations"),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("sealed_secrets", sa.LargeBinary(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _ts("last_sync_at", nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_integrations_name")),
    )
    op.create_index(op.f("ix_integrations_organization_id"), "integrations", ["organization_id"])
    op.create_table(
        "integration_links",
        *_tenant("integration_links"),
        sa.Column("integration_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("local_id", sa.Uuid(), nullable=False),
        sa.Column("pushed_evaluation_id", sa.Uuid(), nullable=True),
        _ts("synced_at"),
        sa.CheckConstraint(
            "kind IN ('job', 'candidate', 'application')", name=op.f("ck_integration_links_kind")
        ),
        sa.CheckConstraint(
            "length(external_id) BETWEEN 1 AND 200", name=op.f("ck_integration_links_external_id")
        ),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            ["integrations.id"],
            name=op.f("fk_integration_links_integration_id_integrations"),
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        op.f("ix_integration_links_organization_id"), "integration_links", ["organization_id"]
    )
    op.create_index(
        op.f("ux_integration_links_external"),
        "integration_links",
        ["integration_id", "kind", "external_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_integration_links_local"),
        "integration_links",
        ["integration_id", "kind", "local_id"],
    )
    op.create_table(
        "integration_runs",
        *_tenant("integration_runs"),
        sa.Column("integration_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_by", sa.Uuid(), nullable=True),
        _ts("started_at"),
        _ts("finished_at", nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')", name=op.f("ck_integration_runs_status")
        ),
        sa.ForeignKeyConstraint(
            ["integration_id"],
            ["integrations.id"],
            name=op.f("fk_integration_runs_integration_id_integrations"),
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        op.f("ix_integration_runs_organization_id"), "integration_runs", ["organization_id"]
    )
    op.create_index(
        op.f("ix_integration_runs_integration"),
        "integration_runs",
        ["integration_id", "started_at"],
    )
    for table in ("integrations", "integration_links", "integration_runs"):
        for statement in tenant_policy_sql(table):
            op.execute(statement)
    op.execute(grant_sql("integrations", ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql("integration_links", ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.execute(grant_sql("integration_runs", ["SELECT", "INSERT", "UPDATE", "DELETE"]))
    op.drop_constraint(op.f("ck_applications_source"), "applications", type_="check")
    op.create_check_constraint(
        op.f("ck_applications_source"), "applications", "source IN ('upload', 'ats')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_applications_source"), "applications", type_="check")
    op.create_check_constraint(
        op.f("ck_applications_source"), "applications", "source IN ('upload')"
    )
    for table in ("integration_runs", "integration_links", "integrations"):
        op.drop_table(table)
