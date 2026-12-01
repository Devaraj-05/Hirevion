"""The audit-log viewer (D5-4a SP-22; PRD §97; ADR-0059).

- The organisation's own log: `admin.audit.view`. Reading isn't audited (it would flood the log
  it reads); an export is (`audit.exported`).
- The platform's log, or any organisation's: `platform.audit.view`. Every read of another
  organisation's log (each page, and each chain check) is recorded in the platform's chain; an
  export is recorded in both chains, so the organisation can see the platform took a copy.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Query, Request
from fastapi.responses import Response
from pydantic import AwareDatetime, BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.csv_export import csv_response
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.platform import target_organization
from hirevion_core.db.session import switch_tenant
from hirevion_core.governance import audit_view
from hirevion_core.governance.audit_view import EXPORT_HEADER, AuditFilters
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models import AuditLog

router = api_router(tags=["audit"])

ViewsAudit = Annotated[Principal, requires("admin.audit.view")]
ViewsPlatformAudit = Annotated[Principal, requires("platform.audit.view")]
Params = Annotated[PageParams, Depends(page_params)]


class AuditEntry(BaseModel):
    id: UUID
    seq: int
    occurred_at: datetime
    actor_type: str
    actor_id: str | None
    actor_name: str | None
    via_platform: bool
    action: str
    resource_type: str
    resource_id: str | None
    ip: str | None
    user_agent: str | None
    details: dict[str, Any]


class ChainStatus(BaseModel):
    ok: bool
    checked: int
    first_bad_seq: int | None


def audit_filters(
    action: Annotated[
        str | None,
        Query(max_length=100, description='An action, or a prefix ending in "." (`screening.`).'),
    ] = None,
    actor: Annotated[str | None, Query(max_length=64, description="The actor's id.")] = None,
    resource_type: Annotated[str | None, Query(alias="resourceType", max_length=64)] = None,
    resource_id: Annotated[str | None, Query(alias="resourceId", max_length=128)] = None,
    date_from: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    date_to: Annotated[AwareDatetime | None, Query(alias="to")] = None,
) -> AuditFilters:
    filters = AuditFilters(
        action=action or None,
        actor_id=actor or None,
        resource_type=resource_type or None,
        resource_id=resource_id or None,
        since=date_from,
        until=date_to,
    )
    audit_view.check_filters(filters)
    return filters


Filters = Annotated[AuditFilters, Depends(audit_filters)]


async def _page(
    session: AsyncSession, organization_id: UUID, filters: AuditFilters, params: PageParams
) -> Page[AuditEntry]:
    rows, cursor = await paginate(
        session,
        audit_view.statement(organization_id, filters),
        [AuditLog.seq],
        params,
        descending=True,
    )
    described = await audit_view.describe_all(session, rows)
    return Page(items=[AuditEntry(**entry) for entry in described], next_cursor=cursor)


def _export(name: str, entries: list[dict[str, Any]]) -> Response:
    rows = (
        [
            entry["seq"],
            entry["occurred_at"].isoformat(),
            entry["actor_type"],
            entry["actor_id"] or "",
            entry["actor_name"] or "",
            "yes" if entry["via_platform"] else "",
            entry["action"],
            entry["resource_type"],
            entry["resource_id"] or "",
            entry["ip"] or "",
            entry["user_agent"] or "",
            json.dumps(entry["details"], sort_keys=True, ensure_ascii=False),
        ]
        for entry in entries
    )
    return csv_response(name, EXPORT_HEADER, rows)


@router.get("/audit-logs")
async def list_audit_logs(
    request: Request, principal: ViewsAudit, filters: Filters, params: Params
) -> Page[AuditEntry]:
    """The organisation's audit log, newest first."""
    async with own_tenant(request, principal) as session:
        return await _page(session, principal.organization_id, filters, params)


@router.get("/audit-logs/verify")
async def verify_audit_logs(request: Request, principal: ViewsAudit) -> ChainStatus:
    """Recomputes the organisation's chain from its first entry."""
    async with own_tenant(request, principal) as session:
        check = await audit_view.verify(session, principal.organization_id)
    return ChainStatus(ok=check.ok, checked=check.checked, first_bad_seq=check.first_bad_seq)


@router.get("/audit-logs/export", response_class=Response)
async def export_audit_logs(request: Request, principal: ViewsAudit, filters: Filters) -> Response:
    """A window of at most a year as CSV, oldest first; audited."""
    async with own_tenant(request, principal) as session:
        entries = await audit_view.export_rows(session, principal.organization_id, filters)
        await record(
            session,
            principal.actor(request),
            "audit.exported",
            "audit_log",
            None,
            details={**filters.as_details(), "entries": len(entries)},
        )
    return _export("audit-log.csv", entries)


@asynccontextmanager
async def _platform_chain(
    request: Request, principal: Principal, organization: UUID | None
) -> AsyncIterator[tuple[AsyncSession, UUID]]:
    """A session in the chosen organisation's tenant (the platform's by default); 404 when it
    doesn't exist. The caller must switch back before recording in the platform's chain."""
    chosen = organization or PLATFORM_ORGANIZATION_ID
    async with own_tenant(request, principal) as session:
        if chosen != PLATFORM_ORGANIZATION_ID:
            await target_organization(session, chosen)
        yield session, chosen


Organization = Annotated[
    UUID | None, Query(description="Whose log; the platform's own when left out.")
]


@router.get("/platform/audit-logs")
async def list_platform_audit_logs(
    request: Request,
    principal: ViewsPlatformAudit,
    filters: Filters,
    params: Params,
    organization: Organization = None,
) -> Page[AuditEntry]:
    """The platform's log, or an organisation's; every page of another organisation's is
    recorded in the platform's chain."""
    async with _platform_chain(request, principal, organization) as (session, chosen):
        page = await _page(session, chosen, filters, params)
        if chosen != PLATFORM_ORGANIZATION_ID:
            await switch_tenant(session, PLATFORM_ORGANIZATION_ID)
            await record(
                session,
                principal.actor(request),
                "platform.audit_viewed",
                "organization",
                chosen,
                details={
                    **filters.as_details(),
                    "page": "next" if params.cursor else "first",
                    "entries": len(page.items),
                },
            )
    return page


@router.get("/platform/audit-logs/verify")
async def verify_platform_audit_logs(
    request: Request, principal: ViewsPlatformAudit, organization: Organization = None
) -> ChainStatus:
    """Checks the platform's chain or an organisation's; a check of another organisation's is
    recorded in the platform's chain."""
    async with _platform_chain(request, principal, organization) as (session, chosen):
        check = await audit_view.verify(session, chosen)
        if chosen != PLATFORM_ORGANIZATION_ID:
            await switch_tenant(session, PLATFORM_ORGANIZATION_ID)
            await record(
                session,
                principal.actor(request),
                "platform.audit_verified",
                "organization",
                chosen,
                details={"ok": check.ok, "checked": check.checked},
            )
    return ChainStatus(ok=check.ok, checked=check.checked, first_bad_seq=check.first_bad_seq)


@router.get("/platform/audit-logs/export", response_class=Response)
async def export_platform_audit_logs(
    request: Request,
    principal: ViewsPlatformAudit,
    filters: Filters,
    organization: Organization = None,
) -> Response:
    """CSV of the platform's log or an organisation's; recorded in the platform's chain and, for
    an organisation's, in its own."""
    actor = principal.actor(request)
    async with _platform_chain(request, principal, organization) as (session, chosen):
        entries = await audit_view.export_rows(session, chosen, filters)
        details = {**filters.as_details(), "entries": len(entries)}
        if chosen != PLATFORM_ORGANIZATION_ID:
            await record(
                session,
                actor,
                "audit.exported",
                "audit_log",
                None,
                organization_id=chosen,
                details={**details, "via": "platform"},
            )
            await switch_tenant(session, PLATFORM_ORGANIZATION_ID)
        await record(
            session, actor, "platform.audit_exported", "organization", chosen, details=details
        )
    return _export("audit-log.csv", entries)
