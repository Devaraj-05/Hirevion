"""Costs of every AI call and interview; backup and alert records (C9).

Reserved: the lane that names it fills it in. Until then it changes nothing.
"""

from collections.abc import Sequence

revision: str = "0061"
down_revision: str | Sequence[str] | None = "0060"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
