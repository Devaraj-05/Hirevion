"""Who may call what (PRD §81, master plan §9; ADR-0014).

Every route under /api/v1 either declares the permissions it needs with `requires(...)` or is
listed in `UNGUARDED` with a reason. The authorisation-matrix test holds both rules: it fails for
a route that is neither, and calls every guarded route as every system role.

A guard checks the permission first, then, for sensitive changes, that the session confirmed its
password recently (step-up). Permissions are read from the database on every request, so a change
to someone's roles applies at once.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

from hirevion_api.auth.deps import CurrentSession
from hirevion_api.deps import client_ip, get_db
from hirevion_api.problems import ProblemError
from hirevion_api.routing import API_PREFIX
from hirevion_core.access.actor import Actor
from hirevion_core.identity.grants import load_grants
from hirevion_core.identity.permissions import PERMISSIONS
from hirevion_core.identity.sessions import SessionContext, is_stepped_up
from hirevion_core.identity.settings import IdentitySettings

# Routes that need no permission: "public" ones need no session at all, and "self" ones act only
# on the signed-in user's own account. The desktop app's routes take no recruiter session at all:
# "device" ones need a DPoP proof of the device key (ADR-0021), "candidate" ones a candidate's
# DPoP-bound access token, "interview" ones an interview-session token for the path's interview.
# "webhook" ones are called by another service and verify its signature over the body.
# "portal" ones need a candidate's portal session (its own cookie, ADR-0022) and act only on
# that candidate's own account, interviews and requests.
# Everything else must use `requires(...)`.
UNGUARDED: dict[str, str] = {
    "GET /api/v1/health/live": "public",
    "GET /api/v1/health/ready": "public",
    "GET /api/v1/time": "public",
    # The public API (ADR-0063): an organisation API key with a scope, not a session.
    "GET /api/v1/public/jobs": "api-key",
    "GET /api/v1/public/jobs/{job_id}/applications": "api-key",
    "GET /api/v1/public/interviews": "api-key",
    "GET /api/v1/public/interviews/{interview_id}/result": "api-key",
    # SCIM provisioning (ADR-0101): the organisation's SCIM token, not a session.
    **{
        f"{method} /api/v1/scim/v2{path}": "scim-token"
        for method, path in (
            ("GET", "/ServiceProviderConfig"),
            ("GET", "/ResourceTypes"),
            ("GET", "/ResourceTypes/{name}"),
            ("GET", "/Schemas"),
            ("GET", "/Schemas/{urn}"),
            ("POST", "/.search"),
            *(
                (method, f"/{kind}{item}")
                for kind, id_ in (("Users", "{user_id}"), ("Groups", "{group_id}"))
                for method, item in (
                    ("GET", ""),
                    ("POST", ""),
                    ("POST", "/.search"),
                    ("GET", f"/{id_}"),
                    ("PUT", f"/{id_}"),
                    ("PATCH", f"/{id_}"),
                    ("DELETE", f"/{id_}"),
                )
            ),
            *((method, "/{rest:path}") for method in ("DELETE", "GET", "PATCH", "POST", "PUT")),
        )
    },
    # A logo by its hash, for emails and candidate pages (ADR-0060): only an active
    # organisation's current logo, content-addressed.
    "GET /api/v1/branding/logos/{sha256}": "public",
    "POST /api/v1/auth/login": "public",
    "POST /api/v1/auth/login/mfa": "public",
    "POST /api/v1/auth/login/mfa/enrolment": "public",
    "POST /api/v1/auth/login/mfa/enrolment/confirm": "public",
    # Single sign-on (ADR-0087): discovery and the provider's redirect back come before any
    # session; the step-up start needs the session it confirms.
    "POST /api/v1/auth/sso/start": "public",
    "GET /api/v1/auth/sso/callback": "public",
    "POST /api/v1/auth/sso/step-up": "self",
    # SAML (ADR-0100): the provider's POST, the browser's finish and our metadata come before
    # any session; the finish checks the cookie that binds the sign-in to the browser.
    "POST /api/v1/auth/sso/saml/acs": "public",
    "GET /api/v1/auth/sso/saml/finish": "public",
    "GET /api/v1/auth/sso/saml/metadata": "public",
    "POST /api/v1/auth/password/forgot": "public",
    "POST /api/v1/auth/password/reset": "public",
    "POST /api/v1/auth/password/set": "public",
    "POST /api/v1/auth/email/verify": "public",
    "POST /api/v1/auth/logout": "self",
    "GET /api/v1/auth/session": "self",
    "GET /api/v1/auth/sessions": "self",
    "DELETE /api/v1/auth/sessions/{session_id}": "self",
    "POST /api/v1/auth/sessions/revoke-others": "self",
    "POST /api/v1/auth/password/change": "self",
    "POST /api/v1/auth/step-up": "self",
    # Passkeys (ADR-0102): signing in without a username, and a step-up with your own.
    "POST /api/v1/auth/passkeys/login/options": "public",
    "POST /api/v1/auth/passkeys/login": "public",
    "POST /api/v1/auth/step-up/passkey/options": "self",
    "POST /api/v1/auth/step-up/passkey": "self",
    "POST /api/v1/auth/email/change": "self",
    "POST /api/v1/candidate-auth/login": "device",
    "POST /api/v1/candidate-auth/otp/verify": "device",
    "POST /api/v1/candidate-auth/otp/resend": "device",
    "POST /api/v1/candidate-auth/refresh": "device",
    "POST /api/v1/candidate-auth/logout": "candidate",
    # The same from a browser (ADR-0164): the device key's proof, the candidate host's origin.
    "POST /api/v1/candidate-auth/browser/login": "device",
    "POST /api/v1/candidate-auth/browser/otp/verify": "device",
    "POST /api/v1/candidate-auth/browser/otp/resend": "device",
    "POST /api/v1/candidate-auth/browser/refresh": "device",
    "POST /api/v1/candidate-auth/browser/logout": "candidate",
    "GET /api/v1/candidate-auth/me": "candidate",
    "POST /api/v1/candidate-auth/interviews/{interview_id}/session-token": "candidate",
    "GET /api/v1/interviews/{interview_id}/briefing": "interview",
    "PUT /api/v1/interviews/{interview_id}/briefing/language": "interview",
    "POST /api/v1/interviews/{interview_id}/system-checks": "interview",
    "POST /api/v1/interviews/{interview_id}/network-check/upload": "interview",
    "POST /api/v1/interviews/{interview_id}/network-check/room": "interview",
    "POST /api/v1/interviews/{interview_id}/app-check/challenge": "interview",
    "POST /api/v1/interviews/{interview_id}/app-check": "interview",
    "POST /api/v1/interviews/{interview_id}/help": "interview",
    "GET /api/v1/interviews/{interview_id}/help": "interview",
    "POST /api/v1/interviews/{interview_id}/help/messages": "interview",
    "POST /api/v1/interviews/{interview_id}/help/close": "interview",
    "POST /api/v1/interviews/{interview_id}/help/continue": "interview",
    "POST /api/v1/interviews/{interview_id}/problem-reports": "interview",
    "POST /api/v1/interviews/{interview_id}/consents": "interview",
    "POST /api/v1/interviews/{interview_id}/identity-photos": "interview",
    "POST /api/v1/interviews/{interview_id}/identity-other-way": "interview",
    "POST /api/v1/interviews/{interview_id}/accommodations": "interview",
    "POST /api/v1/interviews/{interview_id}/start": "interview",
    "GET /api/v1/interviews/{interview_id}/session": "interview",
    "POST /api/v1/interviews/{interview_id}/workspace": "interview",
    "POST /api/v1/interviews/{interview_id}/complete": "interview",
    "GET /api/v1/interviews/{interview_id}/coding": "interview",
    "POST /api/v1/interviews/{interview_id}/coding/runs": "interview",
    "POST /api/v1/interviews/{interview_id}/coding/submissions": "interview",
    "POST /api/v1/interviews/{interview_id}/coding/telemetry": "interview",
    "POST /api/v1/recordings/segments": "interview",
    "POST /api/v1/recordings/segments/{segment_id}/ack": "interview",
    "GET /api/v1/recordings/interviews/{interview_id}/segments": "interview",
    "POST /api/v1/proctoring/session": "interview",
    "POST /api/v1/proctoring/events": "interview",
    "POST /api/v1/proctoring/heartbeat": "interview",
    "POST /api/v1/proctoring/evidence-uploads": "interview",
    "POST /api/v1/livekit/webhook": "webhook",
    # The alerting's heartbeat (ADR-0139), believed for the token Grafana shares with us.
    "POST /api/v1/alerts/heartbeat": "webhook",
    # Reports about emails (ADR-0121): each is believed for its signature.
    "POST /api/v1/mail/events/sendgrid": "webhook",
    "POST /api/v1/mail/events/ses": "webhook",
    "POST /api/v1/mail/events/bounce-message": "webhook",
    # Reports about texts (ADR-0153), signed with a key of the organisation in the address.
    "POST /api/v1/texts/events/{provider}/{organization_id}": "webhook",
    "GET /api/v1/texts/events/meta/{organization_id}": "webhook",
    # The signed link in each message, which works without signing in.
    "GET /api/v1/mail/preferences/{token}": "public",
    "POST /api/v1/mail/preferences/{token}/stop": "public",
    "POST /api/v1/mail/preferences/{token}/resume": "public",
    # An organisation's careers page (ADR-0151): only what it chose to show, a form that answers
    # everyone the same, and the link in the email that form sends.
    "GET /api/v1/careers/{slug}": "public",
    "GET /api/v1/careers/{slug}/sitemap": "public",
    "GET /api/v1/careers/{slug}/jobs/{job_id}": "public",
    "POST /api/v1/careers/{slug}/jobs/{job_id}/applications": "public",
    "GET /api/v1/careers/confirmations/{token}": "public",
    "POST /api/v1/careers/confirmations/{token}": "public",
    "GET /api/v1/desktop/releases/check": "public",
    "GET /api/v1/desktop/update-manifest/{target}/{arch}/{current_version}": "public",
    "POST /api/v1/portal/auth/login": "public",
    "POST /api/v1/portal/auth/link": "public",
    "POST /api/v1/portal/auth/password/set": "public",
    "POST /api/v1/portal/auth/password/forgot": "public",
    "POST /api/v1/portal/auth/password/reset": "public",
    "GET /api/v1/portal/notices": "public",
    "GET /api/v1/portal/policies/{key}": "public",
    "GET /api/v1/portal/downloads": "public",
    "POST /api/v1/portal/auth/logout": "portal",
    "GET /api/v1/portal/auth/session": "portal",
    "GET /api/v1/portal/interviews": "portal",
    "GET /api/v1/portal/applications": "portal",
    "GET /api/v1/portal/interviews/{interview_id}/times": "portal",
    "POST /api/v1/portal/interviews/{interview_id}/times": "portal",
    "DELETE /api/v1/portal/interviews/{interview_id}/times": "portal",
    "POST /api/v1/portal/interviews/{interview_id}/times/none": "portal",
    "GET /api/v1/portal/interviews/{interview_id}/calendar.ics": "portal",
    "GET /api/v1/portal/requests": "portal",
    "GET /api/v1/portal/consent": "portal",
    "GET /api/v1/portal/updates": "portal",
    "POST /api/v1/portal/updates/seen": "portal",
    "GET /api/v1/portal/text-messages": "portal",
    "POST /api/v1/portal/text-messages/{channel}": "portal",
    "POST /api/v1/portal/text-messages/{channel}/confirm": "portal",
    "DELETE /api/v1/portal/text-messages/{channel}": "portal",
    "POST /api/v1/portal/consent/{interview_id}/withdraw": "portal",
    # Being kept for future jobs (ADR-0144), and the protected details only they can read
    # (ADR-0143).
    "GET /api/v1/portal/future-jobs": "portal",
    "PUT /api/v1/portal/future-jobs": "portal",
    "DELETE /api/v1/portal/future-jobs": "portal",
    "POST /api/v1/portal/future-jobs/invitations/{invitation_id}/reply": "portal",
    "GET /api/v1/portal/protected-details": "portal",
    "PUT /api/v1/portal/protected-details": "portal",
    "DELETE /api/v1/portal/protected-details": "portal",
    "GET /api/v1/portal/report": "portal",
    "GET /api/v1/portal/report/{interview_id}/pdf": "portal",
    "POST /api/v1/portal/requests": "portal",
    "POST /api/v1/third-eye/pairings": "interview",
    "GET /api/v1/third-eye/pairings/{pairing_id}": "interview",
    "POST /api/v1/third-eye/pairings/{pairing_id}/revoke": "interview",
    "POST /api/v1/third-eye/pairings/{pairing_id}/preview": "interview",
    "POST /api/v1/third-eye/pairings/{pairing_id}/placement": "interview",
    "POST /api/v1/third-eye/redeem": "public",
    "POST /api/v1/third-eye/rejoin": "public",
}


@dataclass(frozen=True, slots=True)
class Principal:
    """The signed-in user, with what they may do."""

    context: SessionContext
    permissions: frozenset[str]
    role_keys: frozenset[str]

    @property
    def user_id(self) -> UUID:
        return self.context.user_id

    @property
    def organization_id(self) -> UUID:
        return self.context.organization_id

    @property
    def reviewer_only(self) -> UUID | None:
        """Interviews are scoped to this user's own reviews unless they may view candidates:
        None means every interview in scope, else only those this user reviews."""
        return None if "candidates.view" in self.permissions else self.user_id

    def actor(self, request: Request) -> Actor:
        """The principal as the access domain's acting user, with where the request came from."""
        return Actor(
            self.user_id,
            self.organization_id,
            self.permissions,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )


async def current_principal(request: Request, context: CurrentSession) -> Principal:
    """The session's principal; FastAPI resolves it once per request."""
    async with get_db(request).tenant(context.organization_id) as session:
        grants = await load_grants(session, context.user_id)
    return Principal(context, frozenset(grants.permissions), frozenset(grants.role_keys))


class Requires:
    """A route guard: the principal needs any one of `permissions` and, with `step_up`, a
    password confirmed within `HV_STEP_UP_MINUTES`."""

    def __init__(self, *permissions: str, step_up: bool = False) -> None:
        if not permissions:
            raise ValueError("a guard needs at least one permission")
        unknown = [p for p in permissions if p not in PERMISSIONS]
        if unknown:
            raise ValueError(f"unknown permissions: {', '.join(unknown)}")
        self.permissions = permissions
        self.step_up = step_up

    async def __call__(
        self, request: Request, principal: Annotated[Principal, Depends(current_principal)]
    ) -> Principal:
        if not any(p in principal.permissions for p in self.permissions):
            raise ProblemError(403, "forbidden", "You don't have permission to do this")
        if self.step_up:
            settings: IdentitySettings = request.app.state.identity
            if not is_stepped_up(principal.context, settings, datetime.now(UTC)):
                raise ProblemError(
                    403,
                    "step-up-required",
                    "Confirm your password to continue",
                    "Confirm your password, then try again.",
                    max_age_seconds=int(settings.step_up_window.total_seconds()),
                )
        return principal

    def __repr__(self) -> str:
        step_up = ", step_up=True" if self.step_up else ""
        return f"Requires({', '.join(map(repr, self.permissions))}{step_up})"


def requires(*permissions: str, step_up: bool = False) -> Any:
    """`principal: Annotated[Principal, requires("admin.users.manage")]` guards a route."""
    return Depends(Requires(*permissions, step_up=step_up))


@dataclass(frozen=True, slots=True)
class ApiRoute:
    method: str
    path: str
    requirement: Requires | None


def _requirement(dependant: Dependant) -> Requires | None:
    for dependency in dependant.dependencies:
        if isinstance(dependency.call, Requires):
            return dependency.call
        found = _requirement(dependency)
        if found is not None:
            return found
    return None


def _api_contexts(app: FastAPI) -> Iterator[tuple[str, set[str], Dependant]]:
    for context in iter_route_contexts(app.routes):
        path = context.path
        if isinstance(context.original_route, APIRoute) and path and path.startswith(API_PREFIX):
            yield path, context.methods or set(), context.dependant


def api_routes(app: FastAPI) -> list[ApiRoute]:
    """Every method and path under /api/v1, with its guard (or None)."""
    return [
        ApiRoute(method, path, _requirement(dependant))
        for path, methods, dependant in _api_contexts(app)
        for method in sorted(methods - {"HEAD"})
    ]
