"""Passkeys (D4-5 SP-19, ADR-0102): WebAuthn credentials on the recruiter side.

- **Verification** is py_webauthn's (CBOR, COSE, signatures, the counter), never our own.
- **The relying party** is `IdentitySettings.passkey_rp_id`; the accepted origins are the
  recruiter app's own (the CSRF allow-list), given by the caller.
- **Ceremonies:** each challenge (32 random bytes) waits in Valkey for five minutes under a
  random ceremony id and is taken once (GETDEL). Registration and step-up are bound to the
  session that started them.
- **Registration:** discoverable credentials, user verification required, `none` attestation,
  ES256, EdDSA or RS256; the account's passkeys are excluded; at most `MAX_PASSKEYS`.
- **Sign-in without a username:** the credential is found across organisations
  (`auth_passkey_lookup`) and verified with user verification required, so a passkey is two
  factors and Hirevion's TOTP isn't asked. A counter that goes backwards (a copied
  authenticator) is refused and audited. Only then are a disabled account or a suspended
  organisation refused, so nothing is told to someone without the key.
- **The SSO-only mode** (`security.sso_only_applies`) refuses members' passkeys everywhere.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.security import sso_only_applies
from hirevion_core.identity.sessions import SessionContext, create_session, mark_stepped_up
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.models import Passkey, User

RP_NAME = "Hirevion"
CEREMONY_SECONDS = 300
TIMEOUT_MS = 120_000
MAX_PASSKEYS = 10
NAME_MAX = 80
ALGORITHMS = [
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.EDDSA,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]
_KEY = "passkey:ceremony:"
_TRANSPORTS = {transport.value for transport in AuthenticatorTransport}

Kind = Literal["register", "login", "step_up"]
Refusal = Literal[
    "expired", "invalid", "sso_required", "limit", "exists", "name", "none", "not_found"
]


class PasskeyRefused(Exception):
    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason)
        self.reason: Refusal = reason


@dataclass(frozen=True, slots=True)
class Ceremony:
    """What the browser needs: the ceremony's id, to send back, and the WebAuthn options."""

    id: str
    options: dict[str, Any]


@dataclass(frozen=True, slots=True)
class PasskeyView:
    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    synced: bool
    transports: list[str]


@dataclass(frozen=True, slots=True)
class PasskeyLogin:
    session_token: str
    csrf_token: str
    context: SessionContext


def view(row: Passkey) -> PasskeyView:
    return PasskeyView(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        synced=row.device_type == "multi_device",
        transports=list(row.transports),
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _credential_id(credential: Mapping[str, Any]) -> bytes | None:
    raw = credential.get("rawId") or credential.get("id")
    if not isinstance(raw, str):
        return None
    try:
        decoded = base64url_to_bytes(raw)
    except (ValueError, TypeError):
        return None
    return decoded if 16 <= len(decoded) <= 1023 else None


def _transports(credential: Mapping[str, Any]) -> list[str]:
    response = credential.get("response")
    found = response.get("transports") if isinstance(response, Mapping) else None
    if not isinstance(found, list):
        return []
    return sorted({item for item in found if isinstance(item, str) and item in _TRANSPORTS})


def _descriptor(row: Passkey) -> PublicKeyCredentialDescriptor:
    return PublicKeyCredentialDescriptor(
        id=row.credential_id,
        transports=[AuthenticatorTransport(item) for item in row.transports if item in _TRANSPORTS],
    )


def _clean_name(name: str) -> str:
    clean = " ".join(name.split())
    if not 1 <= len(clean) <= NAME_MAX:
        raise PasskeyRefused("name")
    return clean


class PasskeyService:
    def __init__(
        self,
        db: Database,
        redis: Redis,
        settings: IdentitySettings,
        *,
        origins: Sequence[str],
        audit: AuditService | None = None,
    ) -> None:
        self._db = db
        self._redis = redis
        self._settings = settings
        self._rp_id = settings.passkey_rp_id
        self._origins = [origin.rstrip("/") for origin in origins]
        self._audit = audit or AuditService()

    # Ceremonies

    async def _park(self, kind: Kind, challenge: bytes, session_id: UUID | None = None) -> str:
        ceremony = secrets.token_urlsafe(32)
        state = {
            "kind": kind,
            "challenge": bytes_to_base64url(challenge),
            "session": str(session_id) if session_id else None,
        }
        await self._redis.set(
            _KEY + hashlib.sha256(ceremony.encode()).hexdigest(),
            json.dumps(state),
            ex=CEREMONY_SECONDS,
        )
        return ceremony

    async def _take(self, ceremony: str, kind: Kind, session_id: UUID | None = None) -> bytes:
        """The ceremony's challenge, once; refused for another kind or session."""
        raw = await self._redis.getdel(_KEY + hashlib.sha256(ceremony.encode()).hexdigest())
        state = json.loads(raw) if raw else None
        expected = str(session_id) if session_id else None
        if not state or state.get("kind") != kind or state.get("session") != expected:
            raise PasskeyRefused("expired")
        return base64url_to_bytes(state["challenge"])

    async def _record(
        self,
        session: AsyncSession,
        user: User,
        action: str,
        ip: str | None,
        user_agent: str | None,
        details: Mapping[str, object],
    ) -> None:
        await self._audit.append(
            session,
            user.organization_id,
            AuditEntry(
                action=action,
                resource_type="user",
                resource_id=str(user.id),
                actor_type="user",
                actor_id=str(user.id),
                ip=ip,
                user_agent=user_agent,
                details=dict(details),
            ),
        )

    async def _signer(self, session: AsyncSession, context: SessionContext) -> User:
        user = await session.get_one(User, context.user_id)
        if await sso_only_applies(session, user):
            raise PasskeyRefused("sso_required")
        return user

    # Registration (Account, stepped up)

    async def registration_options(self, context: SessionContext) -> Ceremony:
        async with self._db.tenant(context.organization_id) as session:
            user = await self._signer(session, context)
            existing = list(
                (await session.scalars(select(Passkey).where(Passkey.user_id == user.id))).all()
            )
        if len(existing) >= MAX_PASSKEYS:
            raise PasskeyRefused("limit")
        options = generate_registration_options(
            rp_id=self._rp_id,
            rp_name=RP_NAME,
            user_name=user.email,
            user_id=user.id.bytes,
            user_display_name=user.name,
            challenge=secrets.token_bytes(32),
            timeout=TIMEOUT_MS,
            attestation=AttestationConveyancePreference.NONE,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
            exclude_credentials=[_descriptor(row) for row in existing],
            supported_pub_key_algs=ALGORITHMS,
        )
        ceremony = await self._park("register", options.challenge, context.session_id)
        return Ceremony(ceremony, json.loads(options_to_json(options)))

    async def register(
        self,
        context: SessionContext,
        ceremony: str,
        credential: Mapping[str, Any],
        name: str,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> PasskeyView:
        challenge = await self._take(ceremony, "register", context.session_id)
        clean = _clean_name(name)
        try:
            verified = verify_registration_response(
                credential=dict(credential),
                expected_challenge=challenge,
                expected_rp_id=self._rp_id,
                expected_origin=self._origins,
                require_user_verification=True,
                supported_pub_key_algs=ALGORITHMS,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError) as error:
            raise PasskeyRefused("invalid") from error
        async with self._db.tenant(context.organization_id) as session:
            user = await self._signer(session, context)
            count = await session.scalar(
                select(func.count()).select_from(Passkey).where(Passkey.user_id == user.id)
            )
            if (count or 0) >= MAX_PASSKEYS:
                raise PasskeyRefused("limit")
            row = Passkey(
                organization_id=user.organization_id,
                user_id=user.id,
                credential_id=verified.credential_id,
                public_key=verified.credential_public_key,
                sign_count=verified.sign_count,
                transports=_transports(credential),
                aaguid=verified.aaguid,
                name=clean,
                device_type=verified.credential_device_type.value,
                backed_up=verified.credential_backed_up,
            )
            try:
                async with session.begin_nested():
                    session.add(row)
            except IntegrityError as error:
                raise PasskeyRefused("exists") from error
            await session.refresh(row)
            await self._record(
                session,
                user,
                "auth.passkey.added",
                ip,
                user_agent,
                {"passkey_id": str(row.id), "name": clean, "synced": row.backed_up},
            )
            return view(row)

    # Managing them

    async def list(self, context: SessionContext) -> list[PasskeyView]:
        async with self._db.tenant(context.organization_id) as session:
            rows = await session.scalars(
                select(Passkey)
                .where(Passkey.user_id == context.user_id)
                .order_by(Passkey.created_at, Passkey.id)
            )
            return [view(row) for row in rows.all()]

    async def _own(
        self, session: AsyncSession, context: SessionContext, passkey_id: UUID
    ) -> Passkey:
        row = await session.scalar(
            select(Passkey).where(Passkey.id == passkey_id, Passkey.user_id == context.user_id)
        )
        if row is None:
            raise PasskeyRefused("not_found")
        return row

    async def rename(
        self,
        context: SessionContext,
        passkey_id: UUID,
        name: str,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> PasskeyView:
        clean = _clean_name(name)
        async with self._db.tenant(context.organization_id) as session:
            row = await self._own(session, context, passkey_id)
            before, row.name = row.name, clean
            await session.flush()
            user = await session.get_one(User, context.user_id)
            await self._record(
                session,
                user,
                "auth.passkey.renamed",
                ip,
                user_agent,
                {"passkey_id": str(row.id), "before": before, "after": clean},
            )
            return view(row)

    async def remove(
        self,
        context: SessionContext,
        passkey_id: UUID,
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        async with self._db.tenant(context.organization_id) as session:
            row = await self._own(session, context, passkey_id)
            name = row.name
            await session.delete(row)
            await session.flush()
            user = await session.get_one(User, context.user_id)
            await self._record(
                session,
                user,
                "auth.passkey.removed",
                ip,
                user_agent,
                {"passkey_id": str(passkey_id), "name": name},
            )

    # Signing in without a username

    async def login_options(self) -> Ceremony:
        options = generate_authentication_options(
            rp_id=self._rp_id,
            challenge=secrets.token_bytes(32),
            timeout=TIMEOUT_MS,
            allow_credentials=[],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        ceremony = await self._park("login", options.challenge)
        return Ceremony(ceremony, json.loads(options_to_json(options)))

    def _verify(
        self, credential: Mapping[str, Any], challenge: bytes, public_key: bytes, count: int
    ) -> tuple[int, bool]:
        """The new counter and whether the passkey is backed up; raises on anything wrong."""
        verified = verify_authentication_response(
            credential=dict(credential),
            expected_challenge=challenge,
            expected_rp_id=self._rp_id,
            expected_origin=self._origins,
            credential_public_key=public_key,
            credential_current_sign_count=count,
            require_user_verification=True,
        )
        return verified.new_sign_count, verified.credential_backed_up

    async def login(
        self,
        ceremony: str,
        credential: Mapping[str, Any],
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> PasskeyLogin:
        challenge = await self._take(ceremony, "login")
        credential_id = _credential_id(credential)
        if credential_id is None:
            raise PasskeyRefused("invalid")
        async with self._db.tenant(PLATFORM_ORGANIZATION_ID) as session:
            found = (
                (
                    await session.execute(
                        text("SELECT * FROM auth_passkey_lookup(:id)"), {"id": credential_id}
                    )
                )
                .mappings()
                .first()
            )
        if found is None:
            raise PasskeyRefused("invalid")
        response = credential.get("response")
        handle = response.get("userHandle") if isinstance(response, Mapping) else None
        if handle and handle != bytes_to_base64url(UUID(str(found["user_id"])).bytes):
            raise PasskeyRefused("invalid")
        organization_id: UUID = found["organization_id"]
        refusal: Refusal | None = None
        async with self._db.tenant(organization_id) as session:
            user = await session.get_one(User, found["user_id"])
            try:
                count, backed_up = self._verify(
                    credential, challenge, bytes(found["public_key"]), int(found["sign_count"])
                )
            except (WebAuthnException, ValueError, KeyError, TypeError) as error:
                reason = "counter" if "sign count" in str(error) else "invalid"
                await self._record(
                    session,
                    user,
                    "auth.login.failed",
                    ip,
                    user_agent,
                    {"method": "passkey", "passkey_id": str(found["id"]), "reason": reason},
                )
                refusal = "invalid"
            else:
                if found["user_status"] != "active" or found["organization_status"] != "active":
                    refusal = "invalid"
                elif await sso_only_applies(session, user):
                    await self._record(
                        session,
                        user,
                        "auth.login.refused",
                        ip,
                        user_agent,
                        {"method": "passkey", "reason": "sso_required"},
                    )
                    refusal = "sso_required"
                else:
                    now = _now()
                    row = await session.get_one(Passkey, found["id"])
                    row.sign_count, row.backed_up, row.last_used_at = count, backed_up, now
                    token, csrf, web_session = await create_session(
                        session,
                        user_id=user.id,
                        organization_id=organization_id,
                        ip=ip,
                        user_agent=user_agent,
                        settings=self._settings,
                        now=now,
                    )
                    await self._record(
                        session,
                        user,
                        "auth.login.succeeded",
                        ip,
                        user_agent,
                        {"method": "passkey", "passkey_id": str(row.id)},
                    )
                    context = SessionContext(
                        web_session.id, user.id, organization_id, web_session.csrf_hash
                    )
                    return PasskeyLogin(token, csrf, context)
        raise PasskeyRefused(refusal or "invalid")

    # Step-up (a recent confirmation before a sensitive change, ADR-0014)

    async def step_up_options(self, context: SessionContext) -> Ceremony:
        async with self._db.tenant(context.organization_id) as session:
            user = await self._signer(session, context)
            rows = list(
                (await session.scalars(select(Passkey).where(Passkey.user_id == user.id))).all()
            )
        if not rows:
            raise PasskeyRefused("none")
        options = generate_authentication_options(
            rp_id=self._rp_id,
            challenge=secrets.token_bytes(32),
            timeout=TIMEOUT_MS,
            allow_credentials=[_descriptor(row) for row in rows],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        ceremony = await self._park("step_up", options.challenge, context.session_id)
        return Ceremony(ceremony, json.loads(options_to_json(options)))

    async def step_up(
        self,
        context: SessionContext,
        ceremony: str,
        credential: Mapping[str, Any],
        *,
        ip: str | None,
        user_agent: str | None,
    ) -> None:
        challenge = await self._take(ceremony, "step_up", context.session_id)
        credential_id = _credential_id(credential)
        refused = False
        async with self._db.tenant(context.organization_id) as session:
            user = await self._signer(session, context)
            row = (
                await session.scalar(
                    select(Passkey).where(
                        Passkey.credential_id == credential_id,
                        Passkey.user_id == context.user_id,
                    )
                )
                if credential_id is not None
                else None
            )
            try:
                if row is None:
                    raise PasskeyRefused("invalid")
                count, backed_up = self._verify(
                    credential, challenge, row.public_key, row.sign_count
                )
            except (PasskeyRefused, WebAuthnException, ValueError, KeyError, TypeError):
                await self._record(
                    session, user, "auth.step_up.failed", ip, user_agent, {"method": "passkey"}
                )
                refused = True
            else:
                now = _now()
                row.sign_count, row.backed_up, row.last_used_at = count, backed_up, now
                await mark_stepped_up(session, session_id=context.session_id, now=now)
                await self._record(
                    session,
                    user,
                    "auth.step_up.succeeded",
                    ip,
                    user_agent,
                    {"method": "passkey", "passkey_id": str(row.id)},
                )
        if refused:
            raise PasskeyRefused("invalid")
