"""A resume's reading picks up where it stopped, and says its language (C9, audit Q31 and Q105;
ADR-0132, ADR-0136).

`documents.reading` keeps what is already paid for while a resume is on its way: its pages as they
were read (masked, as `text` is) and then its parse. A retry goes on from there; it is empty again
once the resume is parsed. `documents.language` is what the resume is written in ("hi"), where
it can be told; resumes read before this have none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0059"
down_revision: str | Sequence[str] | None = "0058"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("reading", postgresql.JSONB(), nullable=True))
    op.add_column("documents", sa.Column("language", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "language")
    op.drop_column("documents", "reading")
