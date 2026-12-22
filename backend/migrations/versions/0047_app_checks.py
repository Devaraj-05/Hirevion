"""The app's identity, checked by the server (C9, ADR-0115).

- **`desktop_releases.executable_sha256`:** the released program file's fingerprint.
- **`app_checks`:** every answer of an interview's app to the question what it is. Never changed
  or deleted by the application; it goes with its interview.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0047"
down_revision: str | Sequence[str] | None = "0046"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "app_checks"
OUTCOMES = ("verified", "outdated", "unknown_build", "altered", "unanswered")


def upgrade() -> None:
    op.add_column("desktop_releases", sa.Column("executable_sha256", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_desktop_releases_executable_sha256"),
        "desktop_releases",
        "executable_sha256 ~ '^[0-9a-f]{64}$'",
    )
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("interview_id", sa.Uuid(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column(
            "reasons",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("during_interview", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("app_version", sa.Text(), nullable=True),
        sa.Column("channel", sa.Text(), nullable=True),
        sa.Column("arch", sa.Text(), nullable=True),
        sa.Column("executable_sha256", sa.Text(), nullable=True),
        sa.Column("signature", sa.Text(), nullable=True),
        sa.Column("clock_offset_seconds", sa.Integer(), nullable=True),
        sa.Column("release_id", sa.Uuid(), nullable=True),
        sa.Column("device_jkt", sa.Text(), nullable=True),
        sa.CheckConstraint(
            f"outcome IN ({', '.join(repr(one) for one in OUTCOMES)})",
            name=op.f(f"ck_{TABLE}_outcome"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "interview_id"],
            ["interviews.organization_id", "interviews.id"],
            name=op.f(f"fk_{TABLE}_organization_id_interview_id_interviews"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["release_id"],
            ["desktop_releases.id"],
            name=op.f(f"fk_{TABLE}_release_id_desktop_releases"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(f"ix_{TABLE}_interview_id", TABLE, ["interview_id", "checked_at"])
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT"]))


def downgrade() -> None:
    op.drop_table(TABLE)
    op.drop_constraint(
        op.f("ck_desktop_releases_executable_sha256"), "desktop_releases", type_="check"
    )
    op.drop_column("desktop_releases", "executable_sha256")
