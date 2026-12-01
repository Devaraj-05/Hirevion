"""Branding (D5-4b SP-22; ADR-0060).

- The organisation's branding (name, accent, logo): `admin.branding.manage`; changes audited.
- A logo by its hash: public, so emails and candidate pages can load it. Content-addressed and
  immutable; only an active organisation's current logo is served, as an image that can't run
  anything (`nosniff`, a `default-src 'none'` policy).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import File, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import get_db
from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_core import branding
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models.branding import LOGO_MAX_BYTES

router = api_router(tags=["branding"])

ManagesBranding = Annotated[Principal, requires("admin.branding.manage")]


class Branding(BaseModel):
    display_name: str | None = Field(
        description="The name candidates see; the organisation's own when null."
    )
    accent_color: str | None = Field(description="`#rrggbb`; the product's own when null.")
    logo_url: str | None
    organization_name: str
    default_accent_color: str


class BrandingBody(BaseModel):
    """What to change: a field left out is kept; null (or an empty name) clears it."""

    display_name: str | None = Field(default=None, max_length=200)
    accent_color: str | None = Field(default=None, max_length=7)


async def _view(request: Request, principal: Principal) -> Branding:
    async with own_tenant(request, principal) as session:
        settings = await branding.get_branding(session, principal.organization_id)
        look = await branding.brand(session, principal.organization_id)
        own = await branding.organization_name(session, principal.organization_id)
    return _branding(settings, look, own)


def _branding(settings: dict[str, Any], look: branding.Brand, own: str) -> Branding:
    return Branding(
        display_name=settings.get("display_name"),
        accent_color=settings.get("accent_color"),
        logo_url=look.logo_path,
        organization_name=own,
        default_accent_color=branding.DEFAULT_ACCENT,
    )


@router.get("/organization/branding")
async def get_branding(request: Request, principal: ManagesBranding) -> Branding:
    return await _view(request, principal)


@router.put("/organization/branding")
async def put_branding(
    body: BrandingBody, request: Request, principal: ManagesBranding
) -> Branding:
    """The name candidates see and the accent (white text on it must reach 4.5:1); audited."""
    async with own_tenant(request, principal) as session:
        given = body.model_fields_set
        await branding.set_branding(
            session,
            principal.actor(request),
            display_name=body.display_name if "display_name" in given else branding.UNSET,
            accent_color=body.accent_color if "accent_color" in given else branding.UNSET,
        )
    return await _view(request, principal)


@router.put("/organization/branding/logo")
async def put_logo(
    request: Request,
    principal: ManagesBranding,
    file: Annotated[UploadFile, File(description="A PNG, JPEG or WebP of 256 KB at most.")],
) -> Branding:
    """Replaces the logo; audited."""
    data = await file.read(LOGO_MAX_BYTES + 1)
    async with own_tenant(request, principal) as session:
        await branding.set_logo(session, principal.actor(request), data)
    return await _view(request, principal)


@router.delete("/organization/branding/logo")
async def delete_logo(request: Request, principal: ManagesBranding) -> Branding:
    async with own_tenant(request, principal) as session:
        await branding.remove_logo(session, principal.actor(request))
    return await _view(request, principal)


@router.get("/branding/logos/{sha256}", response_class=Response)
async def get_logo(sha256: str, request: Request) -> Response:
    """An organisation's current logo by its SHA-256 (public; it never changes at this URL).
    Read through a definer function that returns only a current logo of an active
    organisation, so the tenant the session runs in doesn't matter."""
    async with get_db(request).tenant(PLATFORM_ORGANIZATION_ID) as session:
        found = await branding.public_logo(session, sha256)
    if found is None:
        raise ProblemError(404, "logo-not-found", "No such logo")
    content_type, data = found
    return Response(
        data,
        media_type=content_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
            "Content-Disposition": "inline",
        },
    )
