"""Passkeys over HTTP (D4-5 SP-19, ADR-0102).

- **Sign-in without a username:** `POST /auth/passkeys/login/options`, then the browser's
  `navigator.credentials.get()`, then `POST /auth/passkeys/login`, which sets the session
  cookies. Public and limited per IP; a passkey that doesn't verify is 401 `passkey-invalid`,
  whatever the reason, and the SSO-only mode is 403 `sso-required`.
- **Account:** list, register (`/registration/options` then `POST /auth/passkeys`, both stepped
  up), rename, and remove (stepped up).
- **Step-up:** `POST /auth/step-up/passkey/options`, then `POST /auth/step-up/passkey`, with one
  of the session user's own passkeys.

A ceremony's options are the WebAuthn JSON (`PublicKeyCredentialCreationOptionsJSON` or
`…RequestOptionsJSON`); its id goes back with the browser's answer, which is the credential's
JSON (`PublicKeyCredential.toJSON()`).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import Depends, Request, Response
from pydantic import BaseModel, Field

from hirevion_api.auth.cookies import set_session_cookies
from hirevion_api.auth.deps import CurrentSession, Passkeys
from hirevion_api.auth.router import (
    LOGIN_BY_IP,
    ManagesAccount,
    ManagesAccountSteppedUp,
    _where,
    sso_required,
)
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import rate_limited
from hirevion_api.routing import api_router
from hirevion_core.identity.passkeys import Ceremony, PasskeyRefused, PasskeyView
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["auth"])

PASSKEY_BY_IP = RateRule("passkey-ip", 30, 60, fail_closed=True)


class CeremonyOut(BaseModel):
    ceremony: str = Field(description="Send it back with the browser's answer.")
    options: dict[str, Any] = Field(description="The WebAuthn options, as JSON.")


class CredentialIn(BaseModel):
    ceremony: str = Field(max_length=200)
    credential: dict[str, Any] = Field(description="The browser's answer, as JSON.")


class NewPasskeyIn(CredentialIn):
    name: str = Field(min_length=1, max_length=200)


class PasskeyName(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class PasskeyOut(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    synced: bool = Field(description="Kept in a password manager or platform account.")
    transports: list[str]


def _ceremony(ceremony: Ceremony) -> CeremonyOut:
    return CeremonyOut(ceremony=ceremony.id, options=ceremony.options)


def _out(view: PasskeyView) -> PasskeyOut:
    return PasskeyOut(
        id=view.id,
        name=view.name,
        created_at=view.created_at,
        last_used_at=view.last_used_at,
        synced=view.synced,
        transports=view.transports,
    )


def _refused(error: PasskeyRefused, *, signing_in: bool = False) -> ProblemError:
    match error.reason:
        case "expired":
            return ProblemError(
                400, "passkey-ceremony-expired", "This passkey request has expired", "Try again."
            )
        case "sso_required":
            return sso_required()
        case "limit":
            return ProblemError(409, "passkey-limit", "Remove a passkey first: 10 at most")
        case "exists":
            return ProblemError(409, "passkey-exists", "This passkey is already registered")
        case "name":
            return ProblemError(
                422, "invalid-name", "Give the passkey a name of 1 to 80 characters"
            )
        case "none":
            return ProblemError(409, "no-passkey", "You have no passkey to confirm with")
        case "not_found":
            return ProblemError(404, "passkey-not-found", "No such passkey")
    return ProblemError(
        401 if signing_in else 400,
        "passkey-invalid",
        "That passkey didn't work",
        "Try again, or sign in another way.",
    )


# Signing in


@router.post("/auth/passkeys/login/options", dependencies=[Depends(rate_limited(LOGIN_BY_IP))])
async def passkey_login_options(passkeys: Passkeys) -> CeremonyOut:
    """A challenge for a passkey sign-in, without a username."""
    return _ceremony(await passkeys.login_options())


@router.post(
    "/auth/passkeys/login", status_code=204, dependencies=[Depends(rate_limited(LOGIN_BY_IP))]
)
async def passkey_login(
    body: CredentialIn, request: Request, response: Response, passkeys: Passkeys
) -> None:
    """Signs in with a passkey: sets the session cookies. No second step: the passkey verified
    the user."""
    try:
        login = await passkeys.login(body.ceremony, body.credential, **_where(request))
    except PasskeyRefused as error:
        raise _refused(error, signing_in=True) from error
    set_session_cookies(response, login.session_token, login.csrf_token)


# Account


@router.get("/auth/passkeys")
async def list_passkeys(passkeys: Passkeys, principal: ManagesAccount) -> list[PasskeyOut]:
    """The signed-in user's passkeys."""
    return [_out(view) for view in await passkeys.list(principal.context)]


@router.post(
    "/auth/passkeys/registration/options",
    dependencies=[Depends(rate_limited(PASSKEY_BY_IP))],
)
async def passkey_registration_options(
    passkeys: Passkeys, principal: ManagesAccountSteppedUp
) -> CeremonyOut:
    """A challenge to register a passkey for the signed-in user."""
    try:
        return _ceremony(await passkeys.registration_options(principal.context))
    except PasskeyRefused as error:
        raise _refused(error) from error


@router.post("/auth/passkeys", status_code=201, dependencies=[Depends(rate_limited(PASSKEY_BY_IP))])
async def add_passkey(
    body: NewPasskeyIn, request: Request, passkeys: Passkeys, principal: ManagesAccountSteppedUp
) -> PasskeyOut:
    """Registers the passkey the browser made for the challenge."""
    try:
        view = await passkeys.register(
            principal.context, body.ceremony, body.credential, body.name, **_where(request)
        )
    except PasskeyRefused as error:
        raise _refused(error) from error
    return _out(view)


@router.patch("/auth/passkeys/{passkey_id}")
async def rename_passkey(
    passkey_id: UUID,
    body: PasskeyName,
    request: Request,
    passkeys: Passkeys,
    principal: ManagesAccount,
) -> PasskeyOut:
    try:
        view = await passkeys.rename(principal.context, passkey_id, body.name, **_where(request))
    except PasskeyRefused as error:
        raise _refused(error) from error
    return _out(view)


@router.delete("/auth/passkeys/{passkey_id}", status_code=204)
async def remove_passkey(
    passkey_id: UUID, request: Request, passkeys: Passkeys, principal: ManagesAccountSteppedUp
) -> None:
    try:
        await passkeys.remove(principal.context, passkey_id, **_where(request))
    except PasskeyRefused as error:
        raise _refused(error) from error


# Step-up


@router.post("/auth/step-up/passkey/options", dependencies=[Depends(rate_limited(PASSKEY_BY_IP))])
async def passkey_step_up_options(passkeys: Passkeys, context: CurrentSession) -> CeremonyOut:
    """A challenge to confirm a sensitive change with one of the user's passkeys."""
    try:
        return _ceremony(await passkeys.step_up_options(context))
    except PasskeyRefused as error:
        raise _refused(error) from error


@router.post(
    "/auth/step-up/passkey", status_code=204, dependencies=[Depends(rate_limited(PASSKEY_BY_IP))]
)
async def passkey_step_up(
    body: CredentialIn, request: Request, passkeys: Passkeys, context: CurrentSession
) -> None:
    """Confirms with a passkey, like `POST /auth/step-up` with the password."""
    try:
        await passkeys.step_up(context, body.ceremony, body.credential, **_where(request))
    except PasskeyRefused as error:
        raise _refused(error) from error


__all__ = ["router"]
