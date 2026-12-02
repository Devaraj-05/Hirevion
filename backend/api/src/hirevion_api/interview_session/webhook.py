"""LiveKit's webhook (SP-09): the room tells the interview when the candidate leaves (an
interruption, under the resume policy) and when the agent leaves while the interview is still
running (a crash: another agent is dispatched and resumes from the checkpoint). The third eye's
phone coming and going, and Egress ending, go to the third eye's service (SP-13). Deliveries are
accepted only with LiveKit's signature over the body."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Literal
from uuid import UUID

from fastapi import Request
from redis.asyncio import Redis

from hirevion_api.deps import get_db, get_redis
from hirevion_api.interview_session.routes import conductor, media
from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_api.third_eye.routes import third_eye
from hirevion_core.access.errors import AccessError
from hirevion_core.interview_session.media import MediaControl, MediaError, MediaEvent
from hirevion_core.interviews.lifecycle import By
from hirevion_core.observability import signals
from hirevion_core.proctoring.service import ProctorEngine

log = logging.getLogger(__name__)
router = api_router(tags=["interview-session"])
BODY_MAX = 64 * 1024
# Each room's organisation, from the deliveries that carry the room's metadata.
ROOM_ORG_KEY = "hv:media:room-org:{interview}"
ROOM_ORG_TTL_SECONDS = 2 * 24 * 3600


@router.post("/livekit/webhook", status_code=204)
async def livekit_webhook(request: Request) -> None:
    """Room events from LiveKit, signed with the server's API secret."""
    control = media(request)
    if control is None:
        raise ProblemError(503, "media-unavailable", "No media server is configured")
    body = await request.body()
    if len(body) > BODY_MAX:
        raise ProblemError(413, "webhook-too-large", "Request too large")
    try:
        event = control.parse_webhook(
            body.decode("utf-8", "replace"), request.headers.get("authorization", "")
        )
    except MediaError as error:
        raise ProblemError(401, "webhook-invalid", "Request refused") from error
    signals().webrtc(event.kind)
    redis = get_redis(request)
    if event.interview_id is not None and event.organization_id is not None:
        await redis.set(
            ROOM_ORG_KEY.format(interview=event.interview_id),
            str(event.organization_id),
            ex=ROOM_ORG_TTL_SECONDS,
        )
    elif event.interview_id is not None and event.kind != "other":
        # LiveKit's track events carry the room's name but not its metadata.
        organization_id = await _room_organization(redis, control, event.interview_id)
        event = replace(event, organization_id=organization_id)
    if event.interview_id is None or event.organization_id is None:
        return
    runner = conductor(request)
    try:
        # Deliveries can be late or out of order: a candidate who is back isn't interrupted.
        if (
            event.kind == "candidate_left"
            and event.identity is not None
            and await control.candidate_present(event.interview_id, event.identity)
        ):
            return
        if event.kind in ("candidate_left", "room_finished"):
            await runner.interrupt(
                event.organization_id,
                event.interview_id,
                reason=event.kind,
                by=By("system", "livekit"),
                observed_at=event.at,
            )
        elif event.kind == "agent_left":
            await runner.redispatch(event.organization_id, event.interview_id)
        elif event.kind == "vision_left":
            # The third eye's vision agent crashed mid-interview (C7-1): send another.
            await runner.redispatch_vision(event.organization_id, event.interview_id)
        await _proctoring(request, event)
        await third_eye(request).on_media(event)
    except AccessError as error:
        # An interview that isn't there or can't change now: nothing to do, and LiveKit needn't
        # retry.
        log.info("LiveKit's %s for interview %s ignored: %s", event.kind, event.interview_id, error)


async def _room_organization(
    redis: Redis, control: MediaControl, interview_id: UUID
) -> UUID | None:
    """Remembered from an earlier delivery (the room may be closing), else LiveKit's metadata."""
    remembered = await redis.get(ROOM_ORG_KEY.format(interview=interview_id))
    if remembered is not None:
        return UUID(remembered.decode() if isinstance(remembered, bytes) else str(remembered))
    return await control.room_organization(interview_id)


TRACK_CHANNELS = {"camera": "camera", "microphone": "mic", "screen_share": "screen"}


async def _proctoring(request: Request, event: MediaEvent) -> None:
    """What the room shows about the candidate's devices is the proctoring engine's ground truth
    (SP-14): a track that goes away, or the candidate coming and going. The third eye's votes come
    from its service, which knows which phone is the interview's current one.
    Deliveries are idempotent: the engine keeps the newest view of each channel."""
    if event.interview_id is None or event.organization_id is None:
        return
    engine = ProctorEngine(get_db(request), get_redis(request))
    channel = TRACK_CHANNELS.get(event.track or "")
    if event.kind in ("track_published", "track_unpublished") and channel is not None:
        state: Literal["up", "down"] = "up" if event.kind == "track_published" else "down"
        await engine.observe(
            event.organization_id,
            event.interview_id,
            channel,
            "livekit",
            state,
            event.at,
        )
    elif event.kind in ("candidate_left", "candidate_joined", "room_finished"):
        await engine.wake(event.organization_id, event.interview_id)
