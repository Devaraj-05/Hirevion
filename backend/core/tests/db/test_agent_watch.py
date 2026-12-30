"""An interview whose interviewer hasn't come (audit Q154; ADR-0166): LiveKit gives a dispatch to
nobody when every worker is full, and never looks at it again. So it is sent again until one
comes, and the candidate's time stands still meanwhile."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from redis.asyncio import Redis

from hirevion_core.db.session import Database
from hirevion_core.interview_session.agent_watch import InterviewerWatch
from hirevion_core.interview_session.conductor import AGENT_WAIT_SECONDS, WANTED_KEY, agent_key
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.lifecycle import By

from .test_conductor import (
    Answering,
    MakeOrganization,
    conductor,
    invited,
    prepare,
    start,
)
from .test_listening_conductor import AGENT

pytestmark = pytest.mark.db


class Moments(Answering):
    def forward(self, seconds: float) -> None:
        self.offset += timedelta(seconds=seconds)


async def begun(
    app_db: Database, valkey: Redis, make_hiring: Any, organization: Any
) -> tuple[Any, Any, FakeMedia, Moments]:
    await valkey.delete(WANTED_KEY)
    scene = await invited(app_db, make_hiring, organization)
    media, clock = FakeMedia(), Moments()
    cond = conductor(app_db, valkey, media, clock=clock)
    check, consent = await prepare(app_db, scene)
    await start(cond, scene, check, consent)
    return scene, cond, media, clock


async def test_nobody_was_free_so_the_interviewer_is_sent_again_and_the_clock_waits(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    scene, cond, media, clock = await begun(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    ids = (scene.organization_id, scene.interview_id)
    watch = InterviewerWatch(cond)
    full = (await cond.session_state(*ids)).remaining_seconds
    # A moment's patience: an interviewer needs some seconds to come.
    clock.forward(AGENT_WAIT_SECONDS - 1)
    assert await watch.run_once() == 0 and len(media.dispatches) == 1

    clock.forward(2)
    assert await watch.run_once() == 1 and len(media.dispatches) == 2
    view = await cond.session_state(*ids)
    assert view.interviewer_away and view.voice == "paused"
    assert view.remaining_seconds >= full - 5

    # Again and again, and it is still the start of the candidate's time.
    for sent in (3, 4, 5):
        clock.forward(60)
        await watch.run_once()
        assert len(media.dispatches) == sent
    # One comes, two minutes later.
    clock.forward(120)
    await valkey.set(agent_key(scene.interview_id), "job", ex=60)
    greeting = await cond.begin(*ids, by=AGENT)
    assert greeting.say and not greeting.view.interviewer_away
    assert greeting.view.remaining_seconds >= full - 5
    clock.forward(30)
    assert (await cond.session_state(*ids)).remaining_seconds < full - 25
    assert await watch.run_once() == 0 and len(media.dispatches) == 5
    assert await valkey.zcard(WANTED_KEY) == 0


async def test_one_that_is_on_its_way_isnt_sent_twice(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    scene, cond, media, clock = await begun(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    media.agent_coming = True
    clock.forward(AGENT_WAIT_SECONDS + 1)
    await InterviewerWatch(cond).run_once()
    assert len(media.dispatches) == 1
    # Slow to start is waiting too, so the clock stands still, and it is looked at again.
    view = await cond.session_state(scene.organization_id, scene.interview_id)
    assert view.interviewer_away
    assert await valkey.zcard(WANTED_KEY) == 1


async def test_a_crashed_interviewer_whose_place_nobody_takes_is_looked_for_too(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    scene, cond, media, clock = await begun(
        app_db, valkey, make_hiring, await make_organization("Acme")
    )
    ids = (scene.organization_id, scene.interview_id)
    await valkey.set(agent_key(scene.interview_id), "job", ex=60)
    await cond.begin(*ids, by=AGENT)
    await InterviewerWatch(cond).run_once()
    clock.forward(60)
    left = (await cond.session_state(*ids)).remaining_seconds
    await valkey.delete(agent_key(scene.interview_id))
    media.fail = True  # the media server is away as well: it is tried again, not forgotten
    assert not await cond.redispatch(*ids)
    media.fail = False
    clock.forward(AGENT_WAIT_SECONDS + 1)
    assert await InterviewerWatch(cond).run_once() == 1
    clock.forward(90)
    back = await cond.begin(*ids, by=AGENT)
    assert back.view.remaining_seconds >= left - 5


async def test_an_interview_that_ended_or_dropped_is_no_longer_looked_after(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    organization = await make_organization("Acme")
    scene, cond, media, clock = await begun(app_db, valkey, make_hiring, organization)
    ids = (scene.organization_id, scene.interview_id)
    clock.forward(AGENT_WAIT_SECONDS + 1)
    await InterviewerWatch(cond).run_once()
    full = (await cond.session_state(*ids)).remaining_seconds
    clock.forward(100)
    # The candidate's line drops while they wait: that time is given back all the same.
    assert await cond.interrupt(*ids, reason="candidate_left", by=By("system", "livekit"))
    view = await cond.session_state(*ids)
    assert not view.interviewer_away and view.remaining_seconds >= full - 5
    clock.forward(10)
    sent = len(media.dispatches)
    assert await InterviewerWatch(cond).run_once() == 0 and len(media.dispatches) == sent
    assert await valkey.zcard(WANTED_KEY) == 0
