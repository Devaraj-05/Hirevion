"""The operations' health and the alerting's heartbeat (audit Q156, Q158, Q159; ADR-0139)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from redis.asyncio import Redis

from hirevion_api.platform_admin import judge_operations
from hirevion_core.alerting import HEARTBEAT_KEY, AlertSettings, last_heartbeat

NOW = datetime(2026, 12, 23, 9, tzinfo=UTC)


def figures(**changed: Any) -> dict[str, Any]:
    return {
        "unpriced_calls_day": 0,
        "unpriced_models": [],
        "backup_at": NOW - timedelta(hours=12),
        "backup_seconds": 30.0,
        "backup_failed_at": None,
        "restore_test_at": NOW - timedelta(hours=11),
        "restore_test_seconds": 41.2,
        "restore_test_failed_at": None,
        **changed,
    }


def judged(**changed: Any) -> dict[str, tuple[str, str]]:
    return {c.name: (c.state, c.detail) for c in judge_operations(figures(**changed), NOW)}


def test_good_operations_say_when_the_last_restore_worked() -> None:
    found = judged()
    assert found["ai_prices"] == ("ok", "every call has a price")
    assert found["backups"] == ("ok", "last good one 12 h ago, restore tested 11 h ago in 41 s")


def test_a_model_without_a_price_is_named() -> None:
    state, detail = judged(unpriced_calls_day=3, unpriced_models=["new-model"])["ai_prices"]
    assert state == "degraded" and "3 calls" in detail and "new-model" in detail


def test_missing_late_and_unrestorable_backups_are_said() -> None:
    assert judged(backup_at=None)["backups"] == ("degraded", "no backup yet")
    assert judged(backup_at=NOW - timedelta(hours=27))["backups"][0] == "down"
    never = judged(restore_test_at=None, restore_test_seconds=None)["backups"]
    assert never[0] == "degraded" and "never tested" in never[1]
    failed = judged(restore_test_failed_at=NOW - timedelta(hours=1))["backups"]
    assert failed[0] == "degraded" and "failed" in failed[1]
    # A failure before the last good test is over.
    assert judged(restore_test_failed_at=NOW - timedelta(days=2))["backups"][0] == "ok"


@pytest.mark.db
async def test_a_heartbeat_is_believed_for_its_token_only(
    api: FastAPI, client_for: Callable[[FastAPI], AsyncClient], valkey: Redis
) -> None:
    client = client_for(api)
    await valkey.delete(HEARTBEAT_KEY)
    api.state.alerts = AlertSettings(heartbeat_token=SecretStr("shared"))
    for header in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic shared"}):
        refused = await client.post("/api/v1/alerts/heartbeat", json={}, headers=header)
        assert refused.status_code == 401
    assert await last_heartbeat(valkey) is None
    good = {"Authorization": "Bearer shared"}
    assert (await client.post("/api/v1/alerts/heartbeat", headers=good)).status_code == 204
    assert await last_heartbeat(valkey) is not None
    # Without a token set, nothing is believed, not even an empty one.
    api.state.alerts = AlertSettings(heartbeat_token=SecretStr(""))
    empty = await client.post("/api/v1/alerts/heartbeat", headers={"Authorization": "Bearer "})
    assert empty.status_code == 401
    await valkey.delete(HEARTBEAT_KEY)
