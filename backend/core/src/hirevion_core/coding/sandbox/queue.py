"""The queue between the product and the code runner (ADR-0141).

The product puts a job in Valkey and waits for its answer; the runner takes it. Nothing else
reaches the runner: it listens on no port. It says every few seconds that it is there and which
languages it has, so a job for a runner that is away is "not run" at once, and an interview never
waits for one. A job nobody took in time is thrown away.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from contextlib import suppress
from typing import Protocol, cast

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from hirevion_core.coding.sandbox.jobs import Job, RunResult, not_run

log = logging.getLogger(__name__)

PREFIX = "hv:code"
NOW, LATER = f"{PREFIX}:now", f"{PREFIX}:later"
"""Two lists: what a candidate waits for goes before the tests of a submitted answer."""
ALIVE = f"{PREFIX}:runner"
ALIVE_SECONDS = 20
QUEUE_MAX = 200
RESULT_SECONDS = 120
RESULT_MAX = 12 * 1024 * 1024
EXAMPLES_WAIT = 25.0
"""How long a candidate waits for their examples before the answer is "not run"."""
TESTS_WAIT = 240.0


class CodeRunner(Protocol):
    async def run(self, job: Job, *, wait: float) -> RunResult: ...


class NoRunner:
    """Where no runner is set up: nothing is ever run, and everything says so."""

    async def run(self, job: Job, *, wait: float) -> RunResult:
        return not_run("runner_away")


class QueueRunner:
    """The product's side."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def languages(self) -> list[str]:
        """What the runner can run now; nothing when it is away."""
        try:
            told = await self._redis.get(ALIVE)
            return [str(item) for item in json.loads(told)] if told else []
        except (RedisError, OSError, ValueError):
            return []

    async def run(self, job: Job, *, wait: float) -> RunResult:
        """The job's result, or why there is none. It never raises: an outage of the runner is
        "not run", and it must not stop an interview or an evaluation."""
        try:
            told = await self._redis.get(ALIVE)
            if not told:
                return not_run("runner_away")
            if job.language not in json.loads(told):
                return not_run("language")
            lane = NOW if job.urgent else LATER
            if int(await self._redis.llen(lane)) >= QUEUE_MAX:  # type: ignore[misc]
                return not_run("busy")
            job = job.model_copy(update={"expires_at": time.time() + wait})
            await self._redis.lpush(lane, job.model_dump_json())  # type: ignore[misc]
            return await self._answer(job, wait)
        except (RedisError, OSError, ValueError):
            log.warning("The code runner's queue can't be used", exc_info=True)
            return not_run("runner_away")

    async def _answer(self, job: Job, wait: float) -> RunResult:
        until = time.monotonic() + wait
        while (left := until - time.monotonic()) > 0:
            # Short waits, so a client's socket timeout can't cut one off.
            found = await self._redis.blpop([f"{PREFIX}:result:{job.id}"], timeout=min(2, left))  # type: ignore[misc]
            if found:
                result = RunResult.model_validate_json(found[1])
                # What the runner says is checked against what was asked.
                if result.status == "ran" and len(result.cases) != len(job.cases):
                    return not_run("runner_error")
                return result
        return not_run("busy")


class RunnerService:
    """The runner's side: takes jobs until it is stopped, a few at a time."""

    def __init__(
        self,
        redis: Redis,
        execute: Callable[[Job], RunResult],
        languages: Callable[[], list[str]],
        *,
        at_once: int = 2,
    ) -> None:
        self._redis = redis
        self._execute = execute
        self._languages = languages
        self._at_once = max(1, at_once)

    async def _say_alive(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                known = await asyncio.to_thread(self._languages)
                if known:
                    await self._redis.set(ALIVE, json.dumps(known), ex=ALIVE_SECONDS)
                else:
                    log.warning("There are no images to run code in: build them first")
            except (RedisError, OSError):
                log.warning("The code runner can't say that it is there", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), ALIVE_SECONDS / 4)
        with suppress(RedisError, OSError):
            await self._redis.delete(ALIVE)

    async def take(self) -> bool:
        """One job from the queue, run and answered; False when there was none."""
        found = await self._redis.brpop([NOW, LATER], timeout=1)  # type: ignore[misc]
        if not found:
            return False
        try:
            job = Job.model_validate_json(cast(bytes, found[1]))
        except ValidationError:
            log.warning("A job for the code runner couldn't be read")
            return True
        if job.expires_at and job.expires_at < time.time():
            return True
        try:
            result = await asyncio.to_thread(self._execute, job)
        except Exception:
            log.exception("A run failed")
            result = not_run("runner_error")
        body = result.model_dump_json()
        if len(body) > RESULT_MAX:
            body = not_run("runner_error").model_dump_json()
        key = f"{PREFIX}:result:{job.id}"
        await self._redis.rpush(key, body)  # type: ignore[misc]
        await self._redis.expire(key, RESULT_SECONDS)
        return True

    async def _work(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.take()
            except (RedisError, OSError):
                log.warning("The code runner can't reach its queue", exc_info=True)
                await asyncio.sleep(2)

    async def run_forever(self, stop: asyncio.Event) -> None:
        await asyncio.gather(
            self._say_alive(stop), *(self._work(stop) for _ in range(self._at_once))
        )
