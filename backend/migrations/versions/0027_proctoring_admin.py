"""The proctoring policy editor and the platform's app catalogue (D5-2 SP-22; PRD §61, §64;
ADR-0057).

- `organization_settings.proctoring`: the organisation's overrides of the default severities,
  escalation, gaze and nudges, and which accommodations candidates may ask for.
- The platform (and only the platform, in its own tenant) writes the app category catalogue and
  the rules every organisation inherits (`app_rules.organization_id IS NULL`). Everyone still
  reads them; organisations keep writing only their own rules.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import CURRENT_ORG, grant_sql
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.settings import APP_ROLE

revision: str = "0027"
down_revision: str | Sequence[str] | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLATFORM = f"{CURRENT_ORG} = '{PLATFORM_ORGANIZATION_ID}'::uuid"
GLOBAL_RULE = f"organization_id IS NULL AND {PLATFORM}"


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column(
            "proctoring",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    # The catalogue: read by everyone, written only by the platform.
    op.execute("ALTER TABLE app_categories ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY app_categories_read ON app_categories FOR SELECT TO {APP_ROLE} USING (true)"
    )
    op.execute(
        f"CREATE POLICY app_categories_insert ON app_categories FOR INSERT TO {APP_ROLE} "
        f"WITH CHECK ({PLATFORM})"
    )
    op.execute(
        f"CREATE POLICY app_categories_update ON app_categories FOR UPDATE TO {APP_ROLE} "
        f"USING ({PLATFORM}) WITH CHECK ({PLATFORM})"
    )
    op.execute(grant_sql("app_categories", ["INSERT", "UPDATE"]))
    # The rules every organisation inherits, written by the platform in its own tenant.
    op.execute(
        f"CREATE POLICY app_rules_platform_insert ON app_rules FOR INSERT TO {APP_ROLE} "
        f"WITH CHECK ({GLOBAL_RULE})"
    )
    op.execute(
        f"CREATE POLICY app_rules_platform_update ON app_rules FOR UPDATE TO {APP_ROLE} "
        f"USING ({GLOBAL_RULE}) WITH CHECK ({GLOBAL_RULE})"
    )
    op.execute(
        f"CREATE POLICY app_rules_platform_delete ON app_rules FOR DELETE TO {APP_ROLE} "
        f"USING ({GLOBAL_RULE})"
    )


def downgrade() -> None:
    for policy in ("insert", "update", "delete"):
        op.execute(f"DROP POLICY app_rules_platform_{policy} ON app_rules")
    op.execute(f"REVOKE INSERT, UPDATE ON app_categories FROM {APP_ROLE}")
    for policy in ("read", "insert", "update"):
        op.execute(f"DROP POLICY app_categories_{policy} ON app_categories")
    op.execute("ALTER TABLE app_categories DISABLE ROW LEVEL SECURITY")
    op.drop_column("organization_settings", "proctoring")
