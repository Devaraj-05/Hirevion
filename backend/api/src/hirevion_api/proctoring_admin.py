"""The proctoring policy editor and the app catalogue (D5-2 SP-22; PRD §61, §64; ADR-0057).

- The organisation's policy and its own app rules: `admin.proctoring.manage`.
- The platform's categories and the rules everyone inherits: `platform.app_catalog.manage`.
Every change is audited.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Request, Response
from pydantic import BaseModel, Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.interview_session.briefing import ACCOMMODATION_KINDS
from hirevion_core.interviews.templates import PROCTORING_PRESETS
from hirevion_core.proctoring import admin
from hirevion_core.proctoring.catalogue import EVENTS
from hirevion_core.proctoring.policy import DEFAULT_NUDGE_SETTINGS
from hirevion_core.proctoring.rules import (
    DEFAULT_ESCALATION,
    DEFAULT_FIXED,
    DEFAULT_GAZE,
    DEFAULT_TIERS,
)

router = api_router(tags=["proctoring-admin"])

ManagesProctoring = Annotated[Principal, requires("admin.proctoring.manage")]
ManagesCatalogue = Annotated[Principal, requires("platform.app_catalog.manage")]

Match = Literal["name", "path", "publisher", "signature", "hash", "window_title"]


class Defaults(BaseModel):
    """What the platform sets before an organisation changes anything."""

    presets: dict[str, list[str]]
    events: list[str]
    tiers: dict[str, dict[str, int | None]]
    fixed: dict[str, str]
    escalation: dict[str, Any]
    gaze: dict[str, Any]
    nudges: dict[str, Any]
    accommodations: list[str]


class ProctoringSettings(BaseModel):
    overrides: dict[str, Any] = Field(default_factory=dict)
    accommodations_offered: list[str]


class CategoryChoice(BaseModel):
    key: str
    name: str
    severity: str


class ProctoringPolicyView(ProctoringSettings):
    defaults: Defaults
    categories: list[CategoryChoice]
    """The catalogue's categories, for an organisation's blocking rules."""


class Condition(BaseModel):
    match: Match
    value: str = Field(min_length=1, max_length=300)


class RuleBody(BaseModel):
    action: Literal["block", "allow"]
    match: Match
    value: str = Field(min_length=1, max_length=300)
    label: str = Field(default="", max_length=120)
    category: str | None = None
    conditions: list[Condition] = Field(default_factory=list)


class RuleChange(BaseModel):
    enabled: bool | None = None
    label: str | None = Field(default=None, max_length=120)


class Rule(BaseModel):
    id: UUID
    platform: bool
    action: str
    match: str
    value: str
    label: str
    category: str | None
    conditions: list[dict[str, str]]
    enabled: bool


class CategoryBody(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)
    severity: Literal["WARNING", "CRITICAL"]


class Category(BaseModel):
    key: str
    name: str
    description: str
    severity: str
    created_at: datetime


def _defaults() -> Defaults:
    return Defaults(
        presets={level: list(checks) for level, checks in PROCTORING_PRESETS.items()},
        events=sorted(EVENTS),
        tiers={
            event: {"warn_after_ms": warn, "critical_after_ms": critical}
            for event, (warn, critical) in DEFAULT_TIERS.items()
        },
        fixed=dict(DEFAULT_FIXED),
        escalation=dict(DEFAULT_ESCALATION),
        gaze=dict(DEFAULT_GAZE),
        nudges={k: v for k, v in DEFAULT_NUDGE_SETTINGS.items() if k != "events"},
        accommodations=list(ACCOMMODATION_KINDS),
    )


def _rule(row: Any) -> Rule:
    return Rule(
        id=row.id,
        platform=row.organization_id is None,
        action=row.action,
        match=row.match,
        value=row.value,
        label=row.label,
        category=row.category_key,
        conditions=list(row.conditions or []),
        enabled=row.enabled,
    )


@router.get("/organization/proctoring-policy")
async def get_policy(request: Request, principal: ManagesProctoring) -> ProctoringPolicyView:
    """The organisation's overrides and offered accommodations, with the defaults beside them."""
    async with own_tenant(request, principal) as session:
        settings = await admin.get_settings(session, principal.organization_id)
        categories = [
            CategoryChoice(key=c.key, name=c.name, severity=c.severity)
            for c in await admin.list_categories(session)
        ]
    return ProctoringPolicyView(**settings, defaults=_defaults(), categories=categories)


@router.put("/organization/proctoring-policy")
async def put_policy(
    body: ProctoringSettings, request: Request, principal: ManagesProctoring
) -> ProctoringSettings:
    """Replaces the overrides and the offered accommodations; applies to interviews whose
    proctoring starts after it. Audited with the values before and after."""
    async with own_tenant(request, principal) as session:
        saved = await admin.set_settings(
            session,
            principal.actor(request),
            overrides=body.overrides,
            accommodations=body.accommodations_offered,
        )
    return ProctoringSettings(**saved)


@router.get("/organization/app-rules")
async def list_rules(request: Request, principal: ManagesProctoring) -> list[Rule]:
    """The platform's rules (read-only here) and the organisation's own."""
    async with own_tenant(request, principal) as session:
        return [_rule(row) for row in await admin.list_rules(session)]


@router.post("/organization/app-rules", status_code=201)
async def create_rule(body: RuleBody, request: Request, principal: ManagesProctoring) -> Rule:
    async with own_tenant(request, principal) as session:
        row = await admin.create_rule(
            session,
            principal.actor(request),
            action=body.action,
            match=body.match,
            value=body.value,
            label=body.label,
            category=body.category,
            conditions=[c.model_dump() for c in body.conditions],
        )
        return _rule(row)


@router.patch("/organization/app-rules/{rule_id}")
async def update_rule(
    rule_id: UUID, body: RuleChange, request: Request, principal: ManagesProctoring
) -> Rule:
    async with own_tenant(request, principal) as session:
        row = await admin.update_rule(
            session, principal.actor(request), rule_id, enabled=body.enabled, label=body.label
        )
        return _rule(row)


@router.delete("/organization/app-rules/{rule_id}", status_code=204)
async def delete_rule(rule_id: UUID, request: Request, principal: ManagesProctoring) -> Response:
    async with own_tenant(request, principal) as session:
        await admin.delete_rule(session, principal.actor(request), rule_id)
    return Response(status_code=204)


@router.get("/platform/app-categories")
async def list_categories(request: Request, principal: ManagesCatalogue) -> list[Category]:
    async with own_tenant(request, principal) as session:
        return [
            Category.model_validate(row, from_attributes=True)
            for row in await admin.list_categories(session)
        ]


@router.put("/platform/app-categories")
async def save_category(
    body: CategoryBody, request: Request, principal: ManagesCatalogue
) -> Category:
    """Creates or updates a category by its key."""
    async with own_tenant(request, principal) as session:
        row = await admin.save_category(
            session,
            principal.actor(request),
            key=body.key,
            name=body.name,
            description=body.description,
            severity=body.severity,
        )
        return Category.model_validate(row, from_attributes=True)


@router.get("/platform/app-rules")
async def list_platform_rules(request: Request, principal: ManagesCatalogue) -> list[Rule]:
    async with own_tenant(request, principal) as session:
        return [
            _rule(row) for row in await admin.list_rules(session) if row.organization_id is None
        ]


@router.post("/platform/app-rules", status_code=201)
async def create_platform_rule(
    body: RuleBody, request: Request, principal: ManagesCatalogue
) -> Rule:
    async with own_tenant(request, principal) as session:
        row = await admin.create_rule(
            session,
            principal.actor(request),
            action=body.action,
            match=body.match,
            value=body.value,
            label=body.label,
            category=body.category,
            conditions=[c.model_dump() for c in body.conditions],
            platform=True,
        )
        return _rule(row)


@router.patch("/platform/app-rules/{rule_id}")
async def update_platform_rule(
    rule_id: UUID, body: RuleChange, request: Request, principal: ManagesCatalogue
) -> Rule:
    async with own_tenant(request, principal) as session:
        row = await admin.update_rule(
            session,
            principal.actor(request),
            rule_id,
            enabled=body.enabled,
            label=body.label,
            platform=True,
        )
        return _rule(row)


@router.delete("/platform/app-rules/{rule_id}", status_code=204)
async def delete_platform_rule(
    rule_id: UUID, request: Request, principal: ManagesCatalogue
) -> Response:
    async with own_tenant(request, principal) as session:
        await admin.delete_rule(session, principal.actor(request), rule_id, platform=True)
    return Response(status_code=204)
