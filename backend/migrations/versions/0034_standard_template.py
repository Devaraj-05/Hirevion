"""The organisation's standard interview template (C8-25; ADR-0082).

With no template chosen and none on the job, scheduling uses the organisation's standard
template, made on first use from the interview defaults. `organization_settings` points at it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | Sequence[str] | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column("standard_template_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_organization_settings_standard_template_id_interview_templates"),
        "organization_settings",
        "interview_templates",
        ["standard_template_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_organization_settings_standard_template_id_interview_templates"),
        "organization_settings",
        type_="foreignkey",
    )
    op.drop_column("organization_settings", "standard_template_id")
