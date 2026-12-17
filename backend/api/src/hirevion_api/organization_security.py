"""The organisation's sign-in security (D4-1 and D4-5 SP-19, ADR-0086, ADR-0102): who must use
two-step sign-in, and whether members must sign in through the organisation's identity provider.

`admin.security.manage`; a change needs a recent password confirmation and is audited. There
is no web page for it (the owner removed the admin settings pages, ADR-0079): the API only.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Request
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.identity.mfa import MfaPolicy
from hirevion_core.identity.security import SecurityPolicy, get_security, set_security

router = api_router(tags=["organization"])


class OrganizationSecurity(BaseModel):
    mfa: MfaPolicy = Field(
        description=(
            "Who must use two-step sign-in: `everyone`, `admins` (organisation admins; the "
            "default) or `optional`. The Platform's super admins always must."
        )
    )
    sso_only: bool = Field(
        default=False,
        description=(
            "Members sign in only through the organisation's identity provider: their passwords "
            "and passkeys stop working. Organisation admins keep theirs, so a broken provider "
            "can't lock the organisation out. Turning it on needs an enabled SSO connection "
            "(409 `sso-not-configured`)."
        ),
    )


class OrganizationSecurityIn(BaseModel):
    mfa: MfaPolicy
    sso_only: bool | None = Field(default=None, description="Unchanged when left out.")


def _out(policy: SecurityPolicy) -> OrganizationSecurity:
    return OrganizationSecurity(mfa=policy.mfa, sso_only=policy.sso_only)


@router.get("/organization/security")
async def get_organization_security(
    request: Request, principal: Annotated[Principal, requires("admin.security.manage")]
) -> OrganizationSecurity:
    async with own_tenant(request, principal) as session:
        return _out(await get_security(session, principal.organization_id))


@router.put("/organization/security")
async def put_organization_security(
    body: OrganizationSecurityIn,
    request: Request,
    principal: Annotated[Principal, requires("admin.security.manage", step_up=True)],
) -> OrganizationSecurity:
    """Changes who must use two-step sign-in and whether members must use SSO; it applies at
    each person's next sign-in."""
    async with own_tenant(request, principal) as session:
        policy = await set_security(
            session, principal.actor(request), mfa=body.mfa, sso_only=body.sso_only
        )
    return _out(policy)
