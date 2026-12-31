"""The real interview agent, with stand-ins for its vendors, for `hv load-interviews` (audit
Q154): `hirevion_interview_agent.agent.main()` as production starts it, with its real plugins
pointed at `load_vendors` and the mock AI given a model's delays (`load_ai`).

    python -m hirevion_voice_bench.load_agent start"""

from __future__ import annotations

import os
from functools import cache, partial
from typing import Any

from livekit.agents import AgentServer, AgentSession, JobContext, get_job_context

from hirevion_interview_agent import agent, speech
from hirevion_interview_agent.bridge import InterviewBridge
from hirevion_interview_simulator.child import Notes

from .load_ai import slow_ai

VENDORS = "HV_LOAD_VENDORS"
"""Where the stand-in answers (`http://127.0.0.1:port/v1`)."""

_entrypoint = agent.entrypoint
_say = AgentSession.say
_heard = InterviewBridge.heard


@cache
def notes() -> Notes:
    """Once per process: on Linux every interview has a process of its own, on Windows they
    share the worker's."""
    return Notes.of_this_process("agent")


def stand_in() -> None:
    """No call leaves this machine: the vendors are the stand-in, and the developer's own `.env`
    isn't read."""
    at = speech.Vendors(elevenlabs=os.environ[VENDORS], deepgram=os.environ[VENDORS])
    patched: Any = agent
    patched.build_voice = partial(speech.build_voice, at=at)
    patched.build_hearing = partial(speech.build_hearing, at=at)
    patched.build_ai = slow_ai
    patched.repo_env_file = lambda: None
    session_class: Any = AgentSession
    session_class.say = say
    bridge_class: Any = InterviewBridge
    bridge_class.heard = heard


def say(session: Any, text: Any, **options: Any) -> Any:
    """What the interviewer says, and when it was over: a run whose checks fail is read from it."""
    interview, _ = agent.job_ids(get_job_context().job.metadata)
    handle = _say(session, text, **options)
    notes().note("says", interview=str(interview), speech=handle.id, text=str(text))
    handle.add_done_callback(
        lambda one: notes().note(
            "says_over", interview=str(interview), speech=one.id, cut=one.interrupted
        )
    )
    return handle


async def heard(bridge: InterviewBridge, text: str, **about: Any) -> Any:
    notes().note(
        "takes",
        interview=str(bridge.interview_id),
        text=text,
        timed=about.get("timed"),
        unheard=about.get("unheard"),
    )
    return await _heard(bridge, text, **about)


async def entrypoint(ctx: JobContext) -> None:
    stand_in()
    interview, _ = agent.job_ids(ctx.job.metadata)
    notes().note("job", interview=str(interview), worker=os.environ["HV_LOAD_WORKER"])
    try:
        await _entrypoint(ctx)
    finally:
        notes().note("job_over", interview=str(interview), worker=os.environ["HV_LOAD_WORKER"])


def main() -> None:
    notes()
    stand_in()
    patched: Any = agent
    patched.entrypoint = entrypoint
    # Several workers share this machine; in production each has its own, and the usual port.
    patched.AgentServer = partial(AgentServer, host="127.0.0.1", port=0)
    agent.main()


if __name__ == "__main__":
    # By its real name, so that a job's own process finds the entrypoint again.
    from hirevion_voice_bench import load_agent

    load_agent.main()
