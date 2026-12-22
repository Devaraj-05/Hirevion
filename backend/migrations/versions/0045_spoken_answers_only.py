"""Spoken answers only (ADR-0104, owner 2026-12-22).

Typed answers were an accommodation, `text_answers`, that turned an interview into a text one. The
kind no longer exists, so it leaves the requests, the decisions and the interviews that hold it; a
request for nothing else goes with it (the interview's own history keeps the event). Interviews
already taken keep their answers and how each was given.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0045"
down_revision: str | Sequence[str] | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE accommodations SET kinds = array_remove(kinds, 'text_answers'), "
        "approved_kinds = array_remove(approved_kinds, 'text_answers') "
        "WHERE 'text_answers' = ANY (kinds)"
    )
    op.execute("DELETE FROM accommodations WHERE cardinality(kinds) = 0")
    op.execute(
        "UPDATE interviews SET policy = jsonb_set(policy - 'answer_mode', '{accommodations}', "
        "COALESCE(policy->'accommodations', '[]'::jsonb) - 'text_answers') "
        "WHERE policy ? 'answer_mode' OR policy->'accommodations' ? 'text_answers'"
    )
    op.execute(
        "UPDATE candidate_requests SET details = jsonb_set(details, '{kinds}', "
        "(details->'kinds') - 'text_answers') WHERE details->'kinds' ? 'text_answers'"
    )


def downgrade() -> None:
    """Nothing to bring back: the kind is gone from the code."""
