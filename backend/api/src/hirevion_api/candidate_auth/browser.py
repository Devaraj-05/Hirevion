"""`/candidate-auth/browser/*`: signing in to an interview from a browser (ADR-0164).

The same rules as the app's routes, for a client of its own: a sign-in here is a browser's for
good, and it gets a session token only for an interview that may be taken in one. Two things
differ. There is no app version to check, and the refresh token is never in an answer's body: it
goes into a cookie that scripts can't read. `CsrfMiddleware` holds these routes to the candidate
host's origin and the double-submitted token.

Everything after the sign-in uses the ordinary routes, with the same DPoP-bound tokens.
"""

from __future__ import annotations

import secrets
from typing import Annotated, Literal

from fastapi import Cookie, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hirevion_api.candidate_auth.browser_cookies import (
    INTERVIEW_REFRESH_COOKIE,
    clear_interview_cookies,
    set_interview_cookies,
)
from hirevion_api.candidate_auth.deps import Candidate, DeviceProof, Service, refused, where
from hirevion_api.candidate_auth.routes import (
    LOGIN_BY_EMAIL,
    LOGIN_BY_IP,
    OTP_BY_CHALLENGE,
    OTP_BY_IP,
    REFRESH_BY_IP,
    _hashed,
    _profile_parts,
)
from hirevion_api.candidate_auth.schemas import (
    CandidateBody,
    CandidateInterview,
    OrganizationBody,
    OtpRequiredResponse,
    OtpResendBody,
    OtpVerifyBody,
)
from hirevion_api.problems import problem_response
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.candidate_access.service import AppInfo, OtpRequired, Refusal, SignedIn

router = api_router(tags=["candidate-auth"])

RefreshCookie = Annotated[str | None, Cookie(alias=INTERVIEW_REFRESH_COOKIE)]


class BrowserAbout(BaseModel):
    """What the page says of the browser: words for people, which nothing is decided by."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=40, description="For example Firefox 141.")
    os: str = Field(default="", max_length=60, description="For example macOS.")


class BrowserLoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)
    browser: BrowserAbout = Field(default_factory=BrowserAbout)


class BrowserSignedInResponse(BaseModel):
    """The app's answer without a refresh token: that is in the cookie."""

    status: Literal["ok"] = "ok"
    access_token: str
    token_type: Literal["DPoP"] = "DPoP"  # noqa: S105 (the token kind, not a secret)
    expires_in: int
    candidate: CandidateBody
    organization: OrganizationBody
    interviews: list[CandidateInterview]


class BrowserRefreshedResponse(BaseModel):
    access_token: str
    token_type: Literal["DPoP"] = "DPoP"  # noqa: S105 (the token kind, not a secret)
    expires_in: int


def _signed_in(response: Response, result: SignedIn) -> BrowserSignedInResponse:
    set_interview_cookies(
        response,
        result.refresh_token,
        secrets.token_urlsafe(32),
        seconds=result.refresh_expires_in,
    )
    return BrowserSignedInResponse(
        access_token=result.access_token,
        expires_in=result.expires_in,
        **_profile_parts(result),  # type: ignore[arg-type]
    )


@router.post(
    "/candidate-auth/browser/login",
    dependencies=[Depends(rate_limited(LOGIN_BY_IP))],
    responses={200: {"model": BrowserSignedInResponse | OtpRequiredResponse}},
)
async def browser_login(
    body: BrowserLoginBody, request: Request, response: Response, proof: DeviceProof, auth: Service
) -> BrowserSignedInResponse | OtpRequiredResponse:
    """Signs in from a browser. Refused (`browser-not-allowed`) when none of the candidate's
    interviews may be taken in one."""
    await enforce(request, response, LOGIN_BY_EMAIL, _hashed(body.email))
    name = body.browser.name.strip() or "Browser"
    app = AppInfo(version=name, os=body.browser.os.strip(), client="browser")
    try:
        result = await auth.login(body.email, body.password, app, name, proof, **where(request))
    except Refusal as refusal:
        raise refused(refusal) from refusal
    if isinstance(result, OtpRequired):
        return OtpRequiredResponse(
            challenge_id=result.challenge_id, sent_to=result.sent_to, expires_in=result.expires_in
        )
    return _signed_in(response, result)


@router.post("/candidate-auth/browser/otp/verify", dependencies=[Depends(rate_limited(OTP_BY_IP))])
async def verify_browser_code(
    body: OtpVerifyBody, request: Request, response: Response, proof: DeviceProof, auth: Service
) -> BrowserSignedInResponse:
    """Confirms a new browser with the emailed code, and signs in."""
    await enforce(request, response, OTP_BY_CHALLENGE, str(body.challenge_id))
    try:
        result = await auth.verify_code(
            body.challenge_id, body.code, proof, client="browser", **where(request)
        )
    except Refusal as refusal:
        raise refused(refusal) from refusal
    return _signed_in(response, result)


@router.post(
    "/candidate-auth/browser/otp/resend",
    status_code=202,
    dependencies=[Depends(rate_limited(OTP_BY_IP))],
)
async def resend_browser_code(
    body: OtpResendBody, request: Request, proof: DeviceProof, auth: Service
) -> None:
    """Emails a new code, at most once a minute."""
    try:
        await auth.resend_code(body.challenge_id, proof, **where(request))
    except Refusal as refusal:
        raise refused(refusal) from refusal


@router.post(
    "/candidate-auth/browser/refresh",
    response_model=BrowserRefreshedResponse,
    dependencies=[Depends(rate_limited(REFRESH_BY_IP))],
)
async def refresh_browser_token(
    request: Request,
    response: Response,
    proof: DeviceProof,
    auth: Service,
    refresh_token: RefreshCookie = None,
) -> BrowserRefreshedResponse | Response:
    """A new access token, and the next refresh token in the cookie. A refresh token that is no
    good any more is taken away with the refusal."""
    try:
        if not refresh_token:
            raise Refusal(401, "refresh-invalid", "Sign in again")
        result = await auth.refresh(refresh_token, proof, client="browser", **where(request))
    except Refusal as refusal:
        gone = problem_response(
            refusal.status,
            refusal.code,
            refusal.title,
            instance=request.url.path,
            headers=refusal.headers,
            **refusal.extra,
        )
        if refusal.code.startswith("refresh-"):
            clear_interview_cookies(gone)
        return gone
    set_interview_cookies(
        response,
        result.refresh_token,
        secrets.token_urlsafe(32),
        seconds=result.refresh_expires_in,
    )
    return BrowserRefreshedResponse(access_token=result.access_token, expires_in=result.expires_in)


@router.post("/candidate-auth/browser/logout", status_code=204)
async def browser_logout(
    request: Request, response: Response, principal: Candidate, auth: Service
) -> None:
    """Signs this browser out: its refresh family is revoked and its cookies go."""
    await auth.logout(principal.claims, **where(request))
    clear_interview_cookies(response)
