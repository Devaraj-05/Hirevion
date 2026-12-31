"""Worker load for LiveKit dispatch.

LiveKit's default load is the whole machine's CPU use, so a busy host (or a developer's PC)
makes the worker look full and rooms silently get no agent. Load here is the share of
sessions in use instead, which makes dispatch predictable; SP-09 sizes `max_sessions` from
load tests.

LiveKit's server has a limit of its own: a worker above 70% load is offered nothing, although it
says it has room (`agents.target_load`, 0.7 by default). A worker of ten places got seven
interviews that way (load test of 2026-12-31). So a full worker reports less than that, and takes
that for full itself.
"""

from __future__ import annotations

from collections.abc import Callable, Sized
from typing import Protocol

# How long an agent that was told to stop waits for its running interviews (LiveKit's default is
# an hour). The longest interview is 90 minutes, and a candidate may come back once after a
# dropped line. Kubernetes waits a little longer than this (infra/k8s/base/agents.yaml).
DRAIN_SECONDS = 140 * 60

FULL_LOAD = 0.65
"""What a worker reports when every place is taken."""
LOAD_THRESHOLD = 0.649
"""From this load on the worker takes nothing (`AgentServer(load_threshold=…)`): a little less,
because the library adds up the places it has just promised, and sums of fractions are rounded."""


class _HasJobs(Protocol):
    @property
    def active_jobs(self) -> Sized: ...


def session_load(max_sessions: int) -> Callable[[_HasJobs], float]:
    """A `load_fnc` that grows with each session, up to `FULL_LOAD` at `max_sessions`. It goes
    with `LOAD_THRESHOLD`."""

    def load(server: _HasJobs) -> float:
        return FULL_LOAD * min(1.0, len(server.active_jobs) / max_sessions)

    return load
