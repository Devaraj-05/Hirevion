"""SAML 2.0 single sign-on (D4-3 SP-19; ADR-0100).

`sso_connections` admits `protocol = 'saml'` (its provider `saml`):

- the provider's entity ID goes in `issuer`, as an OIDC issuer does;
- `sso_url`: its HTTP-Redirect sign-in URL;
- `certificates`: one to three signing certificates, as PEM (two while a key rolls over);
- `email_attribute`: the attribute that carries the email, when the NameID isn't one.

The OIDC client fields become optional; each protocol requires its own fields. Going down
removes SAML connections (and their linked identities), which the older schema can't hold.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0042"
down_revision: str | Sequence[str] | None = "0041"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "sso_connections"
CHECKS = {
    "protocol": "protocol IN ('oidc', 'saml')",
    "provider": "provider IN ('entra', 'oidc', 'saml')",
    "protocol_provider": "(protocol = 'saml') = (provider = 'saml')",
    "oidc_client": "protocol <> 'oidc' OR (client_id IS NOT NULL AND client_secret IS NOT NULL)",
    "saml_provider": (
        "protocol <> 'saml' OR (sso_url IS NOT NULL AND certificates IS NOT NULL "
        "AND cardinality(certificates) BETWEEN 1 AND 3)"
    ),
}


def upgrade() -> None:
    op.drop_constraint(op.f("ck_sso_connections_protocol"), TABLE, type_="check")
    op.drop_constraint(op.f("ck_sso_connections_provider"), TABLE, type_="check")
    op.add_column(TABLE, sa.Column("sso_url", sa.Text(), nullable=True))
    op.add_column(TABLE, sa.Column("certificates", postgresql.ARRAY(sa.Text()), nullable=True))
    op.add_column(TABLE, sa.Column("email_attribute", sa.Text(), nullable=True))
    op.alter_column(TABLE, "client_id", existing_type=sa.Text(), nullable=True)
    op.alter_column(TABLE, "client_secret", existing_type=sa.LargeBinary(), nullable=True)
    for name, condition in CHECKS.items():
        op.create_check_constraint(op.f(f"ck_sso_connections_{name}"), TABLE, condition)


def downgrade() -> None:
    op.execute("DELETE FROM sso_connections WHERE protocol = 'saml'")
    for name in CHECKS:
        op.drop_constraint(op.f(f"ck_sso_connections_{name}"), TABLE, type_="check")
    op.alter_column(TABLE, "client_secret", existing_type=sa.LargeBinary(), nullable=False)
    op.alter_column(TABLE, "client_id", existing_type=sa.Text(), nullable=False)
    op.drop_column(TABLE, "email_attribute")
    op.drop_column(TABLE, "certificates")
    op.drop_column(TABLE, "sso_url")
    op.create_check_constraint(op.f("ck_sso_connections_protocol"), TABLE, "protocol IN ('oidc')")
    op.create_check_constraint(
        op.f("ck_sso_connections_provider"), TABLE, "provider IN ('entra', 'oidc')"
    )
