"""AI configuration, usage and quotas (D5-3 SP-22; ADR-0058).

- `organization_settings.ai`: the organisation's own AI settings (the share of its monthly
  budget at which administrators are warned).
- The platform sets an organisation's quotas (super admin, in that organisation's tenant), so
  the app may now insert, update and delete `quotas`; row-level security still keeps each
  write to the tenant it runs in.
- `legal_holds` gets the tenant index every tenant table has (`TenantMixin`), which 0026 left out.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql
from hirevion_core.settings import APP_ROLE

revision: str = "0028"
down_revision: str | Sequence[str] | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column(
            "ai",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.execute(grant_sql("quotas", ["INSERT", "UPDATE", "DELETE"]))
    op.create_index(op.f("ix_legal_holds_organization_id"), "legal_holds", ["organization_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_legal_holds_organization_id"), table_name="legal_holds")
    op.execute(f"REVOKE INSERT, UPDATE, DELETE ON quotas FROM {APP_ROLE}")
    op.drop_column("organization_settings", "ai")
