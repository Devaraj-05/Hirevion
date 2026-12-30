"""The alerting's heartbeat (ADR-0139): Grafana's always-firing rule posts here every couple of
minutes, and the workers tell people when it stops (`hirevion_core.alerting`)."""

from __future__ import annotations

from fastapi import Request

from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_core.alerting import AlertSettings, heartbeat_allowed, note_heartbeat

router = api_router(tags=["alerts"])


@router.post("/alerts/heartbeat", status_code=204)
async def alerting_heartbeat(request: Request) -> None:
    """Believed for the token it shares with Grafana; nothing of the body is read or kept."""
    settings: AlertSettings = request.app.state.alerts
    if not heartbeat_allowed(settings, request.headers.get("Authorization", "")):
        raise ProblemError(401, "invalid-token", "Not accepted", "This heartbeat isn't known.")
    await note_heartbeat(request.app.state.redis)
