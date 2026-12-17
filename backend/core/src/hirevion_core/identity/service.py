"""Sign-in, sessions, passwords and email changes (SP-02 spec; ADR-0013).

Answers never reveal whether an account exists: an unknown email gets the same refusal (after
the same argon2id work) as a wrong password, counts towards the same lockout, and a password
reset for it returns normally without sending anything. Every action on a known account is
audited in its organisation's chain.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import Row, delete, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Unavailable
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.branding import DEFAULT_BRAND, Brand, brand
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.grants import load_grants
from hirevion_core.identity.lockout import Lockout
from hirevion_core.identity.mfa import (
    hash_recovery_code,
    mfa_policy,
    mfa_required,
    new_recovery_codes,
    normalise_recovery_code,
    open_secret,
    seal_secret,
)
from hirevion_core.identity.passwords import (
    PasswordPolicy,
    PasswordProblem,
    hash_password_in_thread,
    verify_password_in_thread,
)
from hirevion_core.identity.security import sso_only_applies
from hirevion_core.identity.sessions import (
    SessionContext,
    create_session,
    list_sessions,
    mark_stepped_up,
    revoke_all_sessions,
    revoke_session,
)
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.tokens import (
    TokenPurpose,
    TokenRef,
    claim_token,
    issue_token,
    lookup_token,
)
from hirevion_core.identity.totp import (
    encode_secret,
    generate_secret,
    provisioning_uri,
    qr_svg,
    verify,
)
from hirevion_core.mail.render import MailTemplate
from hirevion_core.mail.sender import queue_mail
from hirevion_core.models import (
    MfaRecoveryCode,
    Organization,
    OrganizationSettings,
    Passkey,
    User,
)

PasswordOutcome = PasswordProblem | Literal["wrong_current", "invalid_token", "sso_required"]
EmailChangeOutcome = Literal["ok", "wrong_password", "unavailable"]
# Why a two-step action was refused (D4-1, ADR-0086).
MfaRefusal = Literal[
    "invalid_challenge", "invalid_code", "enrolment_required", "already_enabled", "not_started"
]
MfaMethod = Literal["totp", "recovery_code"]


@dataclass(frozen=True, slots=True)
class LoginOk:
    session_token: str
    csrf_token: str
    context: SessionContext


@dataclass(frozen=True, slots=True)
class LoginRefused:
    """Wrong email or password, or an account that can't sign in. `retry_after` is set while
    the email is locked out."""

    retry_after: int | None


@dataclass(frozen=True, slots=True)
class SsoRequired:
    """The password was right, but the organisation signs its members in only through its
    identity provider (the SSO-only mode, D4-5, ADR-0102)."""


@dataclass(frozen=True, slots=True)
class MfaChallenge:
    """The password was right and a second step is needed: a code or, with `enrolment`,
    setting two-step sign-in up first. `token` names this sign-in for a few minutes."""

    token: str
    enrolment: bool


@dataclass(frozen=True, slots=True)
class MfaSetup:
    """What an authenticator app needs: the secret (base32), as a URI and as a QR code."""

    secret: str
    otpauth_uri: str
    qr_svg: str


@dataclass(frozen=True, slots=True)
class MfaEnabled:
    """Two-step sign-in is on: the recovery codes (shown this once) and the new session."""

    recovery_codes: list[str]
    login: LoginOk


@dataclass(frozen=True, slots=True)
class MfaStatus:
    enabled: bool
    enabled_at: datetime | None
    required: bool
    recovery_codes_left: int


class _WrongCode(Exception):
    """Raised inside a transaction to undo it (the claimed challenge) when a code is wrong."""


@dataclass(frozen=True, slots=True)
class UserView:
    id: UUID
    name: str
    email: str


@dataclass(frozen=True, slots=True)
class OrganizationView:
    id: UUID
    name: str
    # The organisation's branding (D5-4b, ADR-0060): shown in the recruiter app's shell.
    brand: Brand = DEFAULT_BRAND


@dataclass(frozen=True, slots=True)
class SessionView:
    """ADR-0012's session contract: `organization` is None for the Platform's super admins."""

    user: UserView
    organization: OrganizationView | None
    roles: list[str]
    custom_roles: list[str]
    permissions: list[str]
    # Accounts made by single sign-on have no password (D4-2, ADR-0087).
    has_password: bool = True
    # Passkeys (D4-5, ADR-0102), and the SSO-only mode, which takes passwords and passkeys away
    # from members.
    has_passkey: bool = False
    sso_only: bool = False


@dataclass(frozen=True, slots=True)
class SessionSummary:
    id: UUID
    created_at: datetime
    last_seen_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AuthService:
    def __init__(
        self,
        db: Database,
        redis: Redis,
        *,
        policy: PasswordPolicy,
        settings: IdentitySettings,
        audit: AuditService | None = None,
        lockout: Lockout | None = None,
    ) -> None:
        self._db = db
        self._policy = policy
        self._settings = settings
        self._audit = audit or AuditService()
        self._lockout = lockout or Lockout(redis, settings=settings)

    # Sign-in and sign-out

    async def login(
        self, email: str, password: str, *, ip: str | None, user_agent: str | None
    ) -> LoginOk | LoginRefused | MfaChallenge | SsoRequired:
        """Signs in with a password. When the user has two-step sign-in, or must have it, a
        right password makes no session: it returns a challenge for the second step, and the
        lockout isn't reset until that step passes (ADR-0086)."""
        email = email.strip()
        locked = await self._lockout.retry_after(email)
        if locked is not None:
            # No password check while locked: the answer must not reveal whether it was right.
            return LoginRefused(locked)

        row = await self._find_user(email)
        valid, needs_rehash = await verify_password_in_thread(
            row.password_hash if row else None, password
        )
        if (
            row is None
            or not valid
            or row.status != "active"
            or row.organization_status != "active"
        ):
            wait = await self._lockout.record_failure(email)
            if row is not None:
                async with self._db.tenant(row.organization_id) as session:
                    await self._record(
                        session,
                        row.organization_id,
                        row.user_id,
                        "auth.login.failed",
                        ip,
                        user_agent,
                    )
                    if wait is not None:
                        await self._record(
                            session,
                            row.organization_id,
                            row.user_id,
                            "auth.lockout.started",
                            ip,
                            user_agent,
                        )
            return LoginRefused(wait)

        now = _utcnow()
        async with self._db.tenant(row.organization_id) as session:
            if needs_rehash:
                await session.execute(
                    update(User)
                    .where(User.id == row.user_id)
                    .values(password_hash=await hash_password_in_thread(password))
                )
            user = await session.get_one(User, row.user_id)
            if await sso_only_applies(session, user):
                # Checked after the password, so a wrong one reveals nothing.
                await self._record(
                    session,
                    row.organization_id,
                    row.user_id,
                    "auth.login.refused",
                    ip,
                    user_agent,
                    {"reason": "sso_required"},
                )
                return SsoRequired()
            enabled = user.totp_enabled_at is not None
            if enabled or await self._mfa_required(session, user):
                challenge = await issue_token(
                    session,
                    organization_id=user.organization_id,
                    user_id=user.id,
                    purpose="mfa_challenge",
                    ttl=self._settings.mfa_challenge_window,
                    now=now,
                )
                return MfaChallenge(challenge, enrolment=not enabled)
            login = await self._new_session(session, user, ip, user_agent, now)
            await self._record(
                session, row.organization_id, row.user_id, "auth.login.succeeded", ip, user_agent
            )
        await self._lockout.reset(email)
        return login

    # Two-step sign-in (D4-1 SP-19, ADR-0086)

    async def login_mfa(
        self,
        challenge: str,
        *,
        code: str | None,
        recovery_code: str | None,
        ip: str | None,
        user_agent: str | None,
    ) -> LoginOk | LoginRefused | MfaRefusal:
        """The second step: a code from the authenticator app, or a recovery code. Wrong ones
        count towards the sign-in lockout; a code's step, or a recovery code, works once."""
        now = _utcnow()
        found = await self._challenged(challenge, now)
        if found is None:
            return "invalid_challenge"
        ref, user = found
        locked = await self._lockout.retry_after(user.email)
        if locked is not None:
            return LoginRefused(locked)
        if user.totp_enabled_at is None or user.totp_secret is None:
            return "enrolment_required"
        try:
            async with self._db.tenant(ref.organization_id) as session:
                if await claim_token(session, ref, now=now) is None:
                    return "invalid_challenge"
                method = await self._spend_second_step(session, user, code, recovery_code, now)
                if method is None:
                    raise _WrongCode
                login = await self._new_session(session, user, ip, user_agent, now)
                await self._record(
                    session,
                    user.organization_id,
                    user.id,
                    "auth.login.succeeded",
                    ip,
                    user_agent,
                    {"mfa": method},
                )
                if method == "recovery_code":
                    await self._record(
                        session,
                        user.organization_id,
                        user.id,
                        "auth.mfa.recovery_code_used",
                        ip,
                        user_agent,
                        {"left": await self._codes_left(session, user.id)},
                    )
        except _WrongCode:
            return await self._second_step_failed(user, ip, user_agent)
        await self._lockout.reset(user.email)
        return login

    async def login_enrolment(
        self, challenge: str, *, ip: str | None, user_agent: str | None
    ) -> MfaSetup | LoginRefused | MfaRefusal:
        """Starts setting two-step sign-in up during a sign-in that needs it."""
        found = await self._challenged(challenge, _utcnow())
        if found is None:
            return "invalid_challenge"
        _, user = found
        locked = await self._lockout.retry_after(user.email)
        if locked is not None:
            return LoginRefused(locked)
        if user.totp_enabled_at is not None:
            return "already_enabled"
        return await self._new_setup(user)

    async def login_enrolment_confirm(
        self, challenge: str, code: str, *, ip: str | None, user_agent: str | None
    ) -> MfaEnabled | LoginRefused | MfaRefusal:
        """Confirms the set-up with its first code: two-step sign-in is on, the recovery codes
        are returned once, and the sign-in finishes."""
        now = _utcnow()
        found = await self._challenged(challenge, now)
        if found is None:
            return "invalid_challenge"
        ref, user = found
        locked = await self._lockout.retry_after(user.email)
        if locked is not None:
            return LoginRefused(locked)
        if user.totp_enabled_at is not None:
            return "already_enabled"
        if user.totp_secret is None:
            return "not_started"
        try:
            async with self._db.tenant(ref.organization_id) as session:
                if await claim_token(session, ref, now=now) is None:
                    return "invalid_challenge"
                codes = await self._enable(session, user, code, now)
                await self._record(
                    session, user.organization_id, user.id, "auth.mfa.enabled", ip, user_agent
                )
                login = await self._new_session(session, user, ip, user_agent, now)
                await self._record(
                    session,
                    user.organization_id,
                    user.id,
                    "auth.login.succeeded",
                    ip,
                    user_agent,
                    {"mfa": "totp"},
                )
        except _WrongCode:
            return await self._second_step_failed(user, ip, user_agent)
        await self._lockout.reset(user.email)
        return MfaEnabled(codes, login)

    async def mfa_status(self, context: SessionContext) -> MfaStatus:
        async with self._db.tenant(context.organization_id) as session:
            user = await session.get_one(User, context.user_id)
            return MfaStatus(
                enabled=user.totp_enabled_at is not None,
                enabled_at=user.totp_enabled_at,
                required=await self._mfa_required(session, user),
                recovery_codes_left=await self._codes_left(session, user.id),
            )

    async def start_mfa_setup(self, context: SessionContext) -> MfaSetup | MfaRefusal:
        """A new secret for Account's set-up; it applies once confirmed with a code."""
        user, _ = await self._user_and_organization(context.organization_id, context.user_id)
        if user.totp_enabled_at is not None:
            return "already_enabled"
        return await self._new_setup(user)

    async def confirm_mfa_setup(
        self, context: SessionContext, code: str, *, ip: str | None, user_agent: str | None
    ) -> MfaEnabled | MfaRefusal:
        """Turns two-step sign-in on from Account. Every session ends (they were made without
        it) and this browser gets a new one."""
        user, _ = await self._user_and_organization(context.organization_id, context.user_id)
        if user.totp_enabled_at is not None:
            return "already_enabled"
        if user.totp_secret is None:
            return "not_started"
        now = _utcnow()
        try:
            async with self._db.tenant(context.organization_id) as session:
                codes = await self._enable(session, user, code, now)
                await revoke_all_sessions(session, user_id=user.id, except_session=None, now=now)
                login = await self._new_session(session, user, ip, user_agent, now)
                await self._record(
                    session, user.organization_id, user.id, "auth.mfa.enabled", ip, user_agent
                )
        except _WrongCode:
            async with self._db.tenant(context.organization_id) as session:
                await self._record(
                    session, user.organization_id, user.id, "auth.mfa.failed", ip, user_agent
                )
            return "invalid_code"
        return MfaEnabled(codes, login)

    async def disable_mfa(
        self, context: SessionContext, *, ip: str | None, user_agent: str | None
    ) -> Literal["ok", "required"]:
        """Turns two-step sign-in off, unless the user must have it."""
        async with self._db.tenant(context.organization_id) as session:
            user = await session.get_one(User, context.user_id)
            enabled = user.totp_enabled_at is not None
            if enabled and await self._mfa_required(session, user):
                return "required"
            await session.execute(
                update(User)
                .where(User.id == user.id)
                .values(totp_secret=None, totp_enabled_at=None, totp_last_step=None)
            )
            await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
            if enabled:
                await self._record(
                    session, user.organization_id, user.id, "auth.mfa.disabled", ip, user_agent
                )
        return "ok"

    async def regenerate_recovery_codes(
        self, context: SessionContext, *, ip: str | None, user_agent: str | None
    ) -> list[str] | None:
        """Ten new recovery codes that replace the old ones; None while it isn't on."""
        async with self._db.tenant(context.organization_id) as session:
            user = await session.get_one(User, context.user_id)
            if user.totp_enabled_at is None:
                return None
            codes = await self._replace_codes(session, user, _utcnow())
            await self._record(
                session,
                user.organization_id,
                user.id,
                "auth.mfa.recovery_codes_regenerated",
                ip,
                user_agent,
            )
        return codes

    async def _challenged(self, challenge: str, now: datetime) -> tuple[TokenRef, User] | None:
        """The sign-in a challenge names, while it is unused and unexpired and the account can
        still sign in."""
        ref = await lookup_token(self._db, challenge, "mfa_challenge", now=now)
        if ref is None:
            return None
        async with self._db.tenant(ref.organization_id) as session:
            user = await session.get_one(User, ref.user_id)
            organization = await session.get_one(Organization, ref.organization_id)
        if user.status != "active" or organization.status != "active":
            return None
        return ref, user

    async def _mfa_required(self, session: AsyncSession, user: User) -> bool:
        grants = await load_grants(session, user.id)
        settings = await session.get(OrganizationSettings, user.organization_id)
        return mfa_required(
            organization_id=user.organization_id,
            role_keys=grants.role_keys,
            policy=mfa_policy(settings.security if settings is not None else None),
        )

    async def _new_setup(self, user: User) -> MfaSetup:
        """The pending set-up's secret, or a new one. Starting again (a second tab, a retried
        request) shows the same secret, so the app scanned and the code checked agree; the
        user's row is locked so two first starts can't each keep a different one."""
        async with self._db.tenant(user.organization_id) as session:
            stored = await session.scalar(
                select(User.totp_secret)
                .where(User.id == user.id, User.totp_enabled_at.is_(None))
                .with_for_update()
            )
            secret = self._pending_secret(user.id, stored)
            if secret is None:
                secret = generate_secret()
                await session.execute(
                    update(User)
                    .where(User.id == user.id, User.totp_enabled_at.is_(None))
                    .values(
                        totp_secret=seal_secret(self._settings, user.id, secret),
                        totp_last_step=None,
                    )
                )
        uri = provisioning_uri(secret, account=user.email, issuer=self._settings.mfa_issuer)
        return MfaSetup(encode_secret(secret), uri, qr_svg(uri))

    def _pending_secret(self, user_id: UUID, sealed: bytes | None) -> bytes | None:
        if sealed is None:
            return None
        try:
            return open_secret(self._settings, user_id, sealed)
        except Unavailable:
            # Sealed under an earlier key: start over with a new secret.
            return None

    async def _enable(
        self, session: AsyncSession, user: User, code: str, now: datetime
    ) -> list[str]:
        """Checks the set-up's first code and turns two-step sign-in on; raises `_WrongCode`."""
        if user.totp_secret is None:
            raise _WrongCode
        step = verify(
            open_secret(self._settings, user.id, user.totp_secret), code, now=now, last_step=None
        )
        if step is None:
            raise _WrongCode
        enabled = await session.scalar(
            update(User)
            .where(
                User.id == user.id,
                User.totp_enabled_at.is_(None),
                # The secret the code was checked against, not one a later set-up replaced.
                User.totp_secret == user.totp_secret,
            )
            .values(totp_enabled_at=now, totp_last_step=step)
            .returning(User.id)
        )
        if enabled is None:
            raise _WrongCode
        return await self._replace_codes(session, user, now)

    async def _spend_second_step(
        self,
        session: AsyncSession,
        user: User,
        code: str | None,
        recovery_code: str | None,
        now: datetime,
    ) -> MfaMethod | None:
        """Uses the code (its step, so it can't be replayed) or the recovery code; None if it
        isn't right. Both updates are conditional, so two requests can't spend the same one."""
        if code is not None and user.totp_secret is not None:
            secret = open_secret(self._settings, user.id, user.totp_secret)
            step = verify(secret, code, now=now, last_step=user.totp_last_step)
            if step is None:
                return None
            spent = await session.scalar(
                update(User)
                .where(
                    User.id == user.id,
                    or_(User.totp_last_step.is_(None), User.totp_last_step < step),
                )
                .values(totp_last_step=step)
                .returning(User.id)
            )
            return "totp" if spent is not None else None
        if recovery_code is not None and normalise_recovery_code(recovery_code) is not None:
            used = await session.scalar(
                update(MfaRecoveryCode)
                .where(
                    MfaRecoveryCode.user_id == user.id,
                    MfaRecoveryCode.code_hash == hash_recovery_code(recovery_code),
                    MfaRecoveryCode.used_at.is_(None),
                )
                .values(used_at=now)
                .returning(MfaRecoveryCode.id)
            )
            return "recovery_code" if used is not None else None
        return None

    async def _second_step_failed(
        self, user: User, ip: str | None, user_agent: str | None
    ) -> Literal["invalid_code"] | LoginRefused:
        wait = await self._lockout.record_failure(user.email)
        async with self._db.tenant(user.organization_id) as session:
            await self._record(
                session, user.organization_id, user.id, "auth.mfa.failed", ip, user_agent
            )
            if wait is not None:
                await self._record(
                    session, user.organization_id, user.id, "auth.lockout.started", ip, user_agent
                )
        return "invalid_code" if wait is None else LoginRefused(wait)

    async def _replace_codes(self, session: AsyncSession, user: User, now: datetime) -> list[str]:
        await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
        codes = new_recovery_codes()
        session.add_all(
            MfaRecoveryCode(
                organization_id=user.organization_id,
                user_id=user.id,
                code_hash=hash_recovery_code(code),
                created_at=now,
            )
            for code in codes
        )
        await session.flush()
        return codes

    async def _codes_left(self, session: AsyncSession, user_id: UUID) -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(MfaRecoveryCode)
                .where(MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None))
            )
            or 0
        )

    async def _new_session(
        self,
        session: AsyncSession,
        user: User,
        ip: str | None,
        user_agent: str | None,
        now: datetime,
    ) -> LoginOk:
        token, csrf, web_session = await create_session(
            session,
            user_id=user.id,
            organization_id=user.organization_id,
            ip=ip,
            user_agent=user_agent,
            settings=self._settings,
            now=now,
        )
        context = SessionContext(
            web_session.id, user.id, user.organization_id, web_session.csrf_hash
        )
        return LoginOk(token, csrf, context)

    async def logout(
        self, context: SessionContext, *, ip: str | None, user_agent: str | None
    ) -> None:
        async with self._db.tenant(context.organization_id) as session:
            await revoke_session(
                session, user_id=context.user_id, session_id=context.session_id, now=_utcnow()
            )
            await self._record(
                session, context.organization_id, context.user_id, "auth.logout", ip, user_agent
            )

    # Sessions

    async def session_view(self, context: SessionContext) -> SessionView:
        async with self._db.tenant(context.organization_id) as session:
            user = await session.get_one(User, context.user_id)
            organization = await session.get_one(Organization, context.organization_id)
            grants = await load_grants(session, context.user_id)
            look = await brand(session, organization.id)
            has_passkey = (
                await session.scalar(
                    select(Passkey.id).where(Passkey.user_id == context.user_id).limit(1)
                )
                is not None
            )
            sso_only = await sso_only_applies(session, user)
        return SessionView(
            has_passkey=has_passkey,
            sso_only=sso_only,
            user=UserView(user.id, user.name, user.email),
            organization=None
            if organization.id == PLATFORM_ORGANIZATION_ID
            else OrganizationView(organization.id, organization.name, look),
            roles=grants.role_keys,
            custom_roles=grants.custom_roles,
            permissions=grants.permissions,
            has_password=user.password_hash is not None,
        )

    async def list_sessions(self, context: SessionContext) -> list[SessionSummary]:
        async with self._db.tenant(context.organization_id) as session:
            rows = await list_sessions(
                session, user_id=context.user_id, settings=self._settings, now=_utcnow()
            )
        return [
            SessionSummary(
                id=row.id,
                created_at=row.created_at,
                last_seen_at=row.last_seen_at,
                ip=str(row.ip) if row.ip is not None else None,
                user_agent=row.user_agent,
                current=row.id == context.session_id,
            )
            for row in rows
        ]

    async def revoke_session(
        self,
        context: SessionContext,
        session_id: UUID,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> bool:
        async with self._db.tenant(context.organization_id) as session:
            ended = await revoke_session(
                session, user_id=context.user_id, session_id=session_id, now=_utcnow()
            )
            if ended:
                await self._record(
                    session,
                    context.organization_id,
                    context.user_id,
                    "auth.session.revoked",
                    ip,
                    user_agent,
                    {"session_id": str(session_id)},
                )
        return ended

    async def revoke_other_sessions(
        self, context: SessionContext, *, ip: str | None, user_agent: str | None
    ) -> int:
        async with self._db.tenant(context.organization_id) as session:
            ended = await revoke_all_sessions(
                session,
                user_id=context.user_id,
                except_session=context.session_id,
                now=_utcnow(),
            )
            if ended:
                await self._record(
                    session,
                    context.organization_id,
                    context.user_id,
                    "auth.session.revoked",
                    ip,
                    user_agent,
                    {"count": ended},
                )
        return ended

    # Passwords

    async def change_password(
        self,
        context: SessionContext,
        current: str,
        new: str,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> list[PasswordOutcome] | None:
        user, organization_name = await self._user_and_organization(
            context.organization_id, context.user_id
        )
        if not (await verify_password_in_thread(user.password_hash, current))[0]:
            return ["wrong_current"]
        problems = await self._policy.check(
            new, email=user.email, name=user.name, organization=organization_name
        )
        if problems:
            return list(problems)
        now = _utcnow()
        async with self._db.tenant(context.organization_id) as session:
            await self._set_password(session, user.id, new, now)
            await revoke_all_sessions(
                session, user_id=user.id, except_session=context.session_id, now=now
            )
            await self._record(
                session, context.organization_id, user.id, "auth.password.changed", ip, user_agent
            )
            await self._mail(
                session,
                user,
                "password_changed",
                user.email,
                {"forgot_link": self._link("/forgot-password")},
            )
        return None

    # Step-up

    async def step_up(
        self, context: SessionContext, password: str, *, ip: str | None, user_agent: str | None
    ) -> Literal["ok", "wrong_password", "sso_required"] | LoginRefused:
        """Confirms the password before a sensitive change (ADR-0014). Wrong passwords count
        towards the sign-in lockout, so a stolen session can't be used to guess the password.
        In the SSO-only mode, members confirm through the identity provider instead."""
        user, _ = await self._user_and_organization(context.organization_id, context.user_id)
        async with self._db.tenant(context.organization_id) as session:
            if await sso_only_applies(session, user):
                return "sso_required"
        locked = await self._lockout.retry_after(user.email)
        if locked is not None:
            return LoginRefused(locked)
        if not (await verify_password_in_thread(user.password_hash, password))[0]:
            wait = await self._lockout.record_failure(user.email)
            async with self._db.tenant(context.organization_id) as session:
                await self._record(
                    session, user.organization_id, user.id, "auth.step_up.failed", ip, user_agent
                )
                if wait is not None:
                    await self._record(
                        session,
                        user.organization_id,
                        user.id,
                        "auth.lockout.started",
                        ip,
                        user_agent,
                    )
            return "wrong_password" if wait is None else LoginRefused(wait)

        await self._lockout.reset(user.email)
        async with self._db.tenant(context.organization_id) as session:
            await mark_stepped_up(session, session_id=context.session_id, now=_utcnow())
            await self._record(
                session, user.organization_id, user.id, "auth.step_up.succeeded", ip, user_agent
            )
        return "ok"

    async def request_reset(self, email: str, *, ip: str | None, user_agent: str | None) -> None:
        """Emails a reset link to an active account. Returns the same way when there's none, or
        when the account may sign in only through its organisation's identity provider."""
        row = await self._find_user(email.strip())
        if row is None or row.status != "active" or row.organization_status != "active":
            return
        async with self._db.tenant(row.organization_id) as session:
            user = await session.get_one(User, row.user_id)
            if await sso_only_applies(session, user):
                await self._record(
                    session,
                    row.organization_id,
                    user.id,
                    "auth.password.reset_refused",
                    ip,
                    user_agent,
                    {"reason": "sso_required"},
                )
                return
            minutes = self._settings.reset_token_minutes
            token = await self._issue(session, user, "reset_password", timedelta(minutes=minutes))
            await self._mail(
                session,
                user,
                "reset_password",
                user.email,
                {"link": self._link(f"/reset-password/{token}"), "minutes": str(minutes)},
            )
            await self._record(
                session,
                row.organization_id,
                user.id,
                "auth.password.reset_requested",
                ip,
                user_agent,
            )

    async def reset_password(
        self, token: str, new: str, *, ip: str | None, user_agent: str | None
    ) -> list[PasswordOutcome] | None:
        """Sets a new password from a reset link and ends every session."""
        return await self._password_from_token(token, "reset_password", new, ip, user_agent)

    async def set_password(
        self, token: str, new: str, *, ip: str | None, user_agent: str | None
    ) -> list[PasswordOutcome] | None:
        """An invited user's first password: it activates the account."""
        return await self._password_from_token(token, "set_password", new, ip, user_agent)

    async def _password_from_token(
        self,
        token: str,
        purpose: TokenPurpose,
        new: str,
        ip: str | None,
        user_agent: str | None,
    ) -> list[PasswordOutcome] | None:
        now = _utcnow()
        ref = await lookup_token(self._db, token, purpose, now=now)
        if ref is None:
            return ["invalid_token"]
        user, organization_name = await self._user_and_organization(
            ref.organization_id, ref.user_id
        )
        async with self._db.tenant(ref.organization_id) as session:
            if await sso_only_applies(session, user):
                return ["sso_required"]
        problems = await self._policy.check(
            new, email=user.email, name=user.name, organization=organization_name
        )
        if problems:
            # The link stays usable: it is claimed only when the password is accepted.
            return list(problems)
        async with self._db.tenant(ref.organization_id) as session:
            if await claim_token(session, ref, now=now) is None:
                return ["invalid_token"]
            await self._set_password(session, user.id, new, now)
            values: dict[str, object] = {}
            if user.email_verified_at is None:
                values["email_verified_at"] = now
            if purpose == "set_password" and user.status == "invited":
                values["status"] = "active"
            if values:
                await session.execute(update(User).where(User.id == user.id).values(**values))
            await revoke_all_sessions(session, user_id=user.id, except_session=None, now=now)
            if purpose == "reset_password":
                await self._record(
                    session, ref.organization_id, user.id, "auth.password.reset", ip, user_agent
                )
                await self._mail(
                    session,
                    user,
                    "password_changed",
                    user.email,
                    {"forgot_link": self._link("/forgot-password")},
                )
            else:
                await self._record(
                    session, ref.organization_id, user.id, "auth.account.activated", ip, user_agent
                )
        await self._lockout.reset(user.email)
        return None

    # Email address

    async def request_email_change(
        self,
        context: SessionContext,
        new_email: str,
        password: str,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> EmailChangeOutcome:
        """Sends a confirmation link to the new address and a notice to the old one. An address
        already in use answers `unavailable`, which the API reports exactly like `ok`."""
        new_email = new_email.strip()
        user, _ = await self._user_and_organization(context.organization_id, context.user_id)
        if not (await verify_password_in_thread(user.password_hash, password))[0]:
            return "wrong_password"
        if new_email.casefold() == user.email.casefold():
            return "ok"
        if await self._find_user(new_email) is not None:
            return "unavailable"
        async with self._db.tenant(context.organization_id) as session:
            hours = self._settings.verify_token_hours
            token = await self._issue(
                session, user, "verify_email", timedelta(hours=hours), new_email=new_email
            )
            await self._mail(
                session,
                user,
                "verify_email",
                new_email,
                {"link": self._link(f"/verify-email/{token}"), "hours": str(hours)},
            )
            await self._mail(
                session,
                user,
                "email_change_requested",
                user.email,
                {"new_email": new_email, "forgot_link": self._link("/forgot-password")},
            )
            await self._record(
                session,
                context.organization_id,
                user.id,
                "auth.email.change_requested",
                ip,
                user_agent,
            )
        return "ok"

    async def verify_email(self, token: str, *, ip: str | None, user_agent: str | None) -> bool:
        now = _utcnow()
        ref = await lookup_token(self._db, token, "verify_email", now=now)
        if ref is None or ref.new_email is None:
            return False
        try:
            async with self._db.tenant(ref.organization_id) as session:
                if await claim_token(session, ref, now=now) is None:
                    return False
                await session.execute(
                    update(User)
                    .where(User.id == ref.user_id)
                    .values(email=ref.new_email, email_verified_at=now)
                )
                await self._record(
                    session, ref.organization_id, ref.user_id, "auth.email.verified", ip, user_agent
                )
        except IntegrityError:
            # Someone else took the address since the link was sent.
            return False
        return True

    # Helpers

    async def _find_user(self, email: str) -> Row[Any] | None:
        """The sign-in lookup (`auth_user_by_email`): found without a tenant."""
        async with self._db.unscoped() as session:
            return (
                await session.execute(
                    text("SELECT * FROM auth_user_by_email(:email)"), {"email": email}
                )
            ).first()

    async def _user_and_organization(
        self, organization_id: UUID, user_id: UUID
    ) -> tuple[User, str]:
        async with self._db.tenant(organization_id) as session:
            user = await session.get_one(User, user_id)
            organization = await session.get_one(Organization, organization_id)
            return user, organization.name

    async def _set_password(
        self, session: AsyncSession, user_id: UUID, password: str, now: datetime
    ) -> None:
        await session.execute(
            update(User)
            .where(User.id == user_id)
            .values(password_hash=await hash_password_in_thread(password), password_changed_at=now)
        )

    async def _issue(
        self,
        session: AsyncSession,
        user: User,
        purpose: TokenPurpose,
        ttl: timedelta,
        new_email: str | None = None,
    ) -> str:
        return await issue_token(
            session,
            organization_id=user.organization_id,
            user_id=user.id,
            purpose=purpose,
            ttl=ttl,
            now=_utcnow(),
            new_email=new_email,
        )

    async def _mail(
        self,
        session: AsyncSession,
        user: User,
        template: MailTemplate,
        to: str,
        context: dict[str, str],
    ) -> None:
        await queue_mail(
            session,
            organization_id=user.organization_id,
            template=template,
            to=to,
            locale=user.locale,
            context={"name": user.name, **context},
        )

    def _link(self, path: str) -> str:
        return f"{self._settings.web_origin.rstrip('/')}{path}"

    async def _record(
        self,
        session: AsyncSession,
        organization_id: UUID,
        user_id: UUID,
        action: str,
        ip: str | None,
        user_agent: str | None,
        details: dict[str, object] | None = None,
    ) -> None:
        await self._audit.append(
            session,
            organization_id,
            AuditEntry(
                action=action,
                resource_type="user",
                resource_id=str(user_id),
                actor_type="user",
                actor_id=str(user_id),
                ip=ip,
                user_agent=user_agent,
                details=details or {},
            ),
        )


__all__ = [
    "AuthService",
    "EmailChangeOutcome",
    "LoginOk",
    "LoginRefused",
    "MfaChallenge",
    "MfaEnabled",
    "MfaMethod",
    "MfaRefusal",
    "MfaSetup",
    "MfaStatus",
    "OrganizationView",
    "PasswordOutcome",
    "SessionSummary",
    "SessionView",
    "UserView",
]
