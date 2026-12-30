"""Outbox events that take turns (C9, audit Q31 and Q99; ADR-0132).

The relay hands out the reading and screening of resumes a little at a time, so hundreds of their
events may wait in the outbox for minutes with nothing wrong. `platform_health()` measured the
oldest event's age and would call that a stuck outbox. For these two topics it now counts from the
last event handed out, if that is later: they are stuck when nothing moves.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055"
down_revision: str | Sequence[str] | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TURNS = "('documents', 'screening')"
OLDEST = """SELECT coalesce(extract(epoch FROM now() - min(created_at)), 0)
           FROM outbox_events WHERE published_at IS NULL"""
STILL = f"""SELECT coalesce(max(extract(epoch FROM now() - waiting.since)), 0) FROM (
            SELECT min(created_at) AS since FROM outbox_events
              WHERE published_at IS NULL AND topic NOT IN {TURNS}
            UNION ALL
            SELECT greatest(min(created_at), (
                SELECT max(moved.published_at) FROM outbox_events AS moved
                  WHERE moved.topic = queued.topic AND moved.topic IN {TURNS}
              )) FROM outbox_events AS queued
              WHERE published_at IS NULL AND topic IN {TURNS} GROUP BY topic
          ) AS waiting"""  # noqa: S608  # nosec B608 - fixed words


def _function(oldest: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION platform_health()
RETURNS TABLE (
    outbox_pending bigint,
    outbox_oldest_seconds double precision,
    outbox_retrying bigint,
    ai_calls_hour bigint,
    ai_failures_hour bigint,
    organizations_active bigint,
    organizations_suspended bigint
)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp
AS $$
    SELECT
        (SELECT count(*) FROM outbox_events WHERE published_at IS NULL),
        ({oldest}),
        (SELECT count(*) FROM outbox_events WHERE published_at IS NULL AND attempts > 5),
        (SELECT count(*) FROM ai_invocations WHERE occurred_at >= now() - interval '1 hour'),
        (SELECT count(*) FROM ai_invocations
           WHERE occurred_at >= now() - interval '1 hour' AND status <> 'ok'),
        (SELECT count(*) FROM organizations WHERE status = 'active'),
        (SELECT count(*) FROM organizations WHERE status <> 'active')
$$
"""  # noqa: S608  # nosec B608 - fixed words


def upgrade() -> None:
    op.create_index(
        "ix_outbox_events_turns",
        "outbox_events",
        ["topic", "published_at"],
        # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        postgresql_where=sa.text(f"topic IN {TURNS}"),
    )
    op.execute(_function(STILL))


def downgrade() -> None:
    op.execute(_function(OLDEST))
    op.drop_index("ix_outbox_events_turns", table_name="outbox_events")
