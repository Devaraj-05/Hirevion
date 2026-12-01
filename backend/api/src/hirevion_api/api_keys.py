"""Administration → API keys (D6-1 SP-20; ADR-0063): `admin.api_keys.manage`. Creating a key
needs a confirmed password (step-up); the key is shown once. Creating and revoking are audited."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Request
from pydantic import AwareDatetime, BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core import api_keys

router = api_router(tags=["api-keys"])

ManagesKeys = Annotated[Principal, requires("admin.api_keys.manage")]
CreatesKeys = Annotated[Principal, requires("admin.api_keys.manage", step_up=True)]


class ApiKeyView(BaseModel):
    id: UUID
    name: str
    prefix: str = Field(description="The key's first characters, to recognise it.")
    scopes: list[str]
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class NewKeyBody(BaseModel):
    name: str = Field(max_length=200)
    scopes: list[str] = Field(max_length=10)
    expires_at: AwareDatetime | None = None


class CreatedKey(BaseModel):
    api_key: ApiKeyView
    key: str = Field(description="The whole key. Shown only now; only its hash is kept.")


class Scopes(BaseModel):
    scopes: list[str]


@router.get("/organization/api-keys")
async def list_api_keys(request: Request, principal: ManagesKeys) -> list[ApiKeyView]:
    async with own_tenant(request, principal) as session:
        rows = await api_keys.list_keys(session)
    return [ApiKeyView(**api_keys.describe(row)) for row in rows]


@router.get("/organization/api-keys/scopes")
async def list_api_key_scopes(principal: ManagesKeys) -> Scopes:
    return Scopes(scopes=list(api_keys.SCOPES))


@router.post("/organization/api-keys", status_code=201)
async def create_api_key(body: NewKeyBody, request: Request, principal: CreatesKeys) -> CreatedKey:
    async with own_tenant(request, principal) as session:
        created = await api_keys.create_key(
            session,
            principal.actor(request),
            name=body.name,
            scopes=body.scopes,
            expires_at=body.expires_at,
        )
        view = ApiKeyView(**api_keys.describe(created.row))
    return CreatedKey(api_key=view, key=created.key)


@router.delete("/organization/api-keys/{key_id}")
async def revoke_api_key(key_id: UUID, request: Request, principal: ManagesKeys) -> ApiKeyView:
    async with own_tenant(request, principal) as session:
        row = await api_keys.revoke_key(session, principal.actor(request), key_id)
        return ApiKeyView(**api_keys.describe(row))
