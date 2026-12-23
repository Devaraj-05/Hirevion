"""Consent per purpose, and taking it back (Q149, Q165; ADR-0128).

`consents` now says how each answer was asked for (`basis`), where (`channel`), in which language,
against which policy versions, whether it gives or takes back, and what taking it back did.

The rows from before say what they were: one box for the whole notice (`combined`), given in the
desktop app in the interview's language. No policy versions are filled in, because none were shown.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0049"
down_revision: str | Sequence[str] | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMPTY = sa.text("'{}'::jsonb")
CHECKS = {
    "kind": "kind IN ('given', 'withdrawn')",
    "basis": "basis IN ('per_purpose', 'combined')",
    "channel": "channel IN ('desktop', 'portal')",
}


def upgrade() -> None:
    op.add_column("consents", sa.Column("kind", sa.Text(), server_default="given", nullable=False))
    op.add_column("consents", sa.Column("basis", sa.Text(), nullable=True))
    op.add_column("consents", sa.Column("channel", sa.Text(), nullable=True))
    op.add_column("consents", sa.Column("locale", sa.Text(), nullable=True))
    for name in ("policies", "effects"):
        op.add_column(
            "consents",
            sa.Column(name, postgresql.JSONB(), server_default=EMPTY, nullable=False),
        )
    op.execute(
        "UPDATE consents SET basis = 'combined', channel = 'desktop', locale = interviews.locale "
        "FROM interviews WHERE interviews.id = consents.interview_id"
    )
    for name in ("basis", "channel", "locale"):
        op.alter_column("consents", name, nullable=False)
    for name, check in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_consents_{name}"), "consents", check)


def downgrade() -> None:
    for name in CHECKS:
        op.drop_constraint(op.f(f"ck_consents_{name}"), "consents", type_="check")
    for name in ("effects", "policies", "locale", "channel", "basis", "kind"):
        op.drop_column("consents", name)
