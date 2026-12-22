"""The proctoring policy editor and the app catalogue (D5-2 SP-22; PRD §61, §64; ADR-0057).

- **The organisation's policy** (`organization_settings.proctoring`): overrides of the default
  per-event weights (duration tiers, or a fixed severity), escalation by repetition, gaze's
  corroboration and the candidate nudges; and which accommodations candidates may ask for. The
  overrides sit under each interview's own (from its template), and a session pins the result
  when it opens, so a change applies to interviews that start after it. Every change is audited.
- **App rules:** an organisation adds, switches off and removes its own block and allow rules;
  the platform's rules (no organisation) are read-only to it. A blocking rule never matches by
  name alone (§61), which the database enforces too.
- **The platform's catalogue:** the categories a blocking rule belongs to and the rules every
  organisation inherits, written only by the platform in its own tenant (row-level security).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound, Refused
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.interview_session.briefing import ACCOMMODATION_KINDS
from hirevion_core.models import AppCategory, AppRule, OrganizationSettings
from hirevion_core.models.proctoring import RULE_ACTIONS, RULE_MATCHES
from hirevion_core.proctoring.catalogue import EVENTS, SEVERITIES

MAX_MS = 3_600_000
CATEGORY_KEY = re.compile(r"^[a-z0-9_]{1,40}$")
# What makes a blocking rule more than a name (PRD §61).
IDENTIFYING = ("path", "publisher", "signature", "hash")
SECTIONS = ("tiers", "fixed", "escalation", "gaze", "nudges")
LABEL_MAX = 120
VALUE_MAX = 300
NUDGE_SEVERITIES = ("WARNING", "CRITICAL")


def _int(value: Any, field: str, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise Invalid("out-of-range", f"Give a whole number from {low} to {high}", field=field)
    return value


def _tier(event: str, raw: Any) -> dict[str, int | None]:
    if not isinstance(raw, Mapping):
        raise Invalid("tier", "A tier has warn_after_ms and critical_after_ms", field=event)
    tier: dict[str, int | None] = {}
    for key in ("warn_after_ms", "critical_after_ms"):
        value = raw.get(key)
        tier[key] = None if value is None else _int(value, f"{event}.{key}", 0, MAX_MS)
    warn, critical = tier["warn_after_ms"], tier["critical_after_ms"]
    if warn is not None and critical is not None and warn > critical:
        raise Invalid("tier-order", "A warning can't come after critical", field=event)
    return tier


def validate_overrides(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The editor's overrides, checked: known events, real severities, sane numbers."""
    unknown = sorted(str(key) for key in set(raw) - set(SECTIONS))
    if unknown:
        raise Invalid("unknown-setting", f"Unknown setting: {unknown[0][:40]}", field=unknown[0])
    for section in SECTIONS:
        if raw.get(section) is not None and not isinstance(raw[section], Mapping):
            raise Invalid("shape", f"{section} is a set of named values", field=section)
    out: dict[str, Any] = {}
    tiers = raw.get("tiers") or {}
    fixed = raw.get("fixed") or {}
    for event in [*tiers, *fixed]:
        if not isinstance(event, str) or event not in EVENTS:
            raise Invalid("unknown-event", f"Unknown event: {event[:60]}", field=event)
    both = sorted(set(tiers) & set(fixed))
    if both:
        raise Invalid(
            "tier-and-fixed", "An event has tiers or a fixed severity, not both", field=both[0]
        )
    if tiers:
        out["tiers"] = {event: _tier(event, value) for event, value in tiers.items()}
    if fixed:
        for event, severity in fixed.items():
            if not isinstance(severity, str) or severity not in SEVERITIES:
                raise Invalid("severity", "Choose INFO, WARNING or CRITICAL", field=event)
        out["fixed"] = dict(fixed)
    if "escalation" in raw:
        escalation = raw["escalation"] or {}
        out["escalation"] = {
            "repeat_count": _int(escalation.get("repeat_count"), "repeat_count", 2, 50),
            "window_seconds": _int(escalation.get("window_seconds"), "window_seconds", 60, 7200),
        }
    if "gaze" in raw:
        corroborated = (raw["gaze"] or {}).get("critical_when_corroborated")
        if not isinstance(corroborated, bool):
            raise Invalid("gaze", "Say whether corroborated gaze may be critical", field="gaze")
        out["gaze"] = {"critical_when_corroborated": corroborated}
    if "nudges" in raw:
        nudges = raw["nudges"] or {}
        enabled = nudges.get("enabled")
        if not isinstance(enabled, bool):
            raise Invalid("nudges", "Say whether candidates are nudged", field="nudges")
        if not isinstance(nudges.get("min_severity"), str) or (
            nudges["min_severity"] not in NUDGE_SEVERITIES
        ):
            raise Invalid("severity", "Nudge from WARNING or CRITICAL", field="min_severity")
        out["nudges"] = {
            "enabled": enabled,
            "min_severity": nudges["min_severity"],
            "cooldown_seconds": _int(nudges.get("cooldown_seconds"), "cooldown_seconds", 10, 3600),
            "max_per_interview": _int(nudges.get("max_per_interview"), "max_per_interview", 0, 50),
        }
    return out


def _settings_view(stored: Mapping[str, Any] | None) -> dict[str, Any]:
    stored = stored or {}
    offered = stored.get("accommodations_offered")
    return {
        "overrides": dict(stored.get("overrides") or {}),
        # A saved kind that is no longer one (typed answers, ADR-0104) isn't offered.
        "accommodations_offered": [k for k in ACCOMMODATION_KINDS if k in offered]
        if isinstance(offered, list)
        else list(ACCOMMODATION_KINDS),
    }


async def get_settings(session: AsyncSession, organization_id: UUID) -> dict[str, Any]:
    row = await session.get(OrganizationSettings, organization_id)
    return _settings_view(row.proctoring if row is not None else None)


async def organization_overrides(session: AsyncSession, organization_id: UUID) -> dict[str, Any]:
    return dict((await get_settings(session, organization_id))["overrides"])


async def accommodations_offered(session: AsyncSession, organization_id: UUID) -> list[str]:
    offered = (await get_settings(session, organization_id))["accommodations_offered"]
    return [str(kind) for kind in offered]


async def set_settings(
    session: AsyncSession,
    actor: Actor,
    *,
    overrides: Mapping[str, Any],
    accommodations: Sequence[str],
) -> dict[str, Any]:
    checked = validate_overrides(overrides)
    unknown = [kind for kind in accommodations if kind not in ACCOMMODATION_KINDS]
    if unknown:
        raise Invalid(
            "unknown-kind", f"Unknown accommodation: {unknown[0][:40]}", field="accommodations"
        )
    row = await locked_settings(session, actor.organization_id)
    before = _settings_view(row.proctoring)
    after = {
        "overrides": checked,
        "accommodations_offered": [k for k in ACCOMMODATION_KINDS if k in set(accommodations)],
    }
    row.proctoring, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "proctoring.policy_changed",
        "organization",
        actor.organization_id,
        details={"before": before, "after": after},
    )
    return after


async def locked_settings(session: AsyncSession, organization_id: UUID) -> OrganizationSettings:
    """The organisation's settings row, made if missing (two first saves at once make one) and
    locked for the save, as `interviews.templates` does."""
    await session.execute(
        pg_insert(OrganizationSettings)
        .values(organization_id=organization_id)
        .on_conflict_do_nothing()
    )
    row = await session.scalar(
        select(OrganizationSettings)
        .where(OrganizationSettings.organization_id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFound("settings-not-found", "No settings for this organisation")
    return row


# --- app rules ------------------------------------------------------------------------------


def _rule_fields(
    action: str, match: str, value: str, category: str | None, conditions: Sequence[Any]
) -> list[dict[str, str]]:
    if action not in RULE_ACTIONS:
        raise Invalid("action", "Block or allow", field="action")
    if match not in RULE_MATCHES:
        raise Invalid(
            "match",
            "Match by name, path, publisher, signature, hash or window title",
            field="match",
        )
    if not value.strip() or len(value) > VALUE_MAX:
        raise Invalid("value", "Give the value to match", field="value")
    checked: list[dict[str, str]] = []
    for item in conditions:
        if not isinstance(item, Mapping) or item.get("match") not in RULE_MATCHES:
            raise Invalid("conditions", "Each condition matches one more field", field="conditions")
        condition_value = str(item.get("value") or "").strip()
        if not condition_value:
            raise Invalid("conditions", "Give each condition a value", field="conditions")
        checked.append({"match": str(item["match"]), "value": condition_value[:VALUE_MAX]})
    if action == "block":
        if not category:
            raise Invalid("category", "A blocking rule belongs to a category", field="category")
        if match == "name" and not any(c["match"] in IDENTIFYING for c in checked):
            raise Invalid(
                "name-alone",
                "A blocking rule can't match by name alone; add a path, publisher or signature",
                field="match",
            )
    return checked


async def list_rules(session: AsyncSession) -> Sequence[AppRule]:
    """The platform's rules and the organisation's own (row-level security keeps it to those)."""
    return (await session.scalars(select(AppRule).order_by(AppRule.created_at, AppRule.id))).all()


async def create_rule(
    session: AsyncSession,
    actor: Actor,
    *,
    action: str,
    match: str,
    value: str,
    label: str,
    category: str | None = None,
    conditions: Sequence[Any] = (),
    platform: bool = False,
) -> AppRule:
    checked = _rule_fields(action, match, value, category, conditions)
    if category is not None and await session.get(AppCategory, category) is None:
        raise Invalid("category", "Unknown category", field="category")
    rule = AppRule(
        organization_id=None if platform else actor.organization_id,
        category_key=category if action == "block" else None,
        action=action,
        match=match,
        value=value.strip(),
        conditions=checked,
        label=label.strip()[:LABEL_MAX] or value.strip()[:LABEL_MAX],
        enabled=True,
    )
    session.add(rule)
    await session.flush()
    await record(
        session,
        actor,
        "app_rule.created",
        "app_rule",
        rule.id,
        details={"action": action, "match": match, "value": rule.value, "platform": platform},
    )
    return rule


async def _own_rule(session: AsyncSession, rule_id: UUID, platform: bool) -> AppRule:
    rule = await session.get(AppRule, rule_id)
    if rule is None:
        raise NotFound("rule-not-found", "No such rule")
    if (rule.organization_id is None) != platform:
        raise Refused("platform-rule", "The platform's rules can't be changed here")
    return rule


async def update_rule(
    session: AsyncSession,
    actor: Actor,
    rule_id: UUID,
    *,
    enabled: bool | None = None,
    label: str | None = None,
    platform: bool = False,
) -> AppRule:
    rule = await _own_rule(session, rule_id, platform)
    if enabled is not None:
        rule.enabled = enabled
    if label is not None:
        rule.label = label.strip()[:LABEL_MAX] or rule.label
    await session.flush()
    await record(
        session,
        actor,
        "app_rule.updated",
        "app_rule",
        rule.id,
        details={"enabled": rule.enabled, "label": rule.label, "platform": platform},
    )
    return rule


async def delete_rule(
    session: AsyncSession, actor: Actor, rule_id: UUID, *, platform: bool = False
) -> None:
    rule = await _own_rule(session, rule_id, platform)
    details = {
        "action": rule.action,
        "match": rule.match,
        "value": rule.value,
        "platform": platform,
    }
    await session.delete(rule)
    await session.flush()
    await record(session, actor, "app_rule.deleted", "app_rule", rule_id, details=details)


# --- the platform's categories ----------------------------------------------------------------


def _platform(actor: Actor) -> None:
    if actor.organization_id != PLATFORM_ORGANIZATION_ID:
        raise Refused("platform-only", "Only the platform changes the catalogue")


async def list_categories(session: AsyncSession) -> Sequence[AppCategory]:
    return (await session.scalars(select(AppCategory).order_by(AppCategory.key))).all()


async def save_category(
    session: AsyncSession,
    actor: Actor,
    *,
    key: str,
    name: str,
    description: str,
    severity: str,
) -> AppCategory:
    _platform(actor)
    if severity not in ("WARNING", "CRITICAL"):
        raise Invalid("severity", "A category's hit is a WARNING or CRITICAL", field="severity")
    cleaned = key.strip().lower()
    if not CATEGORY_KEY.fullmatch(cleaned):
        raise Invalid("key", "Use lower-case letters, digits and underscores", field="key")
    category = await session.get(AppCategory, cleaned)
    created = category is None
    if category is None:
        category = AppCategory(key=cleaned)
        session.add(category)
    category.name = name.strip()[:LABEL_MAX] or cleaned
    category.description = description.strip()[:VALUE_MAX]
    category.severity = severity
    await session.flush()
    await record(
        session,
        actor,
        "app_category.created" if created else "app_category.updated",
        "app_category",
        None,
        details={"key": cleaned, "severity": severity},
    )
    return category


def rules_in_use(rules: Sequence[AppRule], key: str) -> int:
    return sum(1 for rule in rules if rule.category_key == key)
