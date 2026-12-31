"""`hv load-interviews` (audit Q154): how many interviews can run at once, and what they need.

Two kinds of run, which are never mixed in one figure:

- **with sound**: a LiveKit of its own, the real interview agent (`load_agent`), a stand-in for
  the speech vendors (`load_vendors`), the mock AI with a model's delays, and candidates who
  speak into their microphones (`load_candidates`);
- **conversation only**: the same conductor, database, Valkey and mock AI with no sound at all
  (`load_talk`), for the levels a small PC can't hold with sound.

Everything runs on free ports with its own containers (`hv-audit-load-*`), costs nothing and is
removed at the end. The run watches the machine's free memory and stops before it is used up.
Each process it starts ends itself when the run's file is gone (`simulator.child`), so an error,
Ctrl+C or a killed run leaves none behind; containers a killed run left are removed by the next.
`load_figures` turns the notes into figures, checks and the report."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from pydantic import SecretStr
from sqlalchemy import select, text

from hirevion_core.analytics.validity import HELD
from hirevion_core.db.migrate import migrate
from hirevion_core.db.session import Database, create_database
from hirevion_core.identity.bootstrap import seed_email, seed_identity
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.models import User
from hirevion_interview_simulator.child import ALIVE, read_notes
from hirevion_interview_simulator.child import FOLDER as NOTES_FOLDER
from hirevion_interview_simulator.load_part import Part, write_parts
from hirevion_interview_simulator.seed import seed_interview

from . import pc
from .envfile import generate_local_secrets
from .load_figures import (
    CONVERSATION_ONLY,
    MB,
    WITH_SOUND,
    Level,
    Next,
    Outcome,
    container_total,
    container_use,
    level_figures,
    log_warnings,
    plateau,
    turns_of,
)
from .throwaway import (
    COMPOSE,
    Docker,
    StackError,
    Stores,
    answers,
    clean_up,
    compose_image,
    core_settings,
    must,
    run_docker,
    start_stores,
    wait_until,
)

NAME = "hv-audit-load"
LIVEKIT = f"{NAME}-lk"
FOLDER = Path(".ci-local/load-interviews")
ORIGIN = "http://app.hirevion.localhost:3000"
MEMORY_FLOOR = 1.2 * 2**30
"""With less than this free, the run stops: Windows would start to swap, and take the owner's
other programs with it."""
LEVELS = (10, 25, 50)
CANDIDATES_EACH = 12
"""Simulated candidates in one process: more, and their own delays would be measured."""
START_EVERY = 1.0
"""Seconds between two candidates pressing Start."""
WARM_UP_SECONDS = 6.0
"""How long the processes stand idle before the first candidate, to see what they use then."""
DROPS_EVERY = 5
"""One candidate in five loses the connection once."""
NEXT_SECONDS = 20.0
"""How long the interview after the last planned one goes on, once it has its interviewer."""
SPARE_SECONDS = 240.0
"""How much longer than planned a level may take before it is cut short."""
NEXT_PATIENCE_SECONDS = 120.0
"""How long after the others' end the waiting candidate may still get an interviewer."""


@dataclass(frozen=True, slots=True)
class Options:
    levels: tuple[int, ...] = LEVELS
    sound: bool = True
    minutes: float = 3.0
    """How long each candidate answers questions; the greeting and the goodbye come on top."""
    sessions: int = 10
    """Interviews one agent worker takes (`HV_AGENT_MAX_SESSIONS`)."""
    seed: int = 154


def levels_of(text: str) -> tuple[int, ...]:
    """`10,25,50`: from the smallest up, because a run stops at the first the PC can't hold."""
    found = [one.strip() for one in text.split(",") if one.strip()]
    if not found or not all(one.isdecimal() and 1 <= int(one) <= 500 for one in found):
        raise ValueError("levels are numbers from 1 to 500 with commas between, like 10,25,50")
    return tuple(sorted({int(one) for one in found}))


@dataclass(frozen=True, slots=True)
class Ports:
    postgres: int
    valkey: int
    api: int
    vendors: int
    signal: int
    media_tcp: int
    media_udp: int
    no_stun: int
    """Where nothing answers (see `livekit_config`)."""


def free_ports(lan: str) -> Ports:
    """Ports nobody uses now, all held until each is known, so that none is given twice."""
    held: list[socket.socket] = []

    def take(kind: socket.SocketKind, address: str) -> int:
        one = socket.socket(socket.AF_INET, kind)
        held.append(one)
        one.bind((address, 0))
        return int(one.getsockname()[1])

    try:
        tcp = [take(socket.SOCK_STREAM, "127.0.0.1") for _ in range(6)]
        udp = [take(socket.SOCK_DGRAM, lan) for _ in range(2)]
    finally:
        for one in held:
            one.close()
    return Ports(*tcp, *udp)


def own_address() -> str:
    """This PC's address on its network: WebRTC sends from there, and on Windows that can't reach
    127.0.0.1. Connecting a UDP socket sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError as error:
            raise StackError(
                "With sound, this PC has to be on a network (Wi-Fi or cable)"
            ) from error
        return str(probe.getsockname()[0])


def livekit_config(ports: Ports, lan: str, key: str, secret: str) -> dict[str, Any]:
    return {
        "port": ports.signal,
        "rtc": {
            "udp_port": ports.media_udp,
            # Not published: the sound goes over UDP, as it does for nearly everybody.
            "tcp_port": ports.media_tcp,
            "node_ip": lan,
            "use_external_ip": False,
            # Without one, LiveKit sends people to a public server to learn their address. It must
            # never be the media port itself: WebRTC takes everything from its STUN server's
            # address for an answer to that, and drops the call's packets.
            "stun_servers": [f"127.0.0.1:{ports.no_stun}"],
        },
        "keys": {key: secret},
        "webhook": {
            "api_key": key,
            "urls": [f"http://host.docker.internal:{ports.api}/api/v1/livekit/webhook"],
        },
        "logging": {"level": "info"},
    }


def environment(
    base: Mapping[str, str],
    values: Mapping[str, str],
    stores: Stores,
    ports: Ports,
    options: Options,
    livekit: tuple[str, str],
) -> dict[str, str]:
    """Every process's environment. Each value is set, because a developer's own `.env` would fill
    in whatever is missing; what this shell has set of LiveKit's or a vendor's is left out."""
    core = core_settings(values, stores)
    key, secret = livekit
    vendors = ("LIVEKIT_", "DEEPGRAM_", "ELEVENLABS_", "ELEVEN_", "OPENAI_", "GEMINI_", "GOOGLE_")
    others = ("OPENROUTER_", "HV_", "POSTGRES_", "VALKEY_", "AZURE_", "OTEL_")
    media = f"ws://127.0.0.1:{ports.signal}"
    return {
        **{name: one for name, one in base.items() if not name.startswith((*vendors, *others))},
        **{name: values[name] for name in generate_local_secrets()},
        "HV_ENVIRONMENT": "development",
        "POSTGRES_HOST": core.postgres_host,
        "POSTGRES_PORT": str(core.postgres_port),
        "POSTGRES_DB": core.postgres_db,
        "POSTGRES_USER": core.postgres_user,
        "VALKEY_HOST": core.valkey_host,
        "VALKEY_PORT": str(core.valkey_port),
        # No file is stored: nothing answers there.
        "AZURE_STORAGE_ACCOUNT": "devstoreaccount1",
        "AZURE_STORAGE_ENDPOINT": "http://127.0.0.1:9/devstoreaccount1",
        "HV_WEB_ORIGIN": ORIGIN,
        "HV_API_ALLOWED_ORIGINS": ORIGIN,
        "HV_API_RUN_WORKERS": "false",
        # Every candidate comes from this one address.
        "HV_API_IP_RATE_LIMIT": "1000000",
        "HV_AI_PROFILE": "mock",
        "HV_HIBP_ENABLED": "false",
        "HV_SMTP_HOST": "127.0.0.1",
        "HV_SMTP_PORT": "9",
        "HV_DOCUMENTS_SCAN": "false",
        "LIVEKIT_URL": media,
        "LIVEKIT_API_KEY": key,
        "LIVEKIT_API_SECRET": secret,
        "HV_LIVEKIT_PUBLIC_URL": media,
        "HV_MEDIA_BACKEND": "livekit" if options.sound else "fake",
        # Recording has a server of its own (docs/runbooks/load-testing.md counts it apart).
        "HV_EGRESS_OUTPUT": "off",
        "HV_AGENT_MAX_SESSIONS": str(options.sessions),
        # The speech vendors are `load_vendors`, on this PC.
        "DEEPGRAM_API_KEY": "stand-in",
        "ELEVENLABS_API_KEY": "stand-in",
        "HV_TTS_PROVIDER": "elevenlabs",
        "HV_STT_BACKUP": "elevenlabs",
        "OTEL_SDK_DISABLED": "true",
        "NO_PROXY": "127.0.0.1,localhost",
        "PYTHONUTF8": "1",
    }


def parts_of(
    interviews: Sequence[tuple[str, str]], organization: str, password: str, options: Options
) -> list[Part]:
    """What each candidate does; `interviews` are the ids and the sign-in emails."""
    return [
        Part(
            interview=interview,
            organization=organization,
            email=email,
            password=password,
            seed=options.seed * 1000 + number,
            after=WARM_UP_SECONDS + number * START_EVERY,
            seconds=options.minutes * 60,
            drops=number % DROPS_EVERY == 1,
        )
        for number, (interview, email) in enumerate(interviews)
    ]


def groups(parts: Sequence[Part], size: int) -> list[list[Part]]:
    """Dealt out like cards, so that every process starts and ends with the others."""
    count = math.ceil(len(parts) / size)
    return [list(parts[number::count]) for number in range(count)]


class Full(Exception):
    """Less memory is free than the run leaves to the PC."""


class Alive:
    """Keeps the files fresh that the run's processes watch: when one is gone, they end."""

    def __init__(self) -> None:
        self._files: set[Path] = set()
        self._over = threading.Event()
        self._thread = threading.Thread(target=self._touch, daemon=True)

    def __enter__(self) -> Alive:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._over.set()
        self._thread.join()
        for file in list(self._files):
            self.end(file)

    def keep(self, file: Path) -> None:
        file.touch()
        self._files.add(file)

    def end(self, file: Path) -> None:
        self._files.discard(file)
        file.unlink(missing_ok=True)

    def _touch(self) -> None:
        while not self._over.wait(1.0):
            for file in list(self._files):
                # Only files that are still there: touching one again would keep its processes.
                with contextlib.suppress(OSError):
                    os.utime(file)


class Processes:
    """The processes of the run or of one level. All end together, when `alive` is gone."""

    def __init__(self, root: Path, folder: Path, env: Mapping[str, str], alive: Alive) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self._root = root
        self._alive = alive
        self._file = folder / "alive"
        self._env = {**env, NOTES_FOLDER: str(folder), ALIVE: str(self._file)}
        self._running: dict[str, subprocess.Popen[bytes]] = {}
        alive.keep(self._file)

    def start(self, name: str, *module: str, **extra: str) -> None:
        # A group of its own: Ctrl+C reaches this run only, which then ends them in order.
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        with (self.folder / f"{name}.log").open("wb") as log:
            self._running[name] = subprocess.Popen(  # noqa: S603 - our own modules
                [sys.executable, "-m", *module],
                cwd=self._root,
                env={**self._env, **extra},
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                start_new_session=sys.platform != "win32",
            )

    def log(self, name: str) -> str:
        return (self.folder / f"{name}.log").read_text(encoding="utf-8", errors="replace")

    def ended(self, name: str) -> bool:
        return self._running[name].poll() is not None

    async def wait_for(
        self,
        name: str,
        ready: Callable[[], bool],
        seconds: float,
        full: asyncio.Event | None = None,
    ) -> None:
        """Until `ready`. Starting is when the memory goes, so `full` ends the waiting too."""
        until = time.monotonic() + seconds
        while not await asyncio.to_thread(ready):
            if full is not None and full.is_set():
                raise Full
            if self.ended(name) or time.monotonic() > until:
                raise StackError(f"The {name} didn't start: {self.log(name)[-800:]}")
            await asyncio.sleep(0.5)

    async def stop(self) -> None:
        self._alive.end(self._file)
        for process in self._running.values():
            try:
                await asyncio.to_thread(process.wait, 15)
            except subprocess.TimeoutExpired:
                process.kill()


# Watching the machine


class Watch:
    """Looks at the PC, the containers and the database while a level runs. Each look keeps its
    time, because only those count during which every interview was running."""

    def __init__(self, admin: Database, containers: Mapping[str, str]) -> None:
        self._admin = admin
        self._containers = dict(containers)
        self.free: list[float] = []
        self.busy: list[tuple[float, float]] = []
        self.used: dict[str, list[tuple[float, float, float]]] = {
            what: [] for what in containers.values()
        }
        self.connections: list[int] = []
        self.commits: list[tuple[float, int]] = []
        self.allowed = 0
        self.full = asyncio.Event()
        """Less memory is free than the run leaves to the PC."""

    @contextlib.asynccontextmanager
    async def __call__(self) -> AsyncIterator[Watch]:
        looking = [asyncio.create_task(look()) for look in (self._pc, self._docker, self._database)]
        try:
            yield self
        finally:
            for task in looking:
                task.cancel()
            await asyncio.gather(*looking, return_exceptions=True)

    async def _pc(self) -> None:
        busy = pc.Busy()
        while True:
            free = pc.memory()[1]
            self.free.append(free)
            if free < MEMORY_FLOOR:
                self.full.set()
            await asyncio.sleep(1.0)
            self.busy.append((time.time(), busy.look()))

    async def _docker(self) -> None:
        while True:
            asked = ["docker", "stats", "--no-stream", "--format", "{{json .}}"]
            told = await asyncio.to_thread(run_docker, [*asked, *self._containers])
            for line in told.stdout.splitlines():
                if (found := container_use(line)) is not None and found[0] in self._containers:
                    self.used[self._containers[found[0]]].append((time.time(), *found[1:]))
            await asyncio.sleep(4.0)

    async def _database(self) -> None:
        while True:
            with contextlib.suppress(Exception):  # a missed look; the interviews tell their own
                async with self._admin.unscoped() as session:
                    self.allowed = int(str(await session.scalar(text("SHOW max_connections"))))
                    row = (
                        await session.execute(
                            text(
                                "SELECT (SELECT count(*) FROM pg_stat_activity "
                                "WHERE datname = current_database()), xact_commit "
                                "FROM pg_stat_database WHERE datname = current_database()"
                            )
                        )
                    ).one()
                self.connections.append(int(row[0]))
                self.commits.append((time.time(), int(row[1])))
            await asyncio.sleep(2.0)

    def why(self) -> str:
        free = min(self.free) / 2**30
        return f"only {free:.1f} GB of memory were free (it leaves the PC 1.2 GB)"

    def fill(self, level: Level, window: tuple[float, float] | None) -> None:
        since, until = window or (0.0, math.inf)
        level.memory_free_mb = min(self.free, default=0.0) / MB
        busy = [share for at, share in self.busy if since <= at <= until]
        level.busy = sum(busy) / len(busy) if busy else 0.0
        level.busy_most = max(busy, default=0.0)
        level.containers = {
            what: container_total((cores, mb) for at, cores, mb in looks if since <= at <= until)
            for what, looks in self.used.items()
        }
        level.connections = max(self.connections, default=0)
        level.connections_most = self.allowed
        commits = [one for one in self.commits if since <= one[0] <= until]
        if len(commits) > 1 and commits[-1][0] > commits[0][0]:
            level.commits = (commits[-1][1] - commits[0][1]) / (commits[-1][0] - commits[0][0])


# A level


@dataclass
class Stack:
    """What the levels of a run share."""

    root: Path
    folder: Path
    options: Options
    env: Mapping[str, str]
    ports: Ports
    alive: Alive
    admin: Database
    db: Database
    organization: Any
    recruiter: Any
    identity: IdentitySettings
    say: Callable[[str], None]
    password: str = field(default_factory=lambda: f"Aa1-{secrets.token_urlsafe(18)}")


async def _seed(stack: Stack, count: int) -> list[tuple[str, str]]:
    found = []
    for _ in range(count):
        seeded = await seed_interview(
            stack.admin.engine,
            stack.db,
            stack.organization,
            stack.recruiter,
            password=stack.password,
            settings=stack.identity,
        )
        found.append((str(seeded.interview_id), seeded.email))
    return found


def _count(notes: Sequence[Mapping[str, Any]], what: str, among: set[str]) -> int:
    return len({one["interview"] for one in notes if one["what"] == what} & among)


async def _start_agents(
    processes: Processes, stack: Stack, workers: int, full: asyncio.Event
) -> None:
    port = str(stack.ports.vendors)
    bench = "hirevion_voice_bench"
    processes.start("vendors", f"{bench}.load_vendors", port, str(stack.options.seed))

    def ready() -> bool:
        return any(one["what"] == "ready" for one in read_notes(processes.folder))

    await processes.wait_for("vendors", ready, 180, full)
    names = [f"worker-{number + 1}" for number in range(workers)]
    for name in names:
        processes.start(
            name,
            f"{bench}.load_agent",
            "start",
            HV_LOAD_VENDORS=f"http://127.0.0.1:{port}/v1",
            HV_LOAD_WORKER=name,
        )

    def registered(name: str) -> bool:
        return "registered worker" in processes.log(name)

    for name in names:
        await processes.wait_for(name, partial(registered, name), 240, full)


async def run_level(stack: Stack, count: int) -> Level:
    options = stack.options
    workers = math.ceil(count / options.sessions)
    level = Level(count, options.sound, workers, options.sessions)
    folder = stack.folder / f"{count}-{'sound' if options.sound else 'conversation'}"
    stack.say(f"{level.name}: making the interviews")
    seeded = await _seed(stack, count + options.sound)
    parts = parts_of(seeded[:count], str(stack.organization), stack.password, options)
    planned = {part.interview for part in parts}
    extra: Part | None = None
    if options.sound:
        level.next = Next(place_free=count < workers * options.sessions)
        interview, email = seeded[count]
        extra = Part(
            interview=interview,
            organization=str(stack.organization),
            email=email,
            password=stack.password,
            seed=options.seed,
            after=0.0,
            seconds=NEXT_SECONDS,
            patience=options.minutes * 60 + SPARE_SECONDS / 2 + NEXT_PATIENCE_SECONDS,
        )
    containers = {f"{NAME}-postgres": "postgres", f"{NAME}-valkey": "valkey"}
    if options.sound:
        containers[LIVEKIT] = "livekit"
    processes = Processes(stack.root, folder, stack.env, stack.alive)
    api = f"http://127.0.0.1:{stack.ports.api}"
    watch = Watch(stack.admin, containers)
    try:
        async with watch():
            if options.sound:
                stack.say(f"{level.name}: starting {workers} interview agent(s)")
                await _start_agents(processes, stack, workers, watch.full)
            module = "load_candidates" if options.sound else "load_talk"
            size = CANDIDATES_EACH if options.sound else options.sessions
            for number, group in enumerate(groups(parts, size)):
                file = folder / f"parts-{number}.json"
                write_parts(file, group)
                processes.start(
                    f"{module}-{number}", f"hirevion_voice_bench.{module}", str(file), api
                )
            stack.say(f"{level.name}: the candidates are starting")
            level.stopped = await _interviews(stack, processes, watch, planned, extra, api)
            await asyncio.sleep(2.0)  # the last goodbye is written down
    except Full:
        level.stopped = watch.why()
    finally:
        await processes.stop()
    notes = [*read_notes(folder), *read_notes(stack.folder / "api")]
    after = None if extra is None else extra.interview
    level_figures(level, notes, after)
    watch.fill(level, plateau(notes, planned))
    transcripts = await _transcripts(stack.admin, planned)
    file = folder / "transcripts.json"
    await asyncio.to_thread(file.write_text, json.dumps(transcripts, indent=1), encoding="utf-8")
    level.turns = turns_of(notes, transcripts, after)
    level.completed = await _completed(stack.admin, planned)
    if options.sound:
        for number in range(workers):
            level.warnings += log_warnings(processes.log(f"worker-{number + 1}"))
    return level


async def _interviews(
    stack: Stack,
    processes: Processes,
    watch: Watch,
    planned: set[str],
    extra: Part | None,
    api: str,
) -> str | None:
    """Until everybody has said goodbye; why it was cut short, if it was."""
    count, began = len(planned), time.monotonic()
    longest = WARM_UP_SECONDS + count * START_EVERY + stack.options.minutes * 60 + SPARE_SECONDS
    asked_next, said, over_at = False, -1, None
    while True:
        if watch.full.is_set():
            return watch.why()
        passed = time.monotonic() - began
        notes = await asyncio.to_thread(lambda: list(read_notes(processes.folder)))
        greeted, over = _count(notes, "greeted", planned), _count(notes, "over", planned)
        if extra is not None and not asked_next and (greeted == count or over):
            # Every place the level needs is taken: what happens to one interview more?
            asked_next = True
            file = processes.folder / "parts-next.json"
            write_parts(file, [extra])
            processes.start("next", "hirevion_voice_bench.load_candidates", str(file), api)
        if greeted + over != said:
            said = greeted + over
            stack.say(f"  {passed:4.0f} s: {greeted} of {count} greeted, {over} over")
        if over == count:
            over_at = over_at or passed
            done = extra is None or _count(notes, "over", {extra.interview}) == 1
            if done or passed - over_at > NEXT_PATIENCE_SECONDS:
                return None
        elif passed > longest:
            return f"{count - over} interview(s) weren't over after {passed / 60:.0f} minutes"
        await asyncio.sleep(1.0)


async def _transcripts(admin: Database, interviews: set[str]) -> dict[str, str]:
    """What each interview's transcript says the candidate said."""
    async with admin.unscoped() as session:
        rows = await session.execute(
            text(
                "SELECT interview_id::text, string_agg(text, ' ' ORDER BY seq) "
                "FROM transcript_segments WHERE speaker = 'candidate' "
                "AND interview_id = ANY(CAST(:ids AS uuid[])) GROUP BY interview_id"
            ),
            {"ids": sorted(interviews)},
        )
        return {str(interview): str(words) for interview, words in rows}


async def _completed(admin: Database, interviews: set[str]) -> int:
    """How many were held to the end; the worker may have begun to score them."""
    async with admin.unscoped() as session:
        found = await session.scalar(
            text(
                "SELECT count(*) FROM interviews WHERE status = ANY(:held) "
                "AND id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": sorted(interviews), "held": list(HELD)},
        )
        return int(found or 0)


# The run


def _start_livekit(
    root: Path, ports: Ports, lan: str, livekit: tuple[str, str], docker: Docker
) -> None:
    image = compose_image((root / COMPOSE).read_text(encoding="utf-8"), "livekit")
    config = json.dumps(livekit_config(ports, lan, *livekit))
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", LIVEKIT, "--network", NAME),
            *("--add-host", "host.docker.internal:host-gateway", "--memory", "1g"),
            *("--publish", f"127.0.0.1:{ports.signal}:{ports.signal}"),
            *("--publish", f"{lan}:{ports.media_udp}:{ports.media_udp}/udp"),
            *("--env", f"LIVEKIT_CONFIG={config}"),
            image,
        ],
        "LiveKit didn't start",
    )
    address = f"http://127.0.0.1:{ports.signal}/"
    wait_until("LiveKit", lambda: answers(address), 60, docker, LIVEKIT)


async def _run(
    root: Path,
    options: Options,
    values: Mapping[str, str],
    env: Mapping[str, str],
    stores: Stores,
    ports: Ports,
    alive: Alive,
    say: Callable[[str], None],
) -> Outcome:
    core = core_settings(values, stores)
    await migrate(core)
    identity = IdentitySettings(
        _env_file=None,  # type: ignore[call-arg]
        mfa_key=SecretStr(values["HV_MFA_KEY"]),
        hibp_enabled=False,
    )
    admin, db = create_database(core, "admin"), create_database(core, "app")
    folder = root / FOLDER
    processes = Processes(root, folder / "api", env, alive)
    outcome = Outcome(pc.described(), options.minutes, options.sound)
    try:
        seeded = await seed_identity(
            admin,
            db,
            password=values["HV_SEED_PASSWORD"],
            environment="development",
            settings=identity,
        )
        async with admin.unscoped() as session:
            recruiter = await session.scalar(
                select(User.id).where(User.email == seed_email("recruiter"))
            )
        processes.start("api", "hirevion_devcli.load_api", str(ports.api))
        live = f"http://127.0.0.1:{ports.api}/api/v1/health/live"
        await processes.wait_for("api", lambda: answers(live), 120)
        # It sends an interviewer again to whoever waits for one (ADR-0166), and scores the
        # finished interviews, as in production.
        processes.start("worker", "hirevion_devcli.load_worker")
        stack = Stack(
            root=root,
            folder=folder,
            options=options,
            env=env,
            ports=ports,
            alive=alive,
            admin=admin,
            db=db,
            organization=seeded.organization_id,
            recruiter=recruiter,
            identity=identity,
            say=say,
        )
        for number, count in enumerate(options.levels):
            free = pc.memory()[1]
            if free < MEMORY_FLOOR:
                outcome.stopped = f"before {count} interviews: {free / 2**30:.1f} GB were free"
                outcome.not_run = list(options.levels[number:])
                break
            level = await run_level(stack, count)
            outcome.levels.append(level)
            if level.stopped:
                outcome.stopped = f"at {level.name}: {level.stopped}"
                outcome.not_run = list(options.levels[number + 1 :])
                break
        return outcome
    finally:
        await processes.stop()
        await db.dispose()
        await admin.dispose()


@contextlib.contextmanager
def in_environment(env: Mapping[str, str]) -> Iterator[None]:
    """The run's settings for this process too: it makes the interviews itself, and part of that
    code reads its settings from the environment (the key that seals the invitation emails)."""
    before = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(before)


def _remove(stores: Stores, docker: Docker) -> None:
    clean_up(docker, stores, [LIVEKIT])


def run(root: Path, options: Options, *, say: Callable[[str], None] = print) -> Outcome:
    if shutil.which("docker") is None:
        raise StackError("Docker is needed (`uv run hv doctor` says more).")
    if not (root / "tools" / "voice_bench").is_dir():
        raise StackError("The voice bench is missing: run this from the repository.")
    folder = root / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    lan = own_address() if options.sound else "127.0.0.1"
    ports = free_ports(lan)
    stores = Stores(NAME, ports.postgres, ports.valkey)
    values = generate_local_secrets()
    livekit = ("load", secrets.token_hex(24))
    env = environment(os.environ, values, stores, ports, options, livekit)
    _remove(stores, run_docker)  # what a killed run left
    try:
        kind = WITH_SOUND if options.sound else CONVERSATION_ONLY
        say(f"Interviews at once, {kind}. Starting a database, a queue and an API for this run")
        start_stores(root, stores, values, run_docker, durable=True)
        if options.sound:
            _start_livekit(root, ports, lan, livekit, run_docker)
        with Alive() as alive, in_environment(env):
            return asyncio.run(_run(root, options, values, env, stores, ports, alive, say))
    finally:
        _keep_livekit_log(folder, options.sound)
        _remove(stores, run_docker)


def _keep_livekit_log(folder: Path, sound: bool) -> None:
    """LiveKit's own words, without the tokens it is sent in addresses."""
    if not sound:
        return
    log = run_docker(["docker", "logs", LIVEKIT])
    words = re.sub(r"access_token=[^&\s\"]+", "access_token=…", log.stdout + log.stderr)
    with contextlib.suppress(OSError):
        (folder / "livekit.log").write_text(words, encoding="utf-8")
