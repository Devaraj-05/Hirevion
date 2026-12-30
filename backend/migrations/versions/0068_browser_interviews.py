"""Interviews in a browser when the recruiter allows it (Q132; ADR-0164).

- **`candidate_devices.client`:** what a device key belongs to, the Windows app or a browser. A
  key is one of the two for good, so a browser's key never passes for the app's.
- **`interview_sessions.client`, `.not_checked`:** what the interview was taken in, and what
  nobody could look at because of it. The server writes both when the interview starts.
- **`consents.channel`:** a consent may come from a browser too.

The organisation's switch (`organization_settings.candidate_access`) and an interview's own choice
(`interviews.policy`) are keys of columns that exist; both mean no when they're missing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0068"
down_revision: str | Sequence[str] | None = "0067"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

IS_CLIENT = "client IN ('app', 'browser')"
CHANNEL = "ck_consents_channel"


def upgrade() -> None:
    for table in ("candidate_devices", "interview_sessions"):
        op.add_column(table, sa.Column("client", sa.Text(), server_default="app", nullable=False))
        op.create_check_constraint(op.f(f"ck_{table}_client"), table, IS_CLIENT)
    op.add_column(
        "interview_sessions",
        sa.Column("not_checked", ARRAY(sa.Text()), server_default="{}", nullable=False),
    )
    op.drop_constraint(op.f(CHANNEL), "consents", type_="check")
    op.create_check_constraint(
        op.f(CHANNEL), "consents", "channel IN ('desktop', 'portal', 'browser')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(CHANNEL), "consents", type_="check")
    # A consent row is never changed, but the older rule has no word for a browser.
    op.execute("UPDATE consents SET channel = 'portal' WHERE channel = 'browser'")
    op.create_check_constraint(op.f(CHANNEL), "consents", "channel IN ('desktop', 'portal')")
    op.drop_column("interview_sessions", "not_checked")
    for table in ("interview_sessions", "candidate_devices"):
        op.drop_constraint(op.f(f"ck_{table}_client"), table, type_="check")
        op.drop_column(table, "client")
