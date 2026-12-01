"""Platform health (D5-4c SP-22; ADR-0061).

`platform_health()`: counts across every tenant for the platform's health page: the outbox
backlog (unpublished events, the oldest one's age, events retried more than five times), AI
calls and failures in the last hour, and organisations by status. Aggregates only, no row of any
tenant's data (cross-tenant, like the scheduler's function).
"""

from collections.abc import Sequence

from alembic import op

from hirevion_core.settings import APP_ROLE

revision: str = "0030"
down_revision: str | Sequence[str] | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCTION = "platform_health()"


def upgrade() -> None:
    op.execute(
        """
CREATE FUNCTION platform_health()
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
        (SELECT coalesce(extract(epoch FROM now() - min(created_at)), 0)
           FROM outbox_events WHERE published_at IS NULL),
        (SELECT count(*) FROM outbox_events WHERE published_at IS NULL AND attempts > 5),
        (SELECT count(*) FROM ai_invocations WHERE occurred_at >= now() - interval '1 hour'),
        (SELECT count(*) FROM ai_invocations
           WHERE occurred_at >= now() - interval '1 hour' AND status <> 'ok'),
        (SELECT count(*) FROM organizations WHERE status = 'active'),
        (SELECT count(*) FROM organizations WHERE status <> 'active')
$$
"""
    )
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {FUNCTION}")
