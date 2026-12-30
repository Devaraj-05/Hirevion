"""The programs of `hv whole-path` (audit Q45): each is the real one, started with the run's own
settings only, and each ends itself when the run is over (`simulator.child`).

    python -m hirevion_devcli.whole_path_part api PORT | agent | runner

No developer's `.env` is read: that is switched off before anything of the product is imported."""

from __future__ import annotations

import sys
from typing import Any

import hirevion_core.settings as core_settings


def own_settings_only() -> None:
    """Every settings class asks this function where the repository's `.env` is."""
    patched: Any = core_settings
    patched.repo_env_file = lambda: None


def api(port: int) -> None:
    """The API with its workers. Only the AI vendor's answers are made up."""
    import uvicorn
    from hirevion_api import ratelimit

    from .whole_path_set import answer_as_the_vendor

    answer_as_the_vendor()
    # One PC runs everything here, the browser too. A sign-in that waits a second for Valkey is
    # slow, not wrong: production's quarter of a second would refuse it. The limits stay the same.
    ratelimit.BUDGET_SECONDS = 5.0
    uvicorn.run("hirevion_api.main:app", host="127.0.0.1", port=port, access_log=False)


def agent() -> None:
    """The interviewer, whose speech vendors are the load test's stand-ins (`load_vendors`)."""
    from hirevion_voice_bench import load_agent

    sys.argv = ["load_agent", "start"]
    load_agent.main()


def runner() -> None:
    from hirevion_core.coding.sandbox.__main__ import main

    main()


if __name__ == "__main__":
    own_settings_only()
    from hirevion_interview_simulator.child import Notes

    role, *rest = sys.argv[1:]
    if role != "agent":  # it keeps notes of its own
        Notes.of_this_process(role)
    if role == "api":
        api(int(rest[0]))
    else:
        {"agent": agent, "runner": runner}[role]()
