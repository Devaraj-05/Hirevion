"""Photo and ID photo at the start, compared by a person (Q124; ADR-0162).

- **`organization_settings.identity_check`:** whether candidates are asked for a photo, or a photo
  and an ID, and whether an Aadhaar card may be one of the IDs.
- **`identity_checks`:** one per interview: what was asked, whether the candidate chose another
  way, and what a person decided.
- **`identity_photos`:** the pictures of it: where each is stored (encrypted), and what the
  candidate's computer measured. No number, no name, no measurement of a face.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from hirevion_core.db.rls import grant_sql, tenant_policy_sql

revision: str = "0067"
down_revision: str | Sequence[str] | None = "0066"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHECKS, PHOTOS = "identity_checks", "identity_photos"
MODES = ("photo", "photo_and_id")
OUTCOMES = ("same_person", "not_sure", "different_person")
METHODS = ("photos", "another_way")
KINDS = ("face", "document", "start", "middle", "end")
DOCUMENTS = ("driving_licence", "voter_id", "pan_card", "passport", "other", "aadhaar")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _id(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.Uuid(), nullable=nullable)


def _when(name: str, *, default: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        server_default=sa.text("now()") if default else None,
        nullable=not default,
    )


def _check(table: str, name: str, rule: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(rule, name=op.f(f"ck_{table}_{name}"))


def _tenant(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id"],
        ["organizations.id"],
        name=op.f(f"fk_{table}_organization_id_organizations"),
    )


def _belongs(table: str, column: str, to: str, *, cascade: bool) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column],
        [f"{to}.organization_id", f"{to}.id"],
        name=op.f(f"fk_{table}_organization_id_{column}_{to}"),
        ondelete="CASCADE" if cascade else None,
    )


def upgrade() -> None:
    op.add_column(
        "organization_settings",
        sa.Column("identity_check", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
    )
    op.create_table(
        CHECKS,
        _id("id"),
        _id("organization_id"),
        _when("created_at", default=True),
        _id("interview_id"),
        sa.Column("mode", sa.Text(), nullable=False),
        _when("other_way_at"),
        sa.Column("outcome", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        _id("decided_by", nullable=True),
        _when("decided_at"),
        _when("photos_deleted_at"),
        _check(CHECKS, "mode", _in("mode", MODES)),
        _check(CHECKS, "outcome", f"outcome IS NULL OR {_in('outcome', OUTCOMES)}"),
        _check(CHECKS, "method", f"method IS NULL OR {_in('method', METHODS)}"),
        _check(
            CHECKS,
            "decided",
            "num_nonnulls(outcome, method, decided_by, decided_at) IN (0, 4)",
        ),
        _tenant(CHECKS),
        _belongs(CHECKS, "interview_id", "interviews", cascade=True),
        _belongs(CHECKS, "decided_by", "users", cascade=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{CHECKS}")),
        sa.UniqueConstraint("organization_id", "id", name=op.f(f"uq_{CHECKS}_organization_id_id")),
        sa.UniqueConstraint("interview_id", name=op.f(f"uq_{CHECKS}_interview_id")),
    )
    op.create_index(op.f(f"ix_{CHECKS}_organization_id"), CHECKS, ["organization_id"])
    op.create_table(
        PHOTOS,
        _id("id"),
        _id("organization_id"),
        _when("created_at", default=True),
        _id("check_id"),
        _id("interview_id"),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("document_type", sa.Text(), nullable=True),
        sa.Column("covered", sa.Boolean(), nullable=True),
        sa.Column("blob_path", sa.Text(), nullable=False),
        sa.Column("bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("quality", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        _check(PHOTOS, "kind", _in("kind", KINDS)),
        _check(
            PHOTOS,
            "document",
            "(kind = 'document') = (document_type IS NOT NULL) "
            "AND (kind = 'document') = (covered IS NOT NULL)",
        ),
        _check(
            PHOTOS,
            "document_type",
            f"document_type IS NULL OR {_in('document_type', DOCUMENTS)}",
        ),
        # An Aadhaar number is never stored: such a picture has its number covered.
        _check(PHOTOS, "aadhaar", "document_type IS DISTINCT FROM 'aadhaar' OR covered"),
        _check(PHOTOS, "bytes", "bytes > 0"),
        _tenant(PHOTOS),
        _belongs(PHOTOS, "check_id", CHECKS, cascade=True),
        _belongs(PHOTOS, "interview_id", "interviews", cascade=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PHOTOS}")),
        sa.UniqueConstraint("check_id", "kind", name=op.f(f"uq_{PHOTOS}_check_id_kind")),
    )
    op.create_index(op.f(f"ix_{PHOTOS}_organization_id"), PHOTOS, ["organization_id"])
    op.create_index(op.f(f"ix_{PHOTOS}_interview_id"), PHOTOS, ["interview_id"])
    for table in (CHECKS, PHOTOS):
        for statement in tenant_policy_sql(table):
            op.execute(statement)
        op.execute(grant_sql(table, ["SELECT", "INSERT", "UPDATE", "DELETE"]))


def downgrade() -> None:
    op.drop_table(PHOTOS)
    op.drop_table(CHECKS)
    op.drop_column("organization_settings", "identity_check")
