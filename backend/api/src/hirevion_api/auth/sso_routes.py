"""`/api/v1/auth/sso/*`: signing in with the organisation's identity provider (D4-2 and D4-3
SP-19, ADR-0087, ADR-0100).

- `POST /auth/sso/start`: home-realm discovery by the email's domain; answers where to send the
  browser, and sets `__Host-hv_sso`, which binds the sign-in to this browser. 404
  `sso-not-configured` when the domain has no single sign-on.
- `GET /auth/sso/callback`: where the provider sends the browser back. It always answers with a
  redirect: to the page the sign-in started from, or to `/login?sso=<reason>` when refused.
- `POST /auth/sso/step-up`: confirms a sensitive change by signing in at the provider again.
- `POST /auth/sso/saml/acs`: a SAML provider's page posts its answer here, cross-site. It is
  parked for the sign-in under way and the browser is sent on, by GET, to
- `GET /auth/sso/saml/finish`: where the binding cookie arrives; the answer is checked there
  and the browser redirected as from the OIDC callback.
- `GET /auth/sso/saml/metadata`: our SAML metadata (entity ID and ACS), for the provider.
"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlencode

from fastapi import Depends, Form, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from hirevion_api.auth.cookies import set_session_cookies
from hirevion_api.auth.deps import CurrentSession, OptionalSession
from hirevion_api.deps import client_ip, get_db, get_redis
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import rate_limited
from hirevion_api.routing import api_router
from hirevion_core.identity.saml import sp_metadata
from hirevion_core.identity.sso import (
    SAML_FINISH_PATH,
    SsoOutcome,
    SsoRefused,
    SsoService,
    SsoSignedIn,
    SsoStart,
    SsoSteppedUp,
)
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["auth"])

# The sign-in binding (ADR-0087): HttpOnly, and sent back on the provider's top-level GET
# redirect (Lax); it lasts as long as the flow does.
SSO_COOKIE = "__Host-hv_sso"
# Discovery answers per domain, so it is limited per IP like sign-in (fail closed).
SSO_BY_IP = RateRule("sso-ip", 30, 60, fail_closed=True)


def sso_service(request: Request) -> SsoService:
    state = request.app.state
    return SsoService(get_db(request), get_redis(request), settings=state.identity, oidc=state.oidc)


Sso = Annotated[SsoService, Depends(sso_service)]


class SsoStartRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    next: str | None = Field(
        default=None, max_length=512, description="The path to return to once signed in."
    )


class SsoStepUpRequest(BaseModel):
    next: str | None = Field(
        default=None, max_length=512, description="The path to return to once confirmed."
    )


class SsoRedirect(BaseModel):
    redirect_url: str = Field(description="The provider's sign-in page; send the browser there.")


def _started(request: Request, response: Response, started: SsoStart) -> SsoRedirect:
    response.set_cookie(
        SSO_COOKIE,
        started.binding,
        max_age=int(request.app.state.identity.sso_flow_window.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return SsoRedirect(redirect_url=started.redirect_url)


@router.post("/auth/sso/start", dependencies=[Depends(rate_limited(SSO_BY_IP))])
async def start_sso(
    body: SsoStartRequest, request: Request, response: Response, sso: Sso
) -> SsoRedirect:
    """Finds the organisation's identity provider from the email's verified domain."""
    started = await sso.start(body.email, origin=request.headers.get("origin"), next_path=body.next)
    if started is None:
        raise ProblemError(
            404,
            "sso-not-configured",
            "Single sign-on isn't set up for this address",
            "Sign in with your password instead.",
        )
    return _started(request, response, started)


@router.post("/auth/sso/step-up", dependencies=[Depends(rate_limited(SSO_BY_IP))])
async def start_sso_step_up(
    body: SsoStepUpRequest,
    request: Request,
    response: Response,
    sso: Sso,
    context: CurrentSession,
) -> SsoRedirect:
    """Confirms a sensitive change by signing in at the provider again (409 `sso-not-linked`
    for someone who doesn't sign in with single sign-on)."""
    started = await sso.start_step_up(
        context, origin=request.headers.get("origin"), next_path=body.next
    )
    if started is None:
        raise ProblemError(409, "sso-not-linked", "You don't sign in with single sign-on")
    return _started(request, response, started)


@router.get(
    "/auth/sso/callback",
    status_code=303,
    response_class=RedirectResponse,
    dependencies=[Depends(rate_limited(SSO_BY_IP))],
)
async def sso_callback(
    request: Request,
    sso: Sso,
    current: OptionalSession,
    code: Annotated[str | None, Query(max_length=4096)] = None,
    state: Annotated[str | None, Query(max_length=512)] = None,
    error: Annotated[str | None, Query(max_length=200)] = None,
    iss: Annotated[str | None, Query(max_length=500)] = None,
) -> RedirectResponse:
    """The provider's redirect back: signs in (or confirms) and sends the browser on."""
    outcome = await sso.finish(
        state=state,
        code=code,
        error=error,
        issuer=iss,
        binding=request.cookies.get(SSO_COOKIE),
        current=current,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return _finished(outcome)


@router.post(
    "/auth/sso/saml/acs",
    status_code=303,
    response_class=RedirectResponse,
    dependencies=[Depends(rate_limited(SSO_BY_IP))],
)
async def saml_acs(
    sso: Sso,
    saml_response: Annotated[str | None, Form(alias="SAMLResponse")] = None,
    relay_state: Annotated[str | None, Form(alias="RelayState", max_length=512)] = None,
) -> RedirectResponse:
    """The SAML provider's POST (HTTP-POST binding): parks the answer for the sign-in under way,
    then sends the browser on to finish it, by GET, where its cookie arrives."""
    parked = await sso.park_saml_response(relay_state, saml_response)
    target = (
        f"{SAML_FINISH_PATH}?{urlencode({'state': relay_state})}"
        if parked and relay_state
        else "/login?sso=expired"
    )
    response = RedirectResponse(target, status_code=303)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get(
    "/auth/sso/saml/finish",
    status_code=303,
    response_class=RedirectResponse,
    dependencies=[Depends(rate_limited(SSO_BY_IP))],
)
async def saml_finish(
    request: Request,
    sso: Sso,
    current: OptionalSession,
    state: Annotated[str | None, Query(max_length=512)] = None,
) -> RedirectResponse:
    """Checks the parked SAML answer in the browser that started the sign-in, then signs in (or
    confirms) and sends the browser on."""
    outcome = await sso.finish_saml(
        state=state,
        binding=request.cookies.get(SSO_COOKIE),
        current=current,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    return _finished(outcome)


@router.get(
    "/auth/sso/saml/metadata",
    response_class=Response,
    responses={200: {"content": {"application/samlmetadata+xml": {}}}},
)
async def saml_metadata(request: Request) -> Response:
    """Our SAML 2.0 metadata: the entity ID and assertion consumer services to give the
    organisation's identity provider."""
    identity = request.app.state.identity
    body = sp_metadata(entity_id=identity.saml_entity_id, acs_urls=identity.saml_acs_urls)
    return Response(
        body,
        media_type="application/samlmetadata+xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


def _finished(outcome: SsoOutcome) -> RedirectResponse:
    if isinstance(outcome, SsoSignedIn):
        response = RedirectResponse(outcome.next, status_code=303)
        set_session_cookies(response, outcome.login.session_token, outcome.login.csrf_token)
    elif isinstance(outcome, SsoSteppedUp):
        response = RedirectResponse(outcome.next, status_code=303)
    else:
        response = RedirectResponse(_refused_target(outcome), status_code=303)
    response.delete_cookie(SSO_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _refused_target(outcome: SsoRefused) -> str:
    if outcome.step_up:
        # Still signed in: back to the page, where the change can be tried again.
        return outcome.next
    query = {"sso": outcome.reason, **({"next": outcome.next} if outcome.next != "/" else {})}
    return f"/login?{urlencode(query)}"


__all__ = ["SSO_COOKIE", "router", "sso_service"]
