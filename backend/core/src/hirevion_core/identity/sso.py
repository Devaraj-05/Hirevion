"""Signing in with an organisation's identity provider (D4-2 SP-19, ADR-0087).

- **Home-realm discovery:** the email's domain finds the organisation that verified it and has
  an enabled connection (`auth_sso_for_domain`, before anyone is signed in).
- **The flow:** the authorization code flow with PKCE. Its state lives in Valkey for a few minutes
  under the SHA-256 of `state` and is taken once (GETDEL). A random value kept in a cookie binds
  it to the browser that started it, so nobody can sign someone else's browser into their own
  account (login CSRF).
- **The account:** first the provider account already linked (connection, `sub`); otherwise the
  email, but only in a domain this organisation verified and only an account of this
  organisation, which is then linked. A generic provider must say the email is verified; an
  Entra connection is pinned to its tenant. Invited accounts become active; disabled ones and
  suspended organisations are refused. With just-in-time provisioning a new account is made, its
  roles mapped from a claim.
- **Two-step sign-in:** an SSO sign-in doesn't ask for Hirevion's code: the organisation's
  provider owns MFA for its people (ADR-0087 on ADR-0086).
- **Step-up:** the provider is asked to sign the person in again (`prompt=login`, `max_age=0`);
  a fresh `auth_time`, the same linked account and the same session mark that session stepped up.

Every outcome in an organisation is audited there; secrets and tokens never are.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid, Unavailable
from hirevion_core.access.scope import default_scope
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.db.session import Database
from hirevion_core.identity.oidc import Expected, OidcClient, OidcError, pkce_pair
from hirevion_core.identity.service import LoginOk
from hirevion_core.identity.sessions import SessionContext, create_session, mark_stepped_up
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import normalise_domain, open_client_secret
from hirevion_core.models import (
    Organization,
    Role,
    SsoConnection,
    SsoIdentity,
    User,
    UserRole,
    VerifiedDomain,
)

CALLBACK_PATH = "/api/v1/auth/sso/callback"
_FLOW_KEY = "sso:flow:"
RefusalReason = Literal["failed", "expired", "cancelled", "no-account", "disabled", "domain"]


@dataclass(frozen=True, slots=True)
class SsoStart:
    """Where to send the browser, and the value its `__Host-hv_sso` cookie must hold."""

    redirect_url: str
    binding: str


@dataclass(frozen=True, slots=True)
class SsoSignedIn:
    login: LoginOk
    next: str


@dataclass(frozen=True, slots=True)
class SsoSteppedUp:
    next: str


@dataclass(frozen=True, slots=True)
class SsoRefused:
    reason: RefusalReason
    next: str
    step_up: bool = False


SsoOutcome = SsoSignedIn | SsoSteppedUp | SsoRefused


class _Refusal(Exception):
    def __init__(self, reason: RefusalReason, why: str) -> None:
        super().__init__(why)
        self.reason = reason
        self.why = why


def safe_next(value: str | None) -> str:
    """A path on this site, or `/`: never another site (no open redirect)."""
    if (
        not value
        or not value.startswith("/")
        or value.startswith("//")
        or "\\" in value
        or len(value) > 512
        or any(ord(c) < 32 or c == "\x7f" for c in value)
    ):
        return "/"
    return value


def callback_uri(settings: IdentitySettings, origin: str | None) -> str:
    """The callback on the origin the sign-in started from, when that is one of ours."""
    chosen = (origin or "").rstrip("/")
    if chosen not in settings.sso_origins:
        chosen = settings.web_origin.rstrip("/")
    return f"{chosen}{CALLBACK_PATH}"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def _email(claims: dict[str, Any], connection: SsoConnection) -> str | None:
    """The email the provider vouches for. A generic provider must mark it verified; Entra,
    pinned to the organisation's tenant, sends `email` or, failing that, `preferred_username`."""
    email = claims.get("email")
    if connection.provider == "entra" and not (isinstance(email, str) and "@" in email):
        email = claims.get("preferred_username")
    if not isinstance(email, str) or email.count("@") != 1 or len(email) > 320:
        return None
    if connection.provider == "oidc" and claims.get("email_verified") is not True:
        return None
    return email.strip().lower()


def _name(claims: dict[str, Any], email: str) -> str:
    for candidate in (
        claims.get("name"),
        " ".join(
            part
            for part in (claims.get("given_name"), claims.get("family_name"))
            if isinstance(part, str)
        ),
    ):
        if isinstance(candidate, str) and candidate.strip():
            return " ".join(candidate.split())[:200]
    return email.split("@", 1)[0][:200]


def _claim_values(claims: dict[str, Any], claim: str | None) -> list[str]:
    if not claim:
        return []
    value = claims.get(claim)
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, str)]
    return []


class SsoService:
    def __init__(
        self,
        db: Database,
        redis: Redis,
        *,
        settings: IdentitySettings,
        oidc: OidcClient,
        audit: AuditService | None = None,
    ) -> None:
        self._db = db
        self._redis = redis
        self._settings = settings
        self._oidc = oidc
        self._audit = audit or AuditService()

    # Starting

    async def start(
        self, email: str, *, origin: str | None, next_path: str | None
    ) -> SsoStart | None:
        """Home-realm discovery: None when the email's domain has no single sign-on."""
        local, at, domain = email.strip().partition("@")
        if not local or not at or "@" in domain or len(email) > 320:
            return None
        try:
            domain = normalise_domain(domain)
        except Invalid:
            return None
        async with self._db.unscoped() as session:
            found = (
                await session.execute(
                    text("SELECT * FROM auth_sso_for_domain(:domain)"), {"domain": domain}
                )
            ).first()
        if found is None:
            return None
        async with self._db.tenant(found.organization_id) as session:
            connection = await session.get_one(SsoConnection, found.connection_id)
        return await self._begin(
            connection,
            origin=origin,
            flow={"kind": "login", "next": safe_next(next_path)},
            login_hint=email.strip(),
        )

    async def start_step_up(
        self, context: SessionContext, *, origin: str | None, next_path: str | None
    ) -> SsoStart | None:
        """None when the user has no linked account on an enabled connection."""
        async with self._db.tenant(context.organization_id) as session:
            row = (
                await session.execute(
                    select(SsoConnection, User.email)
                    .join(SsoIdentity, SsoIdentity.connection_id == SsoConnection.id)
                    .join(User, User.id == SsoIdentity.user_id)
                    .where(SsoIdentity.user_id == context.user_id, SsoConnection.enabled)
                )
            ).first()
        if row is None:
            return None
        connection, email = row
        return await self._begin(
            connection,
            origin=origin,
            flow={
                "kind": "step_up",
                "next": safe_next(next_path),
                "session_id": str(context.session_id),
                "user_id": str(context.user_id),
                "auth_after": int(time.time()),
            },
            login_hint=email,
            prompt="login",
            max_age=0,
        )

    async def has_sso(self, context: SessionContext) -> bool:
        async with self._db.tenant(context.organization_id) as session:
            found = await session.scalar(
                select(SsoIdentity.id)
                .join(SsoConnection, SsoConnection.id == SsoIdentity.connection_id)
                .where(SsoIdentity.user_id == context.user_id, SsoConnection.enabled)
                .limit(1)
            )
        return found is not None

    async def _begin(
        self,
        connection: SsoConnection,
        *,
        origin: str | None,
        flow: dict[str, Any],
        login_hint: str,
        prompt: str | None = None,
        max_age: int | None = None,
    ) -> SsoStart:
        try:
            provider = await self._oidc.provider(connection.issuer)
        except OidcError as error:
            raise Unavailable(
                "sso-provider-unavailable", "Your organisation's sign-in can't be reached"
            ) from error
        state, nonce, binding = (secrets.token_urlsafe(32) for _ in range(3))
        verifier, challenge = pkce_pair()
        redirect_uri = callback_uri(self._settings, origin)
        record = {
            **flow,
            "organization_id": str(connection.organization_id),
            "connection_id": str(connection.id),
            "nonce": nonce,
            "verifier": verifier,
            "redirect_uri": redirect_uri,
            "binding": _digest(binding),
        }
        await self._redis.set(
            _FLOW_KEY + _digest(state),
            json.dumps(record),
            ex=int(self._settings.sso_flow_window.total_seconds()),
        )
        url = self._oidc.authorization_url(
            provider,
            client_id=connection.client_id,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            code_challenge=challenge,
            login_hint=login_hint,
            prompt=prompt,
            max_age=max_age,
        )
        return SsoStart(url, binding)

    # Finishing

    async def finish(
        self,
        *,
        state: str | None,
        code: str | None,
        error: str | None,
        binding: str | None,
        current: SessionContext | None,
        ip: str | None,
        user_agent: str | None,
    ) -> SsoOutcome:
        """The provider sent the browser back: sign in, step up, or say why not."""
        raw = await self._redis.getdel(_FLOW_KEY + _digest(state)) if state else None
        if raw is None:
            return SsoRefused("expired", "/")
        flow: dict[str, Any] = json.loads(raw)
        step_up = flow["kind"] == "step_up"
        next_path = safe_next(flow.get("next"))
        organization_id = UUID(flow["organization_id"])
        try:
            if not binding or not hmac.compare_digest(_digest(binding), flow["binding"]):
                raise _Refusal("failed", "the sign-in was started in another browser")
            if error:
                reason: RefusalReason = "cancelled" if error == "access_denied" else "failed"
                raise _Refusal(reason, f"the provider answered {error[:40]}")
            if not code:
                raise _Refusal("failed", "the provider sent no code")
            connection, claims = await self._claims(flow, code)
            if step_up:
                await self._step_up(flow, connection, claims, current, ip, user_agent)
                return SsoSteppedUp(next_path)
            login = await self._sign_in(connection, claims, ip, user_agent)
            return SsoSignedIn(login, next_path)
        except _Refusal as refusal:
            async with self._db.tenant(organization_id) as session:
                await self._audit.append(
                    session,
                    organization_id,
                    AuditEntry(
                        action="auth.sso.failed",
                        resource_type="sso_connection",
                        resource_id=flow["connection_id"],
                        ip=ip,
                        user_agent=user_agent,
                        details={
                            "reason": refusal.reason,
                            "why": refusal.why,
                            "step_up": step_up,
                        },
                    ),
                )
            return SsoRefused(refusal.reason, next_path, step_up=step_up)

    async def _claims(
        self, flow: dict[str, Any], code: str
    ) -> tuple[SsoConnection, dict[str, Any]]:
        async with self._db.tenant(UUID(flow["organization_id"])) as session:
            connection = await session.get(SsoConnection, UUID(flow["connection_id"]))
            if connection is None or not connection.enabled:
                raise _Refusal("failed", "the connection was removed or turned off")
            session.expunge(connection)
        try:
            provider = await self._oidc.provider(connection.issuer)
            token = await self._oidc.exchange_code(
                provider,
                client_id=connection.client_id,
                client_secret=open_client_secret(
                    self._settings, connection.id, connection.client_secret
                ),
                code=code,
                redirect_uri=flow["redirect_uri"],
                code_verifier=flow["verifier"],
            )
            claims = await self._oidc.verify_id_token(
                provider,
                token,
                Expected(
                    client_id=connection.client_id,
                    nonce=flow["nonce"],
                    tenant_id=connection.tenant_id if connection.provider == "entra" else None,
                    auth_after=flow.get("auth_after"),
                ),
            )
        except OidcError as error:
            raise _Refusal("failed", str(error)) from error
        return connection, claims

    async def _sign_in(
        self,
        connection: SsoConnection,
        claims: dict[str, Any],
        ip: str | None,
        user_agent: str | None,
    ) -> LoginOk:
        organization_id = connection.organization_id
        now = _now()
        async with self._db.tenant(organization_id) as session:
            organization = await session.get_one(Organization, organization_id)
            if organization.status != "active":
                raise _Refusal("disabled", "the organisation is suspended")
            identity = (
                await session.scalars(
                    select(SsoIdentity).where(
                        SsoIdentity.connection_id == connection.id,
                        SsoIdentity.subject == claims["sub"],
                    )
                )
            ).one_or_none()
            if identity is not None:
                user = await session.get_one(User, identity.user_id)
            else:
                user = await self._account(session, connection, claims)
            if user.status == "disabled":
                raise _Refusal("disabled", "the account is deactivated")
            if user.status == "invited":
                user.status = "active"
            if user.email_verified_at is None:
                user.email_verified_at = now
            if identity is None:
                identity = SsoIdentity(
                    organization_id=organization_id,
                    connection_id=connection.id,
                    user_id=user.id,
                    subject=claims["sub"],
                )
                try:
                    async with session.begin_nested():
                        session.add(identity)
                except IntegrityError as error:
                    # The account is linked to another provider account already.
                    raise _Refusal("failed", "the account is linked to someone else") from error
            identity.last_signed_in_at = now
            token, csrf, web_session = await create_session(
                session,
                user_id=user.id,
                organization_id=organization_id,
                ip=ip,
                user_agent=user_agent,
                settings=self._settings,
                now=now,
            )
            await self._audit.append(
                session,
                organization_id,
                AuditEntry(
                    action="auth.login.succeeded",
                    resource_type="user",
                    resource_id=str(user.id),
                    actor_type="user",
                    actor_id=str(user.id),
                    ip=ip,
                    user_agent=user_agent,
                    details={"method": "sso", "connection_id": str(connection.id)},
                ),
            )
            context = SessionContext(
                web_session.id, user.id, organization_id, web_session.csrf_hash
            )
        return LoginOk(token, csrf, context)

    async def _account(
        self, session: AsyncSession, connection: SsoConnection, claims: dict[str, Any]
    ) -> User:
        """The organisation's account for a provider account seen for the first time."""
        email = _email(claims, connection)
        if email is None:
            raise _Refusal("failed", "the provider sent no verified email")
        domain = email.rsplit("@", 1)[1]
        verified = await session.scalar(
            select(VerifiedDomain.id).where(
                VerifiedDomain.domain == domain, VerifiedDomain.verified_at.is_not(None)
            )
        )
        if verified is None:
            raise _Refusal("domain", "the email's domain isn't verified by this organisation")
        found = (
            await session.execute(
                text("SELECT * FROM auth_user_by_email(:email)"), {"email": email}
            )
        ).first()
        if found is not None:
            if found.organization_id != connection.organization_id:
                raise _Refusal("no-account", "the email belongs to another organisation")
            return await session.get_one(User, found.user_id)
        if not connection.jit_enabled:
            raise _Refusal("no-account", "no account, and provisioning is off")
        return await self._provision(session, connection, claims, email)

    async def _provision(
        self,
        session: AsyncSession,
        connection: SsoConnection,
        claims: dict[str, Any],
        email: str,
    ) -> User:
        mapping = connection.role_mapping or {}
        wanted = {
            UUID(str(mapping[value]))
            for value in _claim_values(claims, connection.role_claim)
            if value in mapping
        }
        if not wanted and connection.default_role_id is not None:
            wanted = {connection.default_role_id}
        roles = (
            list((await session.scalars(select(Role).where(Role.id.in_(wanted)))).all())
            if wanted
            else []
        )
        if not roles:
            roles = list((await session.scalars(select(Role).where(Role.key == "recruiter"))).all())
        user = User(
            organization_id=connection.organization_id,
            email=email,
            name=_name(claims, email),
            status="active",
            email_verified_at=_now(),
            access_scope=default_scope([role.key for role in roles]),
        )
        try:
            async with session.begin_nested():
                session.add(user)
        except IntegrityError as error:
            raise _Refusal("failed", "the account was being created at the same time") from error
        session.add_all(
            UserRole(organization_id=connection.organization_id, user_id=user.id, role_id=role.id)
            for role in roles
        )
        await session.flush()
        await self._audit.append(
            session,
            connection.organization_id,
            AuditEntry(
                action="user.provisioned",
                resource_type="user",
                resource_id=str(user.id),
                details={
                    "via": "sso",
                    "connection_id": str(connection.id),
                    "email": email,
                    "role_ids": [str(role.id) for role in roles],
                    "access_scope": user.access_scope,
                },
            ),
        )
        return user

    async def _step_up(
        self,
        flow: dict[str, Any],
        connection: SsoConnection,
        claims: dict[str, Any],
        current: SessionContext | None,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        if current is None or str(current.session_id) != flow["session_id"]:
            raise _Refusal("failed", "the step-up came back to another session")
        async with self._db.tenant(connection.organization_id) as session:
            linked = await session.scalar(
                select(SsoIdentity.user_id).where(
                    SsoIdentity.connection_id == connection.id,
                    SsoIdentity.subject == claims["sub"],
                )
            )
            if linked is None or str(linked) != flow["user_id"]:
                raise _Refusal("failed", "another provider account signed in")
            await mark_stepped_up(session, session_id=current.session_id, now=_now())
            await self._audit.append(
                session,
                connection.organization_id,
                AuditEntry(
                    action="auth.step_up.succeeded",
                    resource_type="user",
                    resource_id=str(linked),
                    actor_type="user",
                    actor_id=str(linked),
                    ip=ip,
                    user_agent=user_agent,
                    details={"method": "sso"},
                ),
            )


__all__ = [
    "CALLBACK_PATH",
    "RefusalReason",
    "SsoOutcome",
    "SsoRefused",
    "SsoService",
    "SsoSignedIn",
    "SsoStart",
    "SsoSteppedUp",
    "callback_uri",
    "safe_next",
]
