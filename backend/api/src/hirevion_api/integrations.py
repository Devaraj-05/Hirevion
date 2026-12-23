"""Administration → Integrations (D6-2 SP-20; ADR-0064): `admin.integrations.manage`.

Connecting, changing and removing an integration need a confirmed password (step-up), since
they hand the organisation's data to another system; all are audited. A sync runs now, in the
request (pull jobs and candidates, push results) and is recorded. A connection test (ADR-0129)
reads a little of each part and says what works; it changes nothing here or at the ATS.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Request
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.access.errors import Invalid, Unavailable
from hirevion_core.integrations import adapters, service
from hirevion_core.integrations.check import CheckedPart, check_connection
from hirevion_core.integrations.crypto import IntegrationSettings, open_sealed
from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.sync import record_failure, run_sync

router = api_router(tags=["integrations"])

Manages = Annotated[Principal, requires("admin.integrations.manage")]
ManagesStepped = Annotated[Principal, requires("admin.integrations.manage", step_up=True)]


class IntegrationView(BaseModel):
    id: UUID
    provider: str
    name: str
    config: dict[str, Any]
    has_secrets: bool
    enabled: bool
    last_sync_at: datetime | None
    last_error: str | None
    created_at: datetime


class Provider(BaseModel):
    provider: str
    secret_fields: list[str]


class NewIntegration(BaseModel):
    provider: str = Field(max_length=40)
    name: str = Field(max_length=200)
    config: dict[str, Any]
    secrets: dict[str, str] = Field(description="Credentials; sealed, never shown again.")


class IntegrationChanges(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    config: dict[str, Any] | None = None
    secrets: dict[str, str] | None = None
    enabled: bool | None = None


class RunView(BaseModel):
    id: UUID
    status: str
    counts: dict[str, int]
    error: str | None
    started_at: datetime
    finished_at: datetime | None


class ConnectionPart(BaseModel):
    part: Literal["sign_in", "jobs", "applications", "opt_outs", "candidates"]
    outcome: Literal[
        "ok",
        "empty",
        "not_set_up",
        "credentials",
        "permission",
        "not_found",
        "address",
        "unreachable",
        "down",
        "busy",
        "settings",
        "unexpected",
    ] = Field(description="`ok`, `empty` and `not_set_up` are fine; the others name the trouble.")
    detail: str | None = Field(description="What the ATS answered; never the credentials.")


class ConnectionTest(BaseModel):
    works: bool
    parts: list[ConnectionPart] = Field(
        description="In the order they were tried. Trouble that every later part would repeat "
        "(a refused sign-in, no answer) ends the test."
    )


def _settings(request: Request) -> IntegrationSettings:
    settings: IntegrationSettings = request.app.state.integrations
    return settings


def _run(row: Any) -> RunView:
    return RunView(
        id=row.id,
        status=row.status,
        counts={k: int(v) for k, v in (row.counts or {}).items()},
        error=row.error,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


@router.get("/organization/integrations")
async def list_integrations(request: Request, principal: Manages) -> list[IntegrationView]:
    async with own_tenant(request, principal) as session:
        rows = await service.list_integrations(session)
    return [IntegrationView(**service.describe(row)) for row in rows]


@router.get("/organization/integrations/providers")
async def list_providers(principal: Manages) -> list[Provider]:
    return [
        Provider(provider=name, secret_fields=list(adapters.secret_fields(name)))
        for name in adapters.provider_names()
    ]


@router.post("/organization/integrations", status_code=201)
async def create_integration(
    body: NewIntegration, request: Request, principal: ManagesStepped
) -> IntegrationView:
    async with own_tenant(request, principal) as session:
        row = await service.create_integration(
            session,
            principal.actor(request),
            _settings(request),
            provider=body.provider,
            name=body.name,
            config=body.config,
            secrets=body.secrets,
        )
        return IntegrationView(**service.describe(row))


@router.patch("/organization/integrations/{integration_id}")
async def update_integration(
    integration_id: UUID, body: IntegrationChanges, request: Request, principal: ManagesStepped
) -> IntegrationView:
    # A field left out, or sent as null, is kept as it is.
    given = {
        name: getattr(body, name)
        for name in body.model_fields_set
        if getattr(body, name) is not None
    }
    async with own_tenant(request, principal) as session:
        row = await service.update_integration(
            session, principal.actor(request), _settings(request), integration_id, **given
        )
        return IntegrationView(**service.describe(row))


@router.delete("/organization/integrations/{integration_id}", status_code=204)
async def delete_integration(
    integration_id: UUID, request: Request, principal: ManagesStepped
) -> None:
    async with own_tenant(request, principal) as session:
        await service.delete_integration(session, principal.actor(request), integration_id)


@router.post("/organization/integrations/{integration_id}/sync")
async def sync_integration(integration_id: UUID, request: Request, principal: Manages) -> RunView:
    """Pulls jobs and candidates and pushes results now; the run is recorded either way."""
    settings = _settings(request)
    async with own_tenant(request, principal) as session:
        integration = await service.get_integration(session, integration_id, lock=True)
        if not integration.enabled:
            raise Invalid("disabled", "Switch the integration on first", field="enabled")
        actor = principal.actor(request)
        try:
            secrets = open_sealed(settings, integration.id, integration.sealed_secrets)
            adapter = await adapters.build_adapter(
                integration.provider,
                integration.config,
                secrets,
                allow_private=settings.integrations_allow_private,
                transport=request.app.state.integration_transport,
            )
        except AdapterError as error:
            return _run(await record_failure(session, actor, integration, str(error)))
        except Unavailable as error:
            if error.code != "integration-credentials-unreadable":
                raise
            return _run(await record_failure(session, actor, integration, error.title))
        return _run(await run_sync(session, actor, integration, adapter))


@router.post("/organization/integrations/{integration_id}/test")
async def test_integration(
    integration_id: UUID, request: Request, principal: Manages
) -> ConnectionTest:
    """Signs in to the ATS with the stored credentials and reads one record of each part. Works
    for a connection that is switched off too: it's how to see whether to switch it on."""
    settings = _settings(request)
    async with own_tenant(request, principal) as session:
        integration = await service.get_integration(session, integration_id)
        provider, config, sealed = (
            integration.provider,
            integration.config,
            integration.sealed_secrets,
        )
    # No transaction is held while another company's system answers.
    try:
        adapter = await adapters.build_adapter(
            provider,
            config,
            open_sealed(settings, integration_id, sealed),
            allow_private=settings.integrations_allow_private,
            transport=request.app.state.integration_transport,
            patient=False,
        )
    except AdapterError as error:
        parts = [CheckedPart("sign_in", error.reason, str(error))]
    except Unavailable as error:
        if error.code != "integration-credentials-unreadable":
            raise
        parts = [CheckedPart("sign_in", "settings", error.title)]
    else:
        try:
            parts = await check_connection(adapter)
        finally:
            await adapter.aclose()
    works = all(part.works for part in parts)
    async with own_tenant(request, principal) as session:
        await service.record_test(session, principal.actor(request), integration_id, works=works)
    return ConnectionTest(
        works=works,
        parts=[ConnectionPart(part=p.part, outcome=p.outcome, detail=p.detail) for p in parts],
    )


@router.get("/organization/integrations/{integration_id}/runs")
async def list_runs(integration_id: UUID, request: Request, principal: Manages) -> list[RunView]:
    async with own_tenant(request, principal) as session:
        await service.get_integration(session, integration_id)
        return [_run(row) for row in await service.recent_runs(session, integration_id)]
