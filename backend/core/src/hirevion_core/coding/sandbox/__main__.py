"""The code runner, a program of its own (ADR-0141): `python -m hirevion_core.coding.sandbox`.

It needs Docker and Valkey, and nothing else: it has no database, no storage and no AI key, so
put it on a machine of its own in production. Settings, all optional: `HV_RUNNER_RUNTIME`
(`runsc` for gVisor), `HV_RUNNER_AT_ONCE`, `HV_RUNNER_IMAGES`, `HV_RUNNER_SECCOMP`,
`HV_RUNNER_PREFIX`, `HV_RUNNER_DOCKER` and `VALKEY_URL`'s usual parts.
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from contextlib import suppress
from functools import partial

from redis.asyncio import Redis

from hirevion_core.coding.sandbox.docker import SandboxSettings, languages, run_job, sweep
from hirevion_core.coding.sandbox.queue import RunnerService
from hirevion_core.settings import load_core_settings

log = logging.getLogger(__name__)


def settings_from(env: dict[str, str]) -> SandboxSettings:
    base = SandboxSettings()
    return SandboxSettings(
        docker=env.get("HV_RUNNER_DOCKER") or base.docker,
        images=env.get("HV_RUNNER_IMAGES") or base.images,
        prefix=env.get("HV_RUNNER_PREFIX") or base.prefix,
        runtime=env.get("HV_RUNNER_RUNTIME") or base.runtime,
        seccomp=env.get("HV_RUNNER_SECCOMP") or base.seccomp,
    )


async def serve(stop: asyncio.Event | None = None) -> None:
    stop = stop or asyncio.Event()
    sandbox = settings_from(dict(os.environ))
    left = await asyncio.to_thread(sweep, sandbox)
    if left:
        log.info("Removed %d containers an earlier runner left", left)
    loop = asyncio.get_running_loop()
    for name in ("SIGINT", "SIGTERM"):
        with suppress(NotImplementedError, AttributeError, ValueError):
            loop.add_signal_handler(getattr(signal, name), stop.set)
    redis = Redis.from_url(load_core_settings().valkey_url())
    service = RunnerService(
        redis,
        partial(run_job, sandbox),
        partial(languages, sandbox),
        at_once=int(os.environ.get("HV_RUNNER_AT_ONCE") or 2),
    )
    log.info("The code runner takes jobs (runtime: %s)", sandbox.runtime or "Docker's default")
    try:
        await service.run_forever(stop)
    finally:
        await redis.aclose()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    with suppress(KeyboardInterrupt):
        asyncio.run(serve())


if __name__ == "__main__":
    main()
