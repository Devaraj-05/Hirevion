"""Screening configuration, scheme 2 (PRD §17; C8-39, ADR-0097): the weights of the six scoring
categories, the evidence credits, the match-category thresholds, the policy for gate skills, and
blind mode. A job uses its own configuration if it has one, else the organisation's default, else
the built-in one. Each save is a new version; a result is reused only while what the
configuration says is the same."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access import UNSET, Unset
from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.models import ScreeningConfig
from hirevion_core.models.job import ON_FAIL

SCHEME = 2
CATEGORIES = ("must_have", "experience", "responsibilities", "projects", "education", "preferred")
# The owner's starting points (2026-12-10), to be calibrated in C8-41.
DEFAULT_WEIGHTS: dict[str, int] = {
    "must_have": 35,
    "experience": 25,
    "responsibilities": 15,
    "projects": 10,
    "education": 10,
    "preferred": 5,
}
DEFAULT_CREDITS: dict[str, float] = {
    "professional": 1.0,
    "internship": 0.85,
    "project": 0.7,
    "mentioned": 0.35,
    "related": 0.3,  # the most a related skill counts
    "implies": 0.25,  # the most an implied one counts
    "partial": 0.5,  # the most a partial verdict counts
    "below_minimum": 0.5,  # the most a skill shown below its minimum evidence counts
    "stale": 0.8,  # the factor for a skill last used more than five years ago
}
# Set on the dev split of the labelled scenarios (C8-41, ADR-0099): the categories that best
# match what each family calls for. The credits above kept their values there.
DEFAULT_THRESHOLDS: dict[str, float] = {
    "strong": 90,
    "good": 70,
    "partial": 35,
    "coverage": 0.4,  # below this share of criteria judged, the category is "review"
}
DEFAULT_POLICIES: dict[str, str] = {"gate_skills": "not_eligible"}


@dataclass(frozen=True, slots=True)
class Config:
    weights: dict[str, int]
    credits: dict[str, float]
    thresholds: dict[str, float]
    policies: dict[str, str]
    blind: bool
    version: int
    """0 for the built-in configuration."""
    inherited: bool
    """Whether a job uses the organisation's (or the built-in) configuration."""
    source: str
    """`job`, `organization` or `default`."""


def _config(row: ScreeningConfig, *, inherited: bool) -> Config:
    return Config(
        {**DEFAULT_WEIGHTS, **(row.weights or {})},
        {**DEFAULT_CREDITS, **(row.credits or {})},
        {**DEFAULT_THRESHOLDS, **(row.thresholds or {})},
        {**DEFAULT_POLICIES, **(row.policies or {})},
        row.blind,
        row.version,
        inherited,
        "organization" if row.job_id is None else "job",
    )


def built_in() -> Config:
    """The configuration of an organisation that never set one (a fresh copy each time)."""
    return Config(
        dict(DEFAULT_WEIGHTS),
        dict(DEFAULT_CREDITS),
        dict(DEFAULT_THRESHOLDS),
        dict(DEFAULT_POLICIES),
        True,
        0,
        True,
        "default",
    )


def fingerprint(settings: Config) -> str:
    """What screening depends on in a configuration, as a hash. Versions restart when a job's own
    configuration is reset, so a result is reused by what the configuration says, not by its
    version."""
    content = {
        "scheme": SCHEME,
        "weights": settings.weights,
        "credits": settings.credits,
        "thresholds": settings.thresholds,
        "policies": settings.policies,
        "blind": settings.blind,
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


async def _row(session: AsyncSession, job_id: UUID | None) -> ScreeningConfig | None:
    condition = (
        ScreeningConfig.job_id.is_(None) if job_id is None else ScreeningConfig.job_id == job_id
    )
    found: ScreeningConfig | None = await session.scalar(select(ScreeningConfig).where(condition))
    return found


async def effective(session: AsyncSession, job_id: UUID | None) -> Config:
    """The configuration that applies to `job_id` (None: the organisation's default)."""
    if job_id is not None:
        own = await _row(session, job_id)
        if own is not None:
            return _config(own, inherited=False)
    default = await _row(session, None)
    return _config(default, inherited=True) if default is not None else built_in()


# Validation


def _weights(weights: Mapping[str, Any]) -> dict[str, int]:
    unknown = set(weights) - set(CATEGORIES)
    if unknown:
        raise Invalid(
            "unknown-category", f"Unknown categories: {', '.join(sorted(unknown))}", field="weights"
        )
    cleaned: dict[str, int] = {}
    for name in CATEGORIES:
        value = weights.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            raise Invalid("invalid-weight", "Use whole numbers from 0 to 100", field="weights")
        cleaned[name] = value
    if sum(cleaned.values()) != 100:
        raise Invalid("weights-total", "The weights must add up to 100", field="weights")
    return cleaned


def _credits(credits: Mapping[str, Any], current: Mapping[str, float]) -> dict[str, float]:
    unknown = set(credits) - set(DEFAULT_CREDITS)
    if unknown:
        raise Invalid(
            "unknown-credit", f"Unknown credits: {', '.join(sorted(unknown))}", field="credits"
        )
    merged = {**DEFAULT_CREDITS, **current}
    for name, value in credits.items():
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
            raise Invalid("invalid-credit", "Use a number from 0 to 1", field="credits")
        merged[name] = round(float(value), 3)
    levels = [merged[name] for name in ("professional", "internship", "project", "mentioned")]
    if levels != sorted(levels, reverse=True):
        raise Invalid(
            "credits-order",
            "Work counts at least as much as an internship, a project, then a mention",
            field="credits",
        )
    return merged


def _thresholds(given: Mapping[str, Any], current: Mapping[str, float]) -> dict[str, float]:
    unknown = set(given) - set(DEFAULT_THRESHOLDS)
    if unknown:
        raise Invalid(
            "unknown-threshold",
            f"Unknown thresholds: {', '.join(sorted(unknown))}",
            field="thresholds",
        )
    merged = {**DEFAULT_THRESHOLDS, **current}
    for name, value in given.items():
        top = 1 if name == "coverage" else 100
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= top:
            raise Invalid("invalid-threshold", f"Use a number from 0 to {top}", field="thresholds")
        merged[name] = float(value) if name == "coverage" else int(value)
    if not merged["strong"] > merged["good"] > merged["partial"]:
        raise Invalid(
            "thresholds-order", "Strong is above good, and good above partial", field="thresholds"
        )
    return merged


def _policies(given: Mapping[str, Any], current: Mapping[str, str]) -> dict[str, str]:
    unknown = set(given) - set(DEFAULT_POLICIES)
    if unknown:
        raise Invalid("unknown-policy", "Unknown policy", field="policies")
    if given.get("gate_skills", "not_eligible") not in ON_FAIL:
        raise Invalid("invalid-policy", "Unknown policy for gate skills", field="policies")
    return {**DEFAULT_POLICIES, **current, **{k: str(v) for k, v in given.items()}}


async def save(
    session: AsyncSession,
    actor: Actor,
    job_id: UUID | None,
    *,
    weights: Mapping[str, Any] | Unset = UNSET,
    credits: Mapping[str, Any] | Unset = UNSET,
    thresholds: Mapping[str, Any] | Unset = UNSET,
    policies: Mapping[str, Any] | Unset = UNSET,
    blind: bool | Unset = UNSET,
) -> Config:
    """Saves the organisation's default (`job_id` None) or a job's own configuration, which
    starts from what the job used until now. Saving nothing changes nothing, and makes no
    configuration of its own. Credits, thresholds and policies change only those sent."""
    given = (weights, credits, thresholds, policies, blind)
    if all(isinstance(value, Unset) for value in given):
        return await effective(session, job_id)
    row = await _row(session, job_id)
    created = row is None
    if row is None:
        start = await effective(session, job_id)
        row = ScreeningConfig(
            organization_id=actor.organization_id,
            job_id=job_id,
            weights=dict(start.weights),
            credits=dict(start.credits),
            thresholds=dict(start.thresholds),
            policies=dict(start.policies),
            blind=start.blind,
            version=0,
        )
        session.add(row)

    def state(config: ScreeningConfig) -> tuple[Any, ...]:
        return (
            {**DEFAULT_WEIGHTS, **(config.weights or {})},
            {**DEFAULT_CREDITS, **(config.credits or {})},
            {**DEFAULT_THRESHOLDS, **(config.thresholds or {})},
            {**DEFAULT_POLICIES, **(config.policies or {})},
            config.blind,
        )

    before = state(row)
    if not isinstance(weights, Unset):
        row.weights = _weights(weights)
    if not isinstance(credits, Unset):
        row.credits = _credits(credits, row.credits or {})
    if not isinstance(thresholds, Unset):
        row.thresholds = _thresholds(thresholds, row.thresholds or {})
    if not isinstance(policies, Unset):
        row.policies = _policies(policies, row.policies or {})
    if not isinstance(blind, Unset):
        row.blind = blind
    if not created and state(row) == before:
        return _config(row, inherited=False)  # nothing changed: no new version, no re-screening
    row.version += 1
    row.updated_by = actor.user_id
    await session.flush()
    saved = _config(row, inherited=False)
    await record(
        session,
        actor,
        "screening.config_changed",
        "job" if job_id else "organization",
        job_id or actor.organization_id,
        details={
            "version": row.version,
            "weights": saved.weights,
            "credits": saved.credits,
            "thresholds": saved.thresholds,
            "policies": saved.policies,
            "blind": saved.blind,
        },
    )
    return saved


async def reset(session: AsyncSession, actor: Actor, job_id: UUID) -> Config:
    """Drops a job's own configuration, so it uses the organisation's default again."""
    dropped = await _row(session, job_id)
    await session.execute(delete(ScreeningConfig).where(ScreeningConfig.job_id == job_id))
    await record(
        session,
        actor,
        "screening.config_reset",
        "job",
        job_id,
        details=(
            None
            if dropped is None
            else {
                "version": dropped.version,
                "weights": dropped.weights,
                "credits": dropped.credits,
                "thresholds": dropped.thresholds,
                "policies": dropped.policies,
                "blind": dropped.blind,
            }
        ),
    )
    return await effective(session, job_id)
