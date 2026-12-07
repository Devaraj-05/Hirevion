"""The organisation's sign-in security (D4-1 SP-19, ADR-0086): who must use two-step sign-in.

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
from hirevion_core.identity.security import get_security, set_security

router = api_router(tags=["organization"])


class OrganizationSecurity(BaseModel):
    mfa: MfaPolicy = Field(
        description=(
            "Who must use two-step sign-in: `everyone`, `admins` (organisation admins; the "
            "default) or `optional`. The Platform's super admins always must."
        )
    )


@router.get("/organization/security")
async def get_organization_security(
    request: Request, principal: Annotated[Principal, requires("admin.security.manage")]
) -> OrganizationSecurity:
    async with own_tenant(request, principal) as session:
        return OrganizationSecurity(mfa=await get_security(session, principal.organization_id))


@router.put("/organization/security")
async def put_organization_security(
    body: OrganizationSecurity,
    request: Request,
    principal: Annotated[Principal, requires("admin.security.manage", step_up=True)],
) -> OrganizationSecurity:
    """Changes who must use two-step sign-in; it applies at each person's next sign-in."""
    async with own_tenant(request, principal) as session:
        mfa = await set_security(session, principal.actor(request), mfa=body.mfa)
    return OrganizationSecurity(mfa=mfa)
