"""Signing in with an organisation's identity provider (D4-2 and D4-3 SP-19, ADR-0087,
ADR-0100), by OpenID Connect or SAML 2.0.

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
- **Step-up:** the provider is asked to sign the person in again (`prompt=login`, `max_age=0`;
  SAML's `ForceAuthn`); a fresh sign-in time, the same linked account and the same session mark
  that session stepped up.
- **SAML:** the AuthnRequest goes by HTTP-Redirect with the state as its RelayState. The answer
  comes back as a cross-site POST, which brings no Lax cookie, so the ACS only parks it (two
  minutes, for a flow under way) and the browser comes back by GET to finish: the binding cookie
  is checked there, then the answer (`saml.validate`), then that its assertion wasn't used
  before. Its NameID is the subject; the email, name and roles come from its attributes.

Every outcome in an organisation is audited there; secrets and tokens never are.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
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
from hirevion_core.identity.oidc import (
    Expected,
    OidcClient,
    OidcError,
    Provider,
    pkce_pair,
    with_userinfo,
)
from hirevion_core.identity.saml import (
    EMAIL_ATTRIBUTES,
    EMAIL_FORMAT,
    FAMILY_NAME_ATTRIBUTES,
    GIVEN_NAME_ATTRIBUTES,
    MAX_RESPONSE_BYTES,
    NAME_ATTRIBUTES,
    SKEW,
    UNSPECIFIED_FORMAT,
    Assertion,
    SamlError,
    authn_request,
    new_request_id,
    redirect_url,
    validate,
)
from hirevion_core.identity.saml import Expected as SamlExpected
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

_log = logging.getLogger(__name__)

CALLBACK_PATH = "/api/v1/auth/sso/callback"
ACS_PATH = "/api/v1/auth/sso/saml/acs"
SAML_FINISH_PATH = "/api/v1/auth/sso/saml/finish"
_FLOW_KEY = "sso:flow:"
_SAML_KEY = "sso:saml:"
_USED_KEY = "sso:saml-used:"
_PARK_SECONDS = 120
# The most a parked answer may be: the largest response, base64'd.
SAML_MAX_ENCODED = MAX_RESPONSE_BYTES * 4 // 3 + 4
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


def _origin(settings: IdentitySettings, origin: str | None) -> str:
    """The origin the sign-in started from, when that is one of ours; else ours."""
    chosen = (origin or "").rstrip("/")
    return chosen if chosen in settings.sso_origins else settings.web_origin.rstrip("/")


def callback_uri(settings: IdentitySettings, origin: str | None) -> str:
    """The OIDC callback on the origin the sign-in started from, when that is one of ours."""
    return f"{_origin(settings, origin)}{CALLBACK_PATH}"


def acs_uri(settings: IdentitySettings, origin: str | None) -> str:
    """The SAML assertion consumer service on the origin the sign-in started from."""
    return f"{_origin(settings, origin)}{ACS_PATH}"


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


def _first(attributes: dict[str, list[str]], names: tuple[str, ...]) -> str | None:
    for name in names:
        for value in attributes.get(name, []):
            if value.strip():
                return value.strip()
    return None


def saml_claims(assertion: Assertion, connection: SsoConnection) -> dict[str, Any]:
    """A verified assertion as the claims an OIDC sign-in would bring: its NameID the subject,
    the email from the configured attribute, else an emailAddress NameID, else the usual
    attributes; the name; and the role attribute's values."""
    attributes = assertion.attributes
    if connection.email_attribute:
        email = _first(attributes, (connection.email_attribute,))
    elif assertion.name_id_format == EMAIL_FORMAT:
        email = assertion.name_id
    else:
        email = _first(attributes, EMAIL_ATTRIBUTES)
        if email is None and assertion.name_id_format == UNSPECIFIED_FORMAT:
            email = assertion.name_id if assertion.name_id.count("@") == 1 else None
    claims: dict[str, Any] = {
        "sub": assertion.name_id,
        "name": _first(attributes, NAME_ATTRIBUTES),
        "given_name": _first(attributes, GIVEN_NAME_ATTRIBUTES),
        "family_name": _first(attributes, FAMILY_NAME_ATTRIBUTES),
    }
    if email is not None:
        claims["email"] = email
    if connection.role_claim:
        claims[connection.role_claim] = list(attributes.get(connection.role_claim, []))
    return claims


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
        if connection.protocol == "saml":
            return await self._begin_saml(connection, origin=origin, flow=flow)
        if connection.client_id is None:
            raise Unavailable(
                "sso-provider-unavailable", "Your organisation's sign-in can't be reached"
            )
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
            "issuer": provider.issuer,
            "names_itself": provider.names_itself,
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
            role_claim=connection.role_claim,
        )
        return SsoStart(url, binding)

    async def _begin_saml(
        self, connection: SsoConnection, *, origin: str | None, flow: dict[str, Any]
    ) -> SsoStart:
        if not connection.sso_url:
            raise Unavailable(
                "sso-provider-unavailable", "Your organisation's sign-in can't be reached"
            )
        state, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        request_id = new_request_id()
        acs = acs_uri(self._settings, origin)
        record = {
            **flow,
            "protocol": "saml",
            "organization_id": str(connection.organization_id),
            "connection_id": str(connection.id),
            "request_id": request_id,
            "acs_url": acs,
            "binding": _digest(binding),
        }
        await self._redis.set(
            _FLOW_KEY + _digest(state),
            json.dumps(record),
            ex=int(self._settings.sso_flow_window.total_seconds()),
        )
        request = authn_request(
            request_id=request_id,
            issued_at=_now(),
            destination=connection.sso_url,
            acs_url=acs,
            sp_entity_id=self._settings.saml_entity_id,
            force_authn=flow["kind"] == "step_up",
        )
        return SsoStart(redirect_url(connection.sso_url, request, state), binding)

    # Finishing

    async def _take(self, state: str | None) -> dict[str, Any] | None:
        """The flow `state` names, once: it is gone after."""
        raw = await self._redis.getdel(_FLOW_KEY + _digest(state)) if state else None
        return None if raw is None else dict(json.loads(raw))

    async def finish(
        self,
        *,
        state: str | None,
        code: str | None,
        error: str | None,
        issuer: str | None = None,
        binding: str | None,
        current: SessionContext | None,
        ip: str | None,
        user_agent: str | None,
    ) -> SsoOutcome:
        """The OpenID provider sent the browser back: sign in, step up, or say why not.
        `issuer` is who the answer says it is from (`iss`, RFC 9207): each organisation brings
        its own provider, and none may pass on another one's answer (a mix-up attack)."""
        flow = await self._take(state)
        if flow is None:
            return SsoRefused("expired", "/")

        async def claims() -> tuple[SsoConnection, dict[str, Any]]:
            if flow.get("protocol", "oidc") != "oidc":
                raise _Refusal("failed", "the sign-in wasn't started with OpenID Connect")
            if issuer is not None and issuer != flow.get("issuer", issuer):
                raise _Refusal("failed", "the answer came from another provider")
            if issuer is None and flow.get("names_itself"):
                raise _Refusal("failed", "the answer doesn't say which provider it is from")
            if error:
                reason: RefusalReason = "cancelled" if error == "access_denied" else "failed"
                raise _Refusal(reason, f"the provider answered {error[:40]}")
            if not code:
                raise _Refusal("failed", "the provider sent no code")
            return await self._claims(flow, code)

        return await self._complete(flow, binding, current, ip, user_agent, claims)

    async def park_saml_response(self, relay_state: str | None, response: str | None) -> bool:
        """The ACS keeps a posted answer for the browser to finish with, two minutes at most,
        and only for a SAML sign-in under way; nothing is checked yet."""
        if not relay_state or not response or len(response) > SAML_MAX_ENCODED:
            return False
        key = _digest(relay_state)
        raw = await self._redis.get(_FLOW_KEY + key)
        if raw is None or json.loads(raw).get("protocol") != "saml":
            return False
        return bool(await self._redis.set(_SAML_KEY + key, response, ex=_PARK_SECONDS, nx=True))

    async def finish_saml(
        self,
        *,
        state: str | None,
        binding: str | None,
        current: SessionContext | None,
        ip: str | None,
        user_agent: str | None,
    ) -> SsoOutcome:
        """The browser came back from the ACS: check the parked answer, then sign in or step up,
        or say why not."""
        flow = await self._take(state)
        parked = await self._redis.getdel(_SAML_KEY + _digest(state)) if state else None
        if flow is None:
            return SsoRefused("expired", "/")

        async def claims() -> tuple[SsoConnection, dict[str, Any]]:
            if flow.get("protocol") != "saml":
                raise _Refusal("failed", "the sign-in wasn't started with SAML")
            if parked is None:
                raise _Refusal("failed", "the provider's answer didn't arrive")
            answer = parked.decode("ascii") if isinstance(parked, bytes) else str(parked)
            return await self._saml_claims(flow, answer)

        return await self._complete(flow, binding, current, ip, user_agent, claims)

    async def _complete(
        self,
        flow: dict[str, Any],
        binding: str | None,
        current: SessionContext | None,
        ip: str | None,
        user_agent: str | None,
        claims_of: Callable[[], Awaitable[tuple[SsoConnection, dict[str, Any]]]],
    ) -> SsoOutcome:
        step_up = flow["kind"] == "step_up"
        next_path = safe_next(flow.get("next"))
        organization_id = UUID(flow["organization_id"])
        try:
            if not binding or not hmac.compare_digest(_digest(binding), flow["binding"]):
                raise _Refusal("failed", "the sign-in was started in another browser")
            connection, claims = await claims_of()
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
        if (
            connection.protocol != "oidc"
            or connection.client_id is None
            or connection.client_secret is None
        ):
            raise _Refusal("failed", "the connection is no longer OpenID Connect")
        try:
            provider = await self._oidc.provider(connection.issuer)
            tokens = await self._oidc.exchange_code(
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
                tokens.id_token,
                Expected(
                    client_id=connection.client_id,
                    nonce=flow["nonce"],
                    tenant_id=connection.tenant_id if connection.provider == "entra" else None,
                    auth_after=flow.get("auth_after"),
                ),
            )
        except OidcError as error:
            raise _Refusal("failed", str(error)) from error
        if flow["kind"] == "login" and tokens.access_token is not None:
            claims = await self._completed(connection, provider, claims, tokens.access_token)
        return connection, claims

    async def _completed(
        self,
        connection: SsoConnection,
        provider: Provider,
        claims: dict[str, Any],
        access_token: str,
    ) -> dict[str, Any]:
        """The claims, with those the ID token leaves out: a provider may keep the email and the
        groups for its UserInfo endpoint (OIDC Core 5.4; Okta does). Only a new account needs
        them, so someone already linked still gets in when that endpoint fails. Entra ID puts
        them in the token, and its UserInfo has nothing more."""
        wanted = ["email", "email_verified"]
        if connection.role_claim:
            wanted.append(connection.role_claim)
        if (
            connection.provider == "entra"
            or provider.userinfo_endpoint is None
            or all(claims.get(name) is not None for name in wanted)
        ):
            return claims
        try:
            found = await self._oidc.userinfo(provider, access_token, subject=claims["sub"])
        except OidcError as error:
            _log.warning("single sign-on: %s", error)
            return claims
        return with_userinfo(claims, found)

    async def _saml_claims(
        self, flow: dict[str, Any], answer: str
    ) -> tuple[SsoConnection, dict[str, Any]]:
        async with self._db.tenant(UUID(flow["organization_id"])) as session:
            connection = await session.get(SsoConnection, UUID(flow["connection_id"]))
            if connection is None or not connection.enabled:
                raise _Refusal("failed", "the connection was removed or turned off")
            session.expunge(connection)
        if connection.protocol != "saml" or not connection.certificates:
            raise _Refusal("failed", "the connection is no longer SAML")
        now = _now()
        after = flow.get("auth_after")
        expected = SamlExpected(
            sp_entity_id=self._settings.saml_entity_id,
            acs_url=str(flow["acs_url"]),
            request_id=str(flow["request_id"]),
            idp_entity_id=connection.issuer,
            certificates=tuple(connection.certificates),
            now=now,
            authn_after=None if after is None else datetime.fromtimestamp(int(after), UTC),
        )
        try:
            assertion = validate(answer, expected)
        except SamlError as error:
            raise _Refusal(error.reason, str(error)) from error
        # An assertion counts once, for as long as it would be accepted.
        lasting = int((assertion.expires_at - now + SKEW).total_seconds())
        first_use = await self._redis.set(
            f"{_USED_KEY}{connection.id}:{_digest(assertion.id)}", "1", ex=max(lasting, 1), nx=True
        )
        if not first_use:
            raise _Refusal("failed", "the assertion was used before")
        return connection, saml_claims(assertion, connection)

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
    "ACS_PATH",
    "CALLBACK_PATH",
    "SAML_FINISH_PATH",
    "SAML_MAX_ENCODED",
    "RefusalReason",
    "SsoOutcome",
    "SsoRefused",
    "SsoService",
    "SsoSignedIn",
    "SsoStart",
    "SsoSteppedUp",
    "acs_uri",
    "callback_uri",
    "safe_next",
    "saml_claims",
]
