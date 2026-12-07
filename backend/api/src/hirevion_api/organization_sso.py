"""The organisation's single sign-on (D4-2 SP-19, ADR-0087): its connection to an OpenID provider
and the email domains it has verified.

`admin.security.manage`; changes need a recent confirmation (step-up) and are audited. The
client secret is write-only. There is no web page for it (the owner removed the admin settings
pages, ADR-0079): the API only, like the two-step policy (ADR-0086).
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Request, Response
from pydantic import BaseModel, Field, SecretStr

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.identity.sso import callback_uri
from hirevion_core.identity.sso_config import (
    ConnectionInput,
    ConnectionView,
    DomainView,
    claim_domain,
    connection_view,
    delete_connection,
    domain_view,
    get_connection,
    list_domains,
    remove_domain,
    save_connection,
    verify_domain,
)

router = api_router(tags=["organization"])

Manages = Annotated[Principal, requires("admin.security.manage")]
ManagesSteppedUp = Annotated[Principal, requires("admin.security.manage", step_up=True)]


class SsoConnectionIn(BaseModel):
    provider: Literal["entra", "oidc"] = Field(
        description="`entra` (Microsoft Entra ID, one tenant) or `oidc` (any OpenID provider)."
    )
    name: str = Field(min_length=1, max_length=80)
    issuer: str | None = Field(
        default=None, max_length=500, description="The provider's issuer URL (`oidc` only)."
    )
    tenant_id: str | None = Field(
        default=None, max_length=64, description="The Entra directory (tenant) ID (`entra` only)."
    )
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: SecretStr | None = Field(
        default=None,
        max_length=1024,
        description="Write-only. Leave it out to keep the stored secret.",
    )
    enabled: bool = True
    jit_enabled: bool = Field(
        default=True, description="Make an account the first time someone signs in."
    )
    default_role_id: UUID | None = Field(
        default=None, description="New accounts' role when no mapping matches (Recruiter if null)."
    )
    role_claim: str | None = Field(
        default=None, max_length=100, description="The ID-token claim the mapping reads."
    )
    role_mapping: dict[str, UUID] = Field(
        default_factory=dict,
        description="A value of `role_claim` → one of this organisation's roles.",
    )


class SsoConnectionOut(BaseModel):
    id: UUID
    provider: str
    name: str
    issuer: str
    tenant_id: str | None
    client_id: str
    enabled: bool
    jit_enabled: bool
    default_role_id: UUID | None
    role_claim: str | None
    role_mapping: dict[str, UUID]
    updated_at: datetime


class VerifiedDomainOut(BaseModel):
    id: UUID
    domain: str
    verified_at: datetime | None
    txt_name: str = Field(description="Where the TXT record that proves the domain goes.")
    txt_value: str = Field(description="What that TXT record must say.")


class SsoSettings(BaseModel):
    connection: SsoConnectionOut | None
    domains: list[VerifiedDomainOut]
    callback_url: str = Field(
        description="The redirect URI to register with the provider for this connection."
    )


class DomainIn(BaseModel):
    domain: str = Field(min_length=3, max_length=253)


def _connection(view: ConnectionView) -> SsoConnectionOut:
    return SsoConnectionOut(
        id=view.id,
        provider=view.provider,
        name=view.name,
        issuer=view.issuer,
        tenant_id=view.tenant_id,
        client_id=view.client_id,
        enabled=view.enabled,
        jit_enabled=view.jit_enabled,
        default_role_id=view.default_role_id,
        role_claim=view.role_claim,
        role_mapping=view.role_mapping,
        updated_at=view.updated_at,
    )


def _domain(view: DomainView) -> VerifiedDomainOut:
    return VerifiedDomainOut(
        id=view.id,
        domain=view.domain,
        verified_at=view.verified_at,
        txt_name=view.txt_name,
        txt_value=view.txt_value,
    )


@router.get("/organization/sso")
async def get_organization_sso(request: Request, principal: Manages) -> SsoSettings:
    async with own_tenant(request, principal) as session:
        row = await get_connection(session)
        domains = await list_domains(session)
    return SsoSettings(
        connection=_connection(connection_view(row)) if row is not None else None,
        domains=[_domain(domain_view(domain)) for domain in domains],
        callback_url=callback_uri(request.app.state.identity, None),
    )


@router.put("/organization/sso/connection")
async def put_organization_sso_connection(
    body: SsoConnectionIn, request: Request, principal: ManagesSteppedUp
) -> SsoConnectionOut:
    """Creates or replaces the connection, after reading the provider's discovery document."""
    data = ConnectionInput(
        provider=body.provider,
        name=body.name,
        client_id=body.client_id,
        client_secret=body.client_secret.get_secret_value() if body.client_secret else None,
        issuer=body.issuer,
        tenant_id=body.tenant_id,
        enabled=body.enabled,
        jit_enabled=body.jit_enabled,
        default_role_id=body.default_role_id,
        role_claim=body.role_claim,
        role_mapping=body.role_mapping,
    )
    async with own_tenant(request, principal) as session:
        view = await save_connection(
            session,
            principal.actor(request),
            data,
            settings=request.app.state.identity,
            oidc=request.app.state.oidc,
        )
    return _connection(view)


@router.delete("/organization/sso/connection", status_code=204)
async def delete_organization_sso_connection(
    request: Request, principal: ManagesSteppedUp
) -> Response:
    """Removes the connection; people it signed in keep their accounts but lose the link."""
    async with own_tenant(request, principal) as session:
        await delete_connection(session, principal.actor(request))
    return Response(status_code=204)


@router.post("/organization/sso/domains", status_code=201)
async def post_organization_sso_domain(
    body: DomainIn, request: Request, principal: ManagesSteppedUp
) -> VerifiedDomainOut:
    """Adds a domain; publish the TXT record the answer names, then verify it."""
    async with own_tenant(request, principal) as session:
        return _domain(await claim_domain(session, principal.actor(request), body.domain))


@router.post("/organization/sso/domains/{domain_id}/verify")
async def verify_organization_sso_domain(
    domain_id: UUID, request: Request, principal: Manages
) -> VerifiedDomainOut:
    """Looks the TXT record up; 409 `domain-unverified` while it isn't there."""
    async with own_tenant(request, principal) as session:
        return _domain(
            await verify_domain(
                session,
                principal.actor(request),
                domain_id,
                resolver=request.app.state.txt_resolver,
            )
        )


@router.delete("/organization/sso/domains/{domain_id}", status_code=204)
async def delete_organization_sso_domain(
    domain_id: UUID, request: Request, principal: ManagesSteppedUp
) -> Response:
    async with own_tenant(request, principal) as session:
        await remove_domain(session, principal.actor(request), domain_id)
    return Response(status_code=204)


__all__ = ["router"]
