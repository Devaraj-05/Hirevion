"""Whose copy of the analytics is whose (audit Q153; ADR-0137)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from redis.asyncio import Redis

from hirevion_core.access.scope import ResourceScope
from hirevion_core.analytics.cache import keep, kept, key_of, reader_of
from hirevion_core.dashboard import DashboardFilters

ORG, USER = uuid4(), uuid4()
ALL = ResourceScope(USER, organization_wide=True, team_ids=frozenset())
LIMITS = {"reviewer_only": None, "candidates": True, "proctoring": True, "baseline_minutes": 6}
NO_FILTER = DashboardFilters()


def key(
    *,
    name: str = "summary",
    org: UUID = ORG,
    change: int = 7,
    scope: ResourceScope = ALL,
    reviewer: UUID | None = None,
    filters: DashboardFilters = NO_FILTER,
    limits: dict[str, Any] = LIMITS,
) -> str:
    reader = reader_of(scope, reviewer)
    return key_of(name, org, change, reader=reader, filters=filters, limits=limits)


def test_everyone_who_sees_everything_shares_a_copy() -> None:
    assert key() == key(scope=replace(ALL, user_id=uuid4()))


@pytest.mark.parametrize(
    "other",
    [
        {"name": "score-validity"},
        {"org": uuid4()},
        {"change": 8},
        {"scope": ResourceScope(USER, organization_wide=False, team_ids=frozenset())},
        {"scope": ResourceScope(USER, organization_wide=False, team_ids=frozenset({uuid4()}))},
        {"reviewer": USER},
        *({"limits": {**LIMITS, k: v}} for k, v in (("candidates", False), ("proctoring", False))),
        {"limits": {**LIMITS, "baseline_minutes": 7}},
        *(
            {"filters": replace(NO_FILTER, **{field: uuid4()})}
            for field in ("recruiter_id", "team_id", "job_id", "department_id")
        ),
        *(
            {"filters": replace(NO_FILTER, **{field: datetime(2026, 12, 1, tzinfo=UTC)})}
            for field in ("date_from", "date_to")
        ),
        {"filters": replace(NO_FILTER, interview_status="completed")},
        {"filters": replace(NO_FILTER, candidate_status="selected")},
    ],
)
def test_whatever_changes_the_figures_changes_the_key(other: dict[str, Any]) -> None:
    assert key(**other) != key()


def test_two_people_with_limits_never_share_a_copy() -> None:
    teams = frozenset({uuid4(), uuid4()})
    one = ResourceScope(USER, organization_wide=False, team_ids=teams)
    assert key(scope=one) != key(scope=replace(one, user_id=uuid4()))
    assert key(scope=one) != key(scope=replace(one, team_ids=frozenset(list(teams)[:1])))
    assert key(scope=one) == key(scope=replace(one, team_ids=frozenset(sorted(teams))))
    assert key(reviewer=USER) != key(reviewer=uuid4())


async def test_without_the_store_the_figures_are_simply_counted() -> None:
    nobody = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    try:
        await keep(nobody, "k", b"{}")
        assert await kept(nobody, "k") is None
    finally:
        await nobody.aclose()
