"""Bootstrapping identity (SP-02 spec, "Sign-in, sessions and CSRF").

- `create_super_admin`: the first platform user, invited with a set-password link (no password
  ever goes on a command line).
- `seed_identity`: a development organisation with one real user per role, sharing the
  `HV_SEED_PASSWORD` from `.env`. It refuses to run in production. The seeded admins get
  two-step sign-in with a secret derived from that password (`hv totp` prints their code).
- `seed_sso`: connects that organisation to the local Keycloak (`hv up --sso`, `hv sso-dev`,
  ADR-0087), so single sign-on can be tried end to end without a real provider.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.scope import default_scope
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.mfa import seal_secret
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.passwords import hash_password
from hirevion_core.identity.permissions import ORGANIZATION_ROLES, permissions_for
from hirevion_core.identity.roles import ensure_system_roles
from hirevion_core.identity.scim import token as scim_token
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import ConnectionInput, save_connection
from hirevion_core.identity.tokens import issue_token
from hirevion_core.identity.totp import SECRET_BYTES, code_at, step_at
from hirevion_core.models import (
    Department,
    Organization,
    Role,
    Team,
    TeamMember,
    User,
    UserRole,
    VerifiedDomain,
)

SEED_ORGANIZATION_SLUG = "acme-dev"
SEED_ORGANIZATION_NAME = "Acme Talent (dev)"
# A second one with the same roles, for whoever tests that neither reaches the other (Q151).
SEED_SECOND_SLUG = "globex-dev"
SEED_SECOND_NAME = "Globex Hiring (dev)"
SEED_DEPARTMENT = "Engineering"
SEED_TEAM = "Platform hiring"
SEED_SUPER_ADMIN_EMAIL = "super@hirevion.example.test"
# The seeded roles that must use two-step sign-in by default (ADR-0086).
SEED_MFA_ROLES = frozenset({"org_admin", "super_admin"})
# The local Keycloak's synthetic realm (infrastructure/local/keycloak): its users' email domain,
# and the group whose members become organisation admins; everyone else joins as a recruiter.
SEED_SSO_DOMAIN = "acme-sso.example.test"
SEED_SSO_ADMIN_GROUP = "hirevion-admins"
# The same synthetic names as the web app's development sessions.
SEED_NAMES = {
    "super_admin": "Sam Platform",
    "org_admin": "Olivia Admin",
    "recruiter": "Ravi Recruiter",
    "hiring_manager": "Hema Manager",
    "interviewer": "Ishan Reviewer",
}


class AccountExists(Exception):
    """An account already uses that email address."""


class ProductionRefused(Exception):
    """Development seed data never goes into a production database."""


@dataclass(frozen=True, slots=True)
class SeedResult:
    organization_id: UUID
    created: list[str]


def seed_email(role: str, *, second: bool = False) -> str:
    return f"{role.replace('_', '-')}@{'globex' if second else 'acme'}.example.test"


def seed_emails(*, second: bool = False) -> list[str]:
    """Every seeded account: one per organisation role, then the platform super admin; or those
    of the second organisation."""
    people = [seed_email(role, second=second) for role in ORGANIZATION_ROLES]
    return people if second else [*people, SEED_SUPER_ADMIN_EMAIL]


def seed_mfa_emails() -> list[str]:
    """The seeded accounts that have two-step sign-in (`hv totp` prints their codes)."""
    return [seed_email("org_admin"), SEED_SUPER_ADMIN_EMAIL, seed_email("org_admin", second=True)]


async def _exists(db: Database, email: str) -> bool:
    async with db.unscoped() as session:
        found = await session.execute(
            text("SELECT 1 FROM auth_user_by_email(:email)"), {"email": email}
        )
        return found.first() is not None


async def _grant(session: AsyncSession, organization_id: UUID, user_id: UUID, key: str) -> None:
    role_id = await session.scalar(
        select(Role.id).where(Role.organization_id == organization_id, Role.key == key)
    )
    if role_id is None:
        raise LookupError(f"the organisation has no {key} role")
    session.add(UserRole(organization_id=organization_id, user_id=user_id, role_id=role_id))
    await session.flush()


async def create_super_admin(
    db: Database,
    *,
    email: str,
    name: str,
    settings: IdentitySettings,
    now: datetime | None = None,
) -> str:
    """Invites a Platform super admin and returns their set-password link."""
    email = email.strip()
    if await _exists(db, email):
        raise AccountExists(email)
    async with db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        user = User(
            organization_id=PLATFORM_ORGANIZATION_ID, email=email, name=name, status="invited"
        )
        session.add(user)
        await session.flush()
        await _grant(session, PLATFORM_ORGANIZATION_ID, user.id, "super_admin")
        token = await issue_token(
            session,
            organization_id=PLATFORM_ORGANIZATION_ID,
            user_id=user.id,
            purpose="set_password",
            ttl=timedelta(hours=settings.set_password_token_hours),
            now=now or datetime.now(UTC),
        )
    return f"{settings.web_origin.rstrip('/')}/set-password/{token}"


def seed_totp_secret(password: str, email: str) -> bytes:
    """A seeded admin's two-step secret, derived from `HV_SEED_PASSWORD` (D4-1, ADR-0086), so
    `hv totp` and the end-to-end tests can compute the codes without reading the database."""
    message = f"hirevion-dev-totp:{email.strip().lower()}".encode()
    return hmac.new(password.encode(), message, hashlib.sha256).digest()[:SECRET_BYTES]


def seed_totp_code(password: str, email: str, now: datetime) -> str:
    """The seeded admin's current code."""
    return code_at(seed_totp_secret(password, email), step_at(now))


async def _enrol_seeded_admin(
    db: Database, settings: IdentitySettings, email: str, password: str, now: datetime
) -> None:
    async with db.unscoped() as session:
        found = (
            await session.execute(
                text("SELECT user_id, organization_id FROM auth_user_by_email(:email)"),
                {"email": email},
            )
        ).first()
    if found is None:
        return
    sealed = seal_secret(settings, found.user_id, seed_totp_secret(password, email))
    async with db.tenant(found.organization_id) as session:
        await session.execute(
            update(User)
            .where(User.id == found.user_id, User.totp_enabled_at.is_(None))
            .values(totp_secret=sealed, totp_enabled_at=now, totp_last_step=None)
        )


async def seed_identity(
    admin: Database,
    db: Database,
    *,
    password: str,
    environment: str,
    settings: IdentitySettings | None = None,
    second: bool = False,
) -> SeedResult:
    """Creates what's missing of the development organisation and its users, or of the `second`
    one. `admin` (the migration role) creates the organisation, which the application role can't.
    With `settings` (and its `HV_MFA_KEY`), the seeded admins get two-step sign-in, as admins must
    have it (ADR-0086)."""
    if environment == "production":
        raise ProductionRefused
    slug = SEED_SECOND_SLUG if second else SEED_ORGANIZATION_SLUG
    async with admin.unscoped() as session:
        organization_id = await session.scalar(
            select(Organization.id).where(Organization.slug == slug)
        )
        if organization_id is None:
            name = SEED_SECOND_NAME if second else SEED_ORGANIZATION_NAME
            organization = Organization(name=name, slug=slug)
            session.add(organization)
            await session.flush()
            organization_id = organization.id
        await ensure_system_roles(session, organization_id)

    accounts = [
        (organization_id, role, seed_email(role, second=second)) for role in ORGANIZATION_ROLES
    ]
    if not second:
        accounts.append((PLATFORM_ORGANIZATION_ID, "super_admin", SEED_SUPER_ADMIN_EMAIL))
    password_hash = hash_password(password)
    now = datetime.now(UTC)
    created: list[str] = []
    for owner, role, email in accounts:
        if await _exists(db, email):
            continue
        async with db.tenant(owner) as session:
            user = User(
                organization_id=owner,
                email=email,
                name=SEED_NAMES[role],
                status="active",
                password_hash=password_hash,
                email_verified_at=now,
                password_changed_at=now,
                access_scope=default_scope([role]),
            )
            session.add(user)
            await session.flush()
            await _grant(session, owner, user.id, role)
        created.append(email)
    if settings is not None:
        for _, role, email in accounts:
            if role in SEED_MFA_ROLES:
                await _enrol_seeded_admin(db, settings, email, password, now)
    async with db.tenant(organization_id) as session:
        await _seed_structure(session, organization_id, seed_email("recruiter", second=second))
    return SeedResult(organization_id=organization_id, created=created)


async def _seed_structure(
    session: AsyncSession, organization_id: UUID, recruiter_email: str
) -> None:
    """A department and a team holding the seeded recruiter, so the admin pages and the team
    limit have something to show (ADR-0014)."""
    department = await session.scalar(
        select(Department).where(Department.name == SEED_DEPARTMENT)
    ) or Department(organization_id=organization_id, name=SEED_DEPARTMENT)
    session.add(department)
    await session.flush()
    team = await session.scalar(select(Team).where(Team.name == SEED_TEAM)) or Team(
        organization_id=organization_id, name=SEED_TEAM, department_id=department.id
    )
    session.add(team)
    await session.flush()
    recruiter = await session.scalar(select(User.id).where(User.email == recruiter_email))
    if recruiter is not None and await session.get(TeamMember, (team.id, recruiter)) is None:
        session.add(TeamMember(organization_id=organization_id, team_id=team.id, user_id=recruiter))


async def _development_admin(admin: Database, db: Database, environment: str) -> Actor:
    """The development organisation's admin (`seed_identity` first), as an actor."""
    if environment == "production":
        raise ProductionRefused
    async with admin.unscoped() as session:
        organization_id = await session.scalar(
            select(Organization.id).where(Organization.slug == SEED_ORGANIZATION_SLUG)
        )
    if organization_id is None:
        raise LookupError("the development organisation isn't seeded (hv seed-identity)")
    async with db.tenant(organization_id) as session:
        admin_id = await session.scalar(
            select(User.id).where(User.email == seed_email("org_admin"))
        )
    if admin_id is None:
        raise LookupError("the development organisation has no admin (hv seed-identity)")
    return Actor(admin_id, organization_id, frozenset(permissions_for(["org_admin"])))


async def seed_scim_token(admin: Database, db: Database, *, environment: str) -> str:
    """Issues the development organisation's SCIM token (D4-4, ADR-0101) as its admin would,
    replacing the previous one; returns it (only its hash is kept)."""
    actor = await _development_admin(admin, db, environment)
    async with db.tenant(actor.organization_id) as session:
        return (await scim_token.issue_token(session, actor)).key


async def seed_sso(
    admin: Database,
    db: Database,
    *,
    environment: str,
    settings: IdentitySettings,
    oidc: OidcClient,
    issuer: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    metadata_xml: str | None = None,
) -> UUID:
    """Connects the development organisation (`seed_identity` first) to a local provider, as its
    admin would: by OIDC (issuer and client), or by SAML (its metadata). The admins group maps
    to org_admin, the default role is recruiter, and the realm's email domain counts as verified
    (a `.test` domain has no DNS to prove it). Running it again updates the same connection.
    Returns the connection's id."""
    actor = await _development_admin(admin, db, environment)
    organization_id, admin_id = actor.organization_id, actor.user_id
    async with db.tenant(organization_id) as session:
        roles = {key: id_ for key, id_ in (await session.execute(select(Role.key, Role.id))).all()}
        mapping = {
            "default_role_id": roles["recruiter"],
            "role_claim": "groups",
            "role_mapping": {SEED_SSO_ADMIN_GROUP: roles["org_admin"]},
        }
        wanted = (
            ConnectionInput(
                provider="saml",
                name="Keycloak SAML (local)",
                client_id=None,
                client_secret=None,
                metadata_xml=metadata_xml,
                **mapping,  # type: ignore[arg-type]
            )
            if metadata_xml is not None
            else ConnectionInput(
                provider="oidc",
                name="Keycloak (local)",
                client_id=client_id,
                client_secret=client_secret,
                issuer=issuer,
                **mapping,  # type: ignore[arg-type]
            )
        )
        connection = await save_connection(session, actor, wanted, settings=settings, oidc=oidc)
        domain = await session.scalar(
            select(VerifiedDomain).where(VerifiedDomain.domain == SEED_SSO_DOMAIN)
        )
        if domain is None:
            domain = VerifiedDomain(
                organization_id=organization_id,
                domain=SEED_SSO_DOMAIN,
                verification_token=secrets.token_urlsafe(24),
                created_by=admin_id,
            )
            session.add(domain)
        domain.verified_at = domain.verified_at or datetime.now(UTC)
        return connection.id
