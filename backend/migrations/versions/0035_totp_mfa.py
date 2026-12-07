"""Two-step sign-in with TOTP (D4-1 SP-19; ADR-0086).

- `users`: the TOTP secret sealed under HV_MFA_KEY, when it was confirmed, and the last step
  used (no code twice).
- `mfa_recovery_codes`: the SHA-256 of each recovery code; each works once.
- `auth_tokens.purpose` gains `mfa_challenge`: the five-minute token between a right password
  and the code.
- `organization_settings.security`: who must use two-step sign-in.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0035"
down_revision: str | Sequence[str] | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "mfa_recovery_codes"
PURPOSES_BEFORE = "purpose IN ('set_password', 'reset_password', 'verify_email')"
PURPOSES_AFTER = "purpose IN ('set_password', 'reset_password', 'verify_email', 'mfa_challenge')"


def _ts(name: str, *, nullable: bool) -> sa.Column[datetime]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=None if nullable else sa.text("now()"),
        nullable=nullable,
    )


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_secret", sa.LargeBinary(), nullable=True))
    op.add_column("users", _ts("totp_enabled_at", nullable=True))
    op.add_column("users", sa.Column("totp_last_step", sa.BigInteger(), nullable=True))

    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.LargeBinary(), nullable=False),
        _ts("created_at", nullable=False),
        _ts("used_at", nullable=True),
        sa.CheckConstraint("octet_length(code_hash) = 32", name=op.f(f"ck_{TABLE}_code_hash")),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            name=op.f(f"fk_{TABLE}_organization_id_organizations"),
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "user_id"],
            ["users.organization_id", "users.id"],
            name=op.f(f"fk_{TABLE}_organization_id_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("user_id", "code_hash", name=op.f(f"uq_{TABLE}_user_id_code_hash")),
    )
    op.create_index(op.f(f"ix_{TABLE}_organization_id"), TABLE, ["organization_id"])
    op.create_index("ix_mfa_recovery_codes_user_id", TABLE, ["user_id"])
    for statement in tenant_policy_sql(TABLE):
        op.execute(statement)
    op.execute(grant_sql(TABLE, ["SELECT", "INSERT", "UPDATE", "DELETE"]))

    op.drop_constraint(op.f("ck_auth_tokens_purpose"), "auth_tokens", type_="check")
    op.create_check_constraint(op.f("ck_auth_tokens_purpose"), "auth_tokens", PURPOSES_AFTER)

    op.add_column(
        "organization_settings",
        sa.Column(
            "security",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("organization_settings", "security")
    op.execute("DELETE FROM auth_tokens WHERE purpose = 'mfa_challenge'")
    op.drop_constraint(op.f("ck_auth_tokens_purpose"), "auth_tokens", type_="check")
    op.create_check_constraint(op.f("ck_auth_tokens_purpose"), "auth_tokens", PURPOSES_BEFORE)
    op.drop_table(TABLE)
    op.drop_column("users", "totp_last_step")
    op.drop_column("users", "totp_enabled_at")
    op.drop_column("users", "totp_secret")
