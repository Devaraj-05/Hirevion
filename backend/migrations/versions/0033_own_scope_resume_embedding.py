"""Own scope and each resume's own embedding (C8-23; ADR-0080).

- `users.access_scope` may be `own`: only the jobs a user is the recruiter or the hiring manager
  of, and what is under them. Organisation-wide users who hold the recruiter or hiring-manager
  role, and not the admin role, become `own` (the owner, 2026-12-05: "a recruiter sees only
  their own jobs").
- `documents.embedding`: a resume's own embedding, so a job's ranking reads the resume uploaded
  to it rather than the person's latest one.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0033"
down_revision: str | Sequence[str] | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_users_access_scope"), "users", type_="check")
    op.create_check_constraint(
        op.f("ck_users_access_scope"), "users", "access_scope IN ('organization', 'teams', 'own')"
    )
    op.execute(
        """
        UPDATE users SET access_scope = 'own'
        WHERE access_scope = 'organization'
          AND EXISTS (
            SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id
            WHERE ur.user_id = users.id AND r.key IN ('recruiter', 'hiring_manager'))
          AND NOT EXISTS (
            SELECT 1 FROM user_roles ur JOIN roles r ON r.id = ur.role_id
            WHERE ur.user_id = users.id AND r.key IN ('org_admin', 'super_admin'))
        """
    )
    op.add_column("documents", sa.Column("embedding", Vector(1536), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "embedding")
    op.execute("UPDATE users SET access_scope = 'organization' WHERE access_scope = 'own'")
    op.drop_constraint(op.f("ck_users_access_scope"), "users", type_="check")
    op.create_check_constraint(
        op.f("ck_users_access_scope"), "users", "access_scope IN ('organization', 'teams')"
    )
