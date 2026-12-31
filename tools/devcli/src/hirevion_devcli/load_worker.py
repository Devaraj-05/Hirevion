"""The background worker of `hv load-interviews` (audit Q154): the real one, which also writes
down what it uses and ends with the run.

    python -m hirevion_devcli.load_worker"""

from __future__ import annotations

import asyncio

from hirevion_core.mail.runner import run_workers
from hirevion_core.settings import load_core_settings
from hirevion_interview_simulator.child import Notes


async def main() -> None:
    await run_workers(load_core_settings(), asyncio.Event())


if __name__ == "__main__":
    Notes.of_this_process("worker")
    asyncio.run(main())
