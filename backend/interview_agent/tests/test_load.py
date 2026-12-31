"""How a worker's places reach LiveKit: every one of them is used, and none twice."""

from types import SimpleNamespace
from typing import Any

import pytest
from livekit.agents import AgentServer

from hirevion_interview_agent.load import LOAD_THRESHOLD, session_load

OFFERED_BELOW = 0.7
"""LiveKit's server gives a worker with more load than this no work, whatever the worker says of
itself (`agents.target_load`; livekit-server 1.13)."""


def server_with(sessions: int, promised: int = 0, places: int = 4) -> Any:
    """The agent library's own rule for whether it takes another job. `promised`: accepted a
    moment ago, and not among its jobs yet."""
    server = SimpleNamespace(
        active_jobs=[object()] * sessions,
        _reserved_slots=promised,
        _load_threshold=LOAD_THRESHOLD,
        _num_idle_processes=places,
        _devmode=False,
        _draining=False,
        _closed=False,
        _simulation=False,
    )
    server._worker_load = session_load(places)(server)
    server._get_effective_load = lambda: AgentServer._get_effective_load(server)
    return server


def takes_another(server: Any) -> bool:
    return AgentServer._is_available(server)


def test_an_idle_worker_has_no_load_and_more_interviews_are_more_load() -> None:
    loads = [session_load(4)(server_with(sessions)) for sessions in range(5)]
    assert loads[0] == 0.0
    assert loads == sorted(set(loads))
    assert session_load(4)(server_with(9)) == loads[-1]


@pytest.mark.parametrize("places", [1, 2, 3, 4, 7, 10, 25, 100])
def test_every_place_is_offered_and_taken(places: int) -> None:
    for sessions in range(places):
        server = server_with(sessions, places=places)
        assert server._worker_load < OFFERED_BELOW, f"{sessions} of {places}: never offered"
        assert takes_another(server), f"{sessions} of {places}: refused"
    assert not takes_another(server_with(places, places=places))


@pytest.mark.parametrize("places", [2, 3, 4, 7, 10, 25, 100])
def test_the_last_place_is_promised_once(places: int) -> None:
    for sessions in range(1, places):
        left = places - sessions
        assert takes_another(server_with(sessions, promised=left - 1, places=places))
        assert not takes_another(server_with(sessions, promised=left, places=places))
