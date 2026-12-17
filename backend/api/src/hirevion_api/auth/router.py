"""`/api/v1/auth/*`: sign-in, sessions, passwords and email (SP-02 spec, ADR-0013).

Answers that could reveal whether an account exists are identical: a wrong password and an
unknown email (401 `invalid-credentials`), and `password/forgot` (always 202).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request, Response

from hirevion_api.auth.cookies import clear_session_cookies, set_session_cookies
from hirevion_api.auth.deps import Auth, CurrentSession, OptionalSession
from hirevion_api.auth.schemas import (
    EmailChangeRequest,
    EmailVerifyRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MfaChallengeCodeRequest,
    MfaChallengeRequest,
    MfaCodeRequest,
    MfaLoginRequest,
    MfaSetupResponse,
    MfaStatusResponse,
    PasswordChangeRequest,
    RecoveryCodesResponse,
    SessionItem,
    SessionOrganization,
    SessionResponse,
    SessionSignIn,
    SessionUser,
    StepUpRequest,
    TokenPasswordRequest,
)
from hirevion_api.auth.sso_routes import Sso
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import client_ip
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.identity.service import (
    LoginOk,
    LoginRefused,
    MfaChallenge,
    MfaEnabled,
    MfaRefusal,
    MfaSetup,
    PasswordOutcome,
    SsoRequired,
)
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["auth"])

ManagesAccount = Annotated[Principal, requires("account.manage")]
ManagesAccountSteppedUp = Annotated[Principal, requires("account.manage", step_up=True)]

# Sign-in and token routes refuse requests when Valkey is down (fail closed).
# Per IP it allows for an office behind one address; per email, the lockout does the rest.
LOGIN_BY_IP = RateRule("login-ip", 60, 60, fail_closed=True)
LOGIN_BY_EMAIL = RateRule("login-email", 10, 60, fail_closed=True)
FORGOT_BY_IP = RateRule("forgot-ip", 20, 3600, fail_closed=True)
FORGOT_BY_EMAIL = RateRule("forgot-email", 5, 3600, fail_closed=True)
TOKENS_BY_IP = RateRule("auth-token-ip", 20, 60, fail_closed=True)
# Step-up already needs a session, and wrong passwords count towards the sign-in lockout.
STEP_UP_BY_IP = RateRule("step-up-ip", 30, 60, fail_closed=True)
# Two-step sign-in's codes; wrong ones also count towards the per-email lockout.
MFA_BY_IP = RateRule("mfa-ip", 30, 60, fail_closed=True)

_INVALID_CREDENTIALS = ("invalid-credentials", "Email or password is incorrect")
_INVALID_TOKEN = (
    "invalid-token",
    "This link has expired or was already used",
    "Ask for a new link.",
)


def _email_subject(email: str) -> str:
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:32]


def _where(request: Request) -> dict[str, str | None]:
    return {"ip": client_ip(request), "user_agent": request.headers.get("user-agent")}


def _rejected(outcomes: Sequence[str], field: str) -> ProblemError:
    """422 with each reason on the field it concerns, for the form to show."""
    pointers = {"wrong_current": "#/current_password", "wrong_password": "#/password"}
    errors = [
        {"detail": outcome, "pointer": pointers.get(outcome, f"#/{field}")} for outcome in outcomes
    ]
    return ProblemError(422, "password-rejected", "The password wasn't accepted", errors=errors)


def _locked(refused: LoginRefused) -> ProblemError:
    """429 while the email is locked out, saying how long to wait."""
    retry_after = refused.retry_after or 1
    minutes = math.ceil(retry_after / 60)
    return ProblemError(
        429,
        "rate-limited",
        "Too many attempts",
        f"Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
        headers={"Retry-After": str(retry_after)},
        retry_after=retry_after,
    )


@router.post("/auth/login", status_code=204, dependencies=[Depends(rate_limited(LOGIN_BY_IP))])
async def login(body: LoginRequest, request: Request, response: Response, auth: Auth) -> None:
    """Signs in: sets the session and CSRF cookies."""
    await enforce(request, response, LOGIN_BY_EMAIL, _email_subject(body.email))
    result = await auth.login(body.email, body.password, **_where(request))
    if isinstance(result, LoginRefused):
        if result.retry_after is not None:
            raise _locked(result)
        raise ProblemError(401, *_INVALID_CREDENTIALS)
    if isinstance(result, SsoRequired):
        raise sso_required()
    if isinstance(result, MfaChallenge):
        # No session yet: the second step names this sign-in by `challenge` (ADR-0086).
        if result.enrolment:
            raise ProblemError(
                401,
                "mfa-enrolment-required",
                "Set up two-step verification to continue",
                challenge=result.token,
            )
        raise ProblemError(
            401,
            "mfa-required",
            "Enter the code from your authenticator app",
            challenge=result.token,
        )
    set_session_cookies(response, result.session_token, result.csrf_token)


def _mfa_refused(outcome: MfaRefusal | LoginRefused, *, code_status: int = 401) -> ProblemError:
    if isinstance(outcome, LoginRefused):
        return _locked(outcome)
    match outcome:
        case "invalid_challenge":
            return ProblemError(
                401, "mfa-challenge-invalid", "This sign-in has expired", "Sign in again."
            )
        case "invalid_code":
            return ProblemError(
                code_status, "invalid-code", "That code isn't right", "Check it and try again."
            )
        case "enrolment_required":
            return ProblemError(
                409, "mfa-enrolment-required", "Set up two-step verification to continue"
            )
        case "already_enabled":
            return ProblemError(409, "mfa-already-enabled", "Two-step verification is already on")
        case "not_started":
            return ProblemError(
                409, "mfa-enrolment-not-started", "Start setting up two-step verification first"
            )


def _setup(setup: MfaSetup) -> MfaSetupResponse:
    return MfaSetupResponse(secret=setup.secret, otpauth_uri=setup.otpauth_uri, qr_svg=setup.qr_svg)


@router.post("/auth/login/mfa", status_code=204, dependencies=[Depends(rate_limited(MFA_BY_IP))])
async def login_mfa(
    body: MfaLoginRequest, request: Request, response: Response, auth: Auth
) -> None:
    """The second step of a sign-in: a code or a recovery code. Wrong ones count towards the
    sign-in lockout; each code and recovery code works once."""
    result = await auth.login_mfa(
        body.challenge, code=body.code, recovery_code=body.recovery_code, **_where(request)
    )
    if not isinstance(result, LoginOk):
        raise _mfa_refused(result)
    set_session_cookies(response, result.session_token, result.csrf_token)


@router.post("/auth/login/mfa/enrolment", dependencies=[Depends(rate_limited(MFA_BY_IP))])
async def login_mfa_enrolment(
    body: MfaChallengeRequest, request: Request, auth: Auth
) -> MfaSetupResponse:
    """Starts setting up two-step verification during a sign-in that needs it."""
    result = await auth.login_enrolment(body.challenge, **_where(request))
    if not isinstance(result, MfaSetup):
        raise _mfa_refused(result)
    return _setup(result)


@router.post("/auth/login/mfa/enrolment/confirm", dependencies=[Depends(rate_limited(MFA_BY_IP))])
async def login_mfa_enrolment_confirm(
    body: MfaChallengeCodeRequest, request: Request, response: Response, auth: Auth
) -> RecoveryCodesResponse:
    """Confirms the set-up with its first code and finishes the sign-in; the recovery codes
    are returned this once."""
    result = await auth.login_enrolment_confirm(body.challenge, body.code, **_where(request))
    if not isinstance(result, MfaEnabled):
        raise _mfa_refused(result)
    set_session_cookies(response, result.login.session_token, result.login.csrf_token)
    return RecoveryCodesResponse(recovery_codes=result.recovery_codes)


@router.get("/auth/mfa")
async def get_mfa(auth: Auth, principal: ManagesAccount) -> MfaStatusResponse:
    """The signed-in user's two-step verification."""
    status = await auth.mfa_status(principal.context)
    return MfaStatusResponse(
        enabled=status.enabled,
        enabled_at=status.enabled_at,
        required=status.required,
        recovery_codes_left=status.recovery_codes_left,
    )


@router.post("/auth/mfa/totp")
async def start_mfa(auth: Auth, principal: ManagesAccountSteppedUp) -> MfaSetupResponse:
    """A new secret to set up two-step verification; it applies once confirmed with a code."""
    result = await auth.start_mfa_setup(principal.context)
    if not isinstance(result, MfaSetup):
        raise _mfa_refused(result)
    return _setup(result)


@router.post("/auth/mfa/totp/confirm", dependencies=[Depends(rate_limited(MFA_BY_IP))])
async def confirm_mfa(
    body: MfaCodeRequest,
    request: Request,
    response: Response,
    auth: Auth,
    principal: ManagesAccount,
) -> RecoveryCodesResponse:
    """Turns two-step verification on. Every session ends and this browser gets a new one; the
    recovery codes are returned this once."""
    result = await auth.confirm_mfa_setup(principal.context, body.code, **_where(request))
    if not isinstance(result, MfaEnabled):
        raise _mfa_refused(result, code_status=422)
    set_session_cookies(response, result.login.session_token, result.login.csrf_token)
    return RecoveryCodesResponse(recovery_codes=result.recovery_codes)


@router.delete("/auth/mfa/totp", status_code=204)
async def disable_mfa(request: Request, auth: Auth, principal: ManagesAccountSteppedUp) -> None:
    """Turns two-step verification off; refused while the user must have it."""
    if await auth.disable_mfa(principal.context, **_where(request)) == "required":
        raise ProblemError(
            409,
            "mfa-required",
            "Two-step verification is required",
            "Your organisation requires it for your role.",
        )


@router.post("/auth/mfa/recovery-codes")
async def regenerate_recovery_codes(
    request: Request, auth: Auth, principal: ManagesAccountSteppedUp
) -> RecoveryCodesResponse:
    """Ten new recovery codes; the old ones stop working."""
    codes = await auth.regenerate_recovery_codes(principal.context, **_where(request))
    if codes is None:
        raise ProblemError(409, "mfa-not-enabled", "Two-step verification isn't on")
    return RecoveryCodesResponse(recovery_codes=codes)


@router.post("/auth/logout", status_code=204)
async def logout(
    request: Request, response: Response, auth: Auth, context: OptionalSession
) -> None:
    """Signs out this browser. Answers 204 even without a session, and clears the cookies."""
    if context is not None:
        await auth.logout(context, **_where(request))
    clear_session_cookies(response)


@router.get("/auth/session")
async def get_session(auth: Auth, sso: Sso, context: CurrentSession) -> SessionResponse:
    """Who is signed in, their organisation, roles and permissions (401 when nobody is)."""
    view = await auth.session_view(context)
    return SessionResponse(
        user=SessionUser(id=view.user.id, name=view.user.name, email=view.user.email),
        organization=SessionOrganization(
            id=view.organization.id,
            name=view.organization.name,
            display_name=view.organization.brand.name,
            accent_color=view.organization.brand.accent_color,
            logo_url=view.organization.brand.logo_path,
        )
        if view.organization is not None
        else None,
        roles=view.roles,
        custom_roles=view.custom_roles,
        permissions=view.permissions,
        sign_in=SessionSignIn(
            password=view.has_password and not view.sso_only,
            sso=await sso.has_sso(context),
            passkey=view.has_passkey and not view.sso_only,
            sso_only=view.sso_only,
        ),
    )


@router.get("/auth/sessions")
async def list_sessions(auth: Auth, context: CurrentSession) -> list[SessionItem]:
    """The signed-in user's sessions, most recently active first."""
    return [
        SessionItem(
            id=item.id,
            created_at=item.created_at,
            last_seen_at=item.last_seen_at,
            ip=item.ip,
            user_agent=item.user_agent,
            current=item.current,
        )
        for item in await auth.list_sessions(context)
    ]


@router.delete("/auth/sessions/{session_id}", status_code=204)
async def revoke_session(
    session_id: UUID, request: Request, auth: Auth, context: CurrentSession
) -> None:
    """Signs out one of the user's other sessions."""
    if not await auth.revoke_session(context, session_id, **_where(request)):
        raise ProblemError(404, "not-found", "No such session")


@router.post("/auth/sessions/revoke-others", status_code=204)
async def revoke_other_sessions(request: Request, auth: Auth, context: CurrentSession) -> None:
    """Signs out everywhere except this browser."""
    await auth.revoke_other_sessions(context, **_where(request))


@router.post("/auth/password/change", status_code=204)
async def change_password(
    body: PasswordChangeRequest, request: Request, auth: Auth, context: CurrentSession
) -> None:
    """Changes the password; the user's other sessions end."""
    outcome = await auth.change_password(
        context, body.current_password, body.new_password, **_where(request)
    )
    if outcome:
        raise _rejected(outcome, "new_password")


@router.post("/auth/step-up", status_code=204, dependencies=[Depends(rate_limited(STEP_UP_BY_IP))])
async def step_up(
    body: StepUpRequest, request: Request, auth: Auth, context: CurrentSession
) -> None:
    """Confirms the password before a sensitive change; changes that need it answer 403
    `step-up-required` until then. Wrong passwords count towards the sign-in lockout."""
    outcome = await auth.step_up(context, body.password, **_where(request))
    if isinstance(outcome, LoginRefused):
        raise _locked(outcome)
    if outcome == "sso_required":
        raise sso_required()
    if outcome == "wrong_password":
        raise _rejected([outcome], "password")


@router.post(
    "/auth/password/forgot",
    status_code=202,
    response_class=Response,
    dependencies=[Depends(rate_limited(FORGOT_BY_IP))],
)
async def forgot_password(
    body: ForgotPasswordRequest, request: Request, response: Response, auth: Auth
) -> Response:
    """Emails a reset link if the account exists. The answer is the same either way."""
    await enforce(request, response, FORGOT_BY_EMAIL, _email_subject(body.email))
    await auth.request_reset(body.email, **_where(request))
    return Response(status_code=202, headers=dict(response.headers))


@router.post(
    "/auth/password/reset", status_code=204, dependencies=[Depends(rate_limited(TOKENS_BY_IP))]
)
async def reset_password(body: TokenPasswordRequest, request: Request, auth: Auth) -> None:
    """Sets a new password from an emailed link; every session ends."""
    _raise_for(await auth.reset_password(body.token, body.password, **_where(request)))


@router.post(
    "/auth/password/set", status_code=204, dependencies=[Depends(rate_limited(TOKENS_BY_IP))]
)
async def set_password(body: TokenPasswordRequest, request: Request, auth: Auth) -> None:
    """Sets an invited user's first password, which activates the account."""
    _raise_for(await auth.set_password(body.token, body.password, **_where(request)))


def _raise_for(outcome: Sequence[PasswordOutcome] | None) -> None:
    if not outcome:
        return
    if "invalid_token" in outcome:
        raise ProblemError(400, *_INVALID_TOKEN)
    if "sso_required" in outcome:
        raise sso_required()
    raise _rejected(outcome, "password")


def sso_required() -> ProblemError:
    """The SSO-only mode (D4-5, ADR-0102): a member signs in through the organisation's
    identity provider, not with a password or a passkey."""
    return ProblemError(
        403,
        "sso-required",
        "Your organisation signs in with single sign-on",
        "Use single sign-on with your work email address.",
    )


@router.post("/auth/email/change", status_code=202, response_class=Response)
async def change_email(
    body: EmailChangeRequest, request: Request, auth: Auth, context: CurrentSession
) -> Response:
    """Sends a confirmation link to the new address. An address already in use gets the same
    answer, and nothing is sent."""
    outcome = await auth.request_email_change(
        context, body.new_email, body.password, **_where(request)
    )
    if outcome == "wrong_password":
        raise _rejected(["wrong_password"], "password")
    return Response(status_code=202)


@router.post(
    "/auth/email/verify", status_code=204, dependencies=[Depends(rate_limited(TOKENS_BY_IP))]
)
async def verify_email(body: EmailVerifyRequest, request: Request, auth: Auth) -> None:
    """Confirms a new email address from its emailed link."""
    if not await auth.verify_email(body.token, **_where(request)):
        raise ProblemError(400, *_INVALID_TOKEN)
