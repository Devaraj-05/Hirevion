"""`hv load-resumes` (audit Q31 and Q99, ADR-0132): a thousand resumes for one job, from the upload
to the ranking, through the real API and the real workers.

It starts a database, a queue and a file store of its own (nothing touches the local stack), one
API and two workers, and sends the files as the web app does: three at a time, some one by one and
some in ZIPs. A stand-in takes the AI vendor's place, with its delays, its limit of calls a minute
and its failures, so the run costs nothing. In the middle of the reading and again in the middle
of the screening a worker is killed, and another one is started. While all this goes on, another
organisation sends one resume, and shouldn't have to wait for the thousand. Then every number is
checked."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import secrets
import shutil
import signal
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text

from hirevion_core.access.scope import default_scope
from hirevion_core.ai.prices import PriceBook
from hirevion_core.db.migrate import migrate
from hirevion_core.db.session import Database, create_database
from hirevion_core.identity.bootstrap import seed_identity
from hirevion_core.identity.passwords import hash_password
from hirevion_core.identity.roles import ensure_system_roles
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.models import Organization, Role, User, UserRole
from hirevion_core.storage.service import StorageSettings, ensure_storage

from .bulk_set import BulkFile, BulkSet, build
from .bulk_worker import MEMORY
from .envfile import generate_local_secrets
from .load import DEFAULT_EMAIL, DEFAULT_ORIGIN, percentile, sign_in
from .throwaway import (
    COMPOSE,
    Docker,
    StackError,
    Stores,
    clean_up,
    compose_image,
    core_settings,
    must,
    run_docker,
    start_stores,
)

STORES = Stores("hv-audit-bulk", 5483, 6483)
AZURITE = f"{STORES.name}-files"
AZURITE_PORT = 10020
API_PORT = 8083
FOLDER = Path(".ci-local/load-resumes")
SENDERS = 3
POLL_SECONDS = 2.0
KILL_AT = 0.4
NEIGHBOUR_AT = 0.1
NEIGHBOUR_EMAIL = "recruiter@small-firm.example.test"
NEIGHBOUR_SECONDS = 120.0
"""How long another organisation's one resume may take while the thousand are worked on."""
STALLED_SECONDS = 15 * 60
"""Nothing finished for this long: something is stuck."""
UI_P95_MS = 200.0
"""PRD section 100, for one recruiter's screens."""
BUSY_P95_MS = 500.0
MEMORY_LIMIT = 700 * 1024 * 1024
LOOKS = 60
"""How often each page is opened at rest: of twenty, one slow answer alone is the 95th."""
JOB = {
    "title": "Backend Engineer",
    "experience_min": 2,
    "responsibilities": ["Build and run REST services", "Look after the PostgreSQL databases"],
    "skills": [
        {"name": "Python", "importance": "required", "mandatory": True},
        {"name": "PostgreSQL", "importance": "required"},
        {"name": "Docker", "importance": "required"},
        {"name": "Redis", "importance": "preferred"},
        {"name": "Apache Kafka", "importance": "preferred"},
    ],
}
# What each kind of call would cost, by the models a real run would use: (reading and judging,
# embeddings, scans).
MODEL_SETS = {
    "GPT-5 mini with text-embedding-3-small": (
        "openai/gpt-5-mini",
        "openai/text-embedding-3-small",
        "openai/gpt-5-mini",
    ),
    "Gemini 3.8 Flash with Gemini Embedding 2": (
        "gemini-3.8-flash",
        "gemini-embedding-2",
        "gemini-3.1-flash-lite",
    ),
}


@dataclass(frozen=True, slots=True)
class Options:
    count: int = 1000
    workers: int = 2
    at_once: int = 8
    per_minute: int = 240
    speed: float = 1.0
    seed: int = 11


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True, slots=True)
class Calls:
    purpose: str
    ok: int
    failed: int
    input_tokens: int
    output_tokens: int
    seconds: float
    """A usual call's time."""


@dataclass
class Outcome:
    options: Options
    machine: str
    files: Counter[str]
    people: int
    checks: list[Check] = field(default_factory=list)
    stages: dict[str, float] = field(default_factory=dict)
    """Seconds by the wall clock."""
    calls: list[Calls] = field(default_factory=list)
    refused: int = 0
    vendor_failures: int = 0
    pages: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    """By phase, then page: milliseconds."""
    memory: dict[str, int] = field(default_factory=dict)
    kills: list[str] = field(default_factory=list)
    neighbour: dict[str, float] = field(default_factory=dict)
    """Seconds the other organisation's one resume took, by stage."""
    reasons: Counter[str] = field(default_factory=Counter)

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)


# The stack


def environment(
    base: Mapping[str, str], values: Mapping[str, str], options: Options
) -> dict[str, str]:
    """Every process's environment. Each value is set, because a developer's own `.env` would fill
    in whatever is missing."""
    core = core_settings(values, STORES)
    return {
        **base,
        **{name: values[name] for name in generate_local_secrets()},
        "HV_ENVIRONMENT": "development",
        "POSTGRES_HOST": core.postgres_host,
        "POSTGRES_PORT": str(core.postgres_port),
        "POSTGRES_DB": core.postgres_db,
        "POSTGRES_USER": core.postgres_user,
        "VALKEY_HOST": core.valkey_host,
        "VALKEY_PORT": str(core.valkey_port),
        "AZURE_STORAGE_ACCOUNT": "devstoreaccount1",
        "AZURE_STORAGE_ENDPOINT": f"http://127.0.0.1:{AZURITE_PORT}/devstoreaccount1",
        "HV_WEB_ORIGIN": DEFAULT_ORIGIN,
        "HV_API_ALLOWED_ORIGINS": DEFAULT_ORIGIN,
        "HV_API_RUN_WORKERS": "false",
        "HV_AI_PROFILE": "mock",
        "HV_HIBP_ENABLED": "false",
        # Nothing here sends email, and the virus scanner isn't started.
        "HV_SMTP_HOST": "127.0.0.1",
        "HV_SMTP_PORT": "9",
        "HV_DOCUMENTS_SCAN": "false",
        "HV_DOCUMENTS_AT_ONCE": str(options.at_once),
        "HV_SCREENING_AT_ONCE": str(options.at_once),
        "HV_BULK_PER_MINUTE": str(options.per_minute),
        "HV_BULK_SPEED": str(options.speed),
        "NO_PROXY": "127.0.0.1,localhost",
        "PYTHONUTF8": "1",
    }


def _start_files(root: Path, values: Mapping[str, str], docker: Docker) -> None:
    compose = (root / COMPOSE).read_text(encoding="utf-8")
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", AZURITE, "--memory", "512m"),
            *("--publish", f"127.0.0.1:{AZURITE_PORT}:10000"),
            *("--env", f"AZURITE_ACCOUNTS=devstoreaccount1:{values['AZURE_STORAGE_KEY']}"),
            compose_image(compose, "azurite"),
            *("azurite-blob", "--blobHost", "0.0.0.0", "--location", "/data"),  # noqa: S104  # nosec B104
            *("--skipApiVersionCheck", "--loose", "--disableProductStyleUrl"),
        ],
        "The file store didn't start",
    )


async def _add_neighbour(admin: Database, db: Database, password: str) -> None:
    """Another organisation with one recruiter."""
    async with admin.unscoped() as session:
        firm = Organization(name="Small Firm", slug="small-firm")
        session.add(firm)
        await session.flush()
        await ensure_system_roles(session, firm.id)
        role = await session.scalar(
            select(Role.id).where(Role.organization_id == firm.id, Role.key == "recruiter")
        )
        owner = firm.id
    now = datetime.now(UTC)
    async with db.tenant(owner) as session:
        user = User(
            organization_id=owner,
            email=NEIGHBOUR_EMAIL,
            name="Small Firm Recruiter",
            status="active",
            password_hash=hash_password(password),
            email_verified_at=now,
            password_changed_at=now,
            access_scope=default_scope(["recruiter"]),
        )
        session.add(user)
        await session.flush()
        session.add(UserRole(organization_id=owner, user_id=user.id, role_id=role))


async def _prepare(values: Mapping[str, str], neighbour_password: str) -> UUID:
    core = core_settings(values, STORES)
    await migrate(core)
    storage = StorageSettings(
        _env_file=None,  # type: ignore[call-arg]
        azure_storage_account="devstoreaccount1",
        azure_storage_key=SecretStr(values["AZURE_STORAGE_KEY"]),
        azure_storage_endpoint=f"http://127.0.0.1:{AZURITE_PORT}/devstoreaccount1",
    )
    for attempt in range(20):
        try:
            await ensure_storage(storage, [DEFAULT_ORIGIN])
            break
        except Exception:
            if attempt == 19:
                raise
            await asyncio.sleep(1)
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        seeded = await seed_identity(
            admin,
            db,
            password=values["HV_SEED_PASSWORD"],
            environment="development",
            settings=IdentitySettings(
                _env_file=None,  # type: ignore[call-arg]
                mfa_key=SecretStr(values["HV_MFA_KEY"]),
                hibp_enabled=False,
            ),
        )
        await _add_neighbour(admin, db, neighbour_password)
    finally:
        await db.dispose()
        await admin.dispose()
    return seeded.organization_id


async def _memory(redis: Redis) -> dict[str, dict[str, float]]:
    """What each process wrote down about itself, by its role and number."""
    noted: dict[Any, Any] = await redis.hgetall(MEMORY)
    return {str(name): json.loads(value) for name, value in noted.items()}


class Processes:
    """The API and the workers, each a process of its own."""

    def __init__(self, root: Path, env: Mapping[str, str], redis: Redis) -> None:
        self.root, self.env, self.redis = root, dict(env), redis
        self.running: list[subprocess.Popen[bytes]] = []
        self.killed: set[str] = set()

    def start(self, *role: str) -> None:
        log = (self.root / FOLDER / f"{role[0]}-{len(self.running)}.log").open("wb")
        self.running.append(
            subprocess.Popen(  # noqa: S603 - our own module
                [sys.executable, "-m", "hirevion_devcli.bulk_worker", *role],
                cwd=self.root,
                env=self.env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        )

    async def alive(self, role: str) -> list[str]:
        """The processes of a role that wrote down their memory in the last few seconds."""
        return [
            name
            for name, noted in (await _memory(self.redis)).items()
            if name.startswith(f"{role}:")
            and name not in self.killed
            and time.time() - noted["at"] < 10
        ]

    async def wait_for(self, role: str, count: int, seconds: float = 90) -> None:
        until = time.monotonic() + seconds
        while len(await self.alive(role)) < count:
            if time.monotonic() > until:
                raise StackError(f"The {role} didn't start; see {self.root / FOLDER}")
            await asyncio.sleep(0.5)

    async def kill_a_worker(self) -> str:
        """Ends a worker the hard way, as a power cut would, and starts another."""
        name = (await self.alive("worker"))[0]
        # The process that wrote its own number: a virtual environment's python may be a launcher.
        hard = signal.SIGTERM if sys.platform == "win32" else signal.Signals["SIGKILL"]
        os.kill(int(name.split(":")[1]), hard)
        self.killed.add(name)
        self.start("worker")
        return name

    async def stop(self) -> None:
        for name in [*await self.alive("worker"), *await self.alive("api")]:
            try:
                os.kill(int(name.split(":")[1]), signal.SIGTERM)
            except OSError:
                continue
        for process in self.running:
            process.terminate()
            try:
                await asyncio.to_thread(process.wait, 20)
            except subprocess.TimeoutExpired:
                process.kill()


# The recruiter


class Recruiter:
    def __init__(self, client: httpx.AsyncClient, headers: Mapping[str, str]) -> None:
        self.client, self.headers = client, dict(headers)
        self.job = ""
        self.pages: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))

    async def send(self, method: str, path: str, **sent: Any) -> httpx.Response:
        """One request; when the API asks for fewer, it waits as the web app does."""
        own = {**self.headers, **sent.pop("headers", {})}
        for wait in (5, 10, 20, 30, 30, 30, 0):
            response = await self.client.request(method, f"/api/v1{path}", headers=own, **sent)
            if response.status_code != 429 or not wait:
                break
            await asyncio.sleep(wait)
        return response

    async def get(self, path: str) -> dict[str, Any]:
        response = await self.send("GET", path)
        response.raise_for_status()
        found: dict[str, Any] = response.json()
        return found

    async def create_job(self) -> None:
        response = await self.send(
            "POST", "/jobs", json=JOB, headers={"idempotency-key": str(uuid4())}
        )
        response.raise_for_status()
        self.job = f"/jobs/{response.json()['id']}"

    async def upload(self, name: str, data: bytes) -> tuple[bool, str]:
        response = await self.send(
            "POST",
            f"{self.job}/resumes",
            files={"file": (name, data)},
            headers={"idempotency-key": str(uuid4())},
        )
        if response.status_code == 202:
            return True, str(response.json()["id"])
        return False, str(response.json().get("code"))

    async def read_one(self, file: Path) -> None:
        """Sends one resume and waits until it's read."""
        ok, told = await self.upload(file.name, file.read_bytes())
        if not ok:
            raise StackError(f"The other organisation's resume was refused: {told}")
        while (await self.get(f"{self.job}/resumes/summary"))["ready"] < 1:
            await asyncio.sleep(1)

    async def rank_one(self) -> None:
        """Asks for the ranking and waits until the one candidate has a place."""
        (await self.send("POST", f"{self.job}/screen", json={})).raise_for_status()
        while (await self.get(f"{self.job}/screening-summary"))["screened"] < 1:
            await asyncio.sleep(1)

    async def look(self, phase: str) -> None:
        """Opens what a recruiter has open: the job, its resumes and its ranking."""
        for name, path in (
            ("Job", self.job),
            ("Resumes: figures", f"{self.job}/resumes/summary"),
            ("Resumes: a page", f"{self.job}/resumes?limit=25"),
            ("Ranking: figures", f"{self.job}/screening-summary"),
            ("Ranking: a page", f"{self.job}/screening-results?limit=25"),
        ):
            await self._timed(phase, name, path)

    async def look_closely(self) -> None:
        """With everything there and nothing running: each page and its slower forms."""
        for _ in range(LOOKS):
            await self.look("at rest")
            for name, path in (
                ("Ranking: 100 people", f"{self.job}/screening-results?limit=100"),
                ("Ranking: by name", f"{self.job}/screening-results?limit=25&q=ra"),
                ("Candidates: a page", "/candidates?limit=25"),
            ):
                await self._timed("at rest", name, path)
            await asyncio.sleep(0.8)  # the API's own limit is 600 requests a minute

    async def _timed(self, phase: str, name: str, path: str) -> None:
        started = time.perf_counter()
        response = await self.client.get(f"/api/v1{path}", headers=self.headers)
        if response.status_code == 200:
            self.pages[phase][name].append((time.perf_counter() - started) * 1000)
        elif response.status_code != 429:
            response.raise_for_status()


async def _send_all(
    recruiter: Recruiter, files: BulkSet, say: Callable[[str], None]
) -> tuple[int, list[str]]:
    """Three at a time, as the web app does. Returns how many resumes the API took, and the
    reasons for those it didn't."""
    parcels: list[tuple[str, int, bytes | Path]] = [
        (file.name, 1, files.folder / file.name) for file in files.singles
    ]
    parcels += files.archives()
    say(f"Sending {len(files.singles)} files and {len(parcels) - len(files.singles)} ZIPs")
    taken, refused = 0, []

    async def sender() -> None:
        nonlocal taken
        while parcels:
            name, entries, what = parcels.pop(0)
            ok, told = await recruiter.upload(
                name, what.read_bytes() if isinstance(what, Path) else what
            )
            if ok:
                taken += entries
            else:
                refused.append(told)

    await asyncio.gather(*(sender() for _ in range(SENDERS)))
    return taken, refused


async def _until_done(
    progress: Callable[[], Any],
    recruiter: Recruiter,
    phase: str,
    processes: Processes,
    outcome: Outcome,
    neighbour: Callable[[], Awaitable[None]],
    say: Callable[[str], None],
) -> None:
    """Follows a stage to its end, with the recruiter's pages open. On the way another
    organisation asks for the same thing for its one resume, and a worker is killed."""
    last, moved, killed = -1, time.monotonic(), False
    other: asyncio.Task[None] | None = None

    async def time_the_neighbour() -> None:
        started = time.monotonic()
        try:
            async with asyncio.timeout(NEIGHBOUR_SECONDS * 5):
                await neighbour()
        except TimeoutError:
            pass
        outcome.neighbour[phase] = time.monotonic() - started
        say(f"{phase}: the other organisation waited {outcome.neighbour[phase]:.0f} s")

    while True:
        done, total = await progress()
        if done >= total:
            if other is not None:
                await other
            return
        if other is None and done >= NEIGHBOUR_AT * total:
            other = asyncio.create_task(time_the_neighbour())
        if done != last:
            last, moved = done, time.monotonic()
        elif time.monotonic() - moved > STALLED_SECONDS * max(outcome.options.speed, 0.2):
            say(f"Nothing has moved for a while: {done} of {total}")
            return
        # Not while the other organisation waits: a dead worker's resumes are taken over after two
        # minutes, and whether the organisations take turns is another question.
        if not killed and done >= KILL_AT * total and other is not None and other.done():
            killed = True
            await processes.kill_a_worker()
            outcome.kills.append(f"{phase}, after {done} of {total}")
            say(f"{phase}: {done} of {total}. Killed a worker; another one starts")
        await recruiter.look(phase)
        await asyncio.sleep(POLL_SECONDS)


def killed_twice(outcome: Outcome) -> Check:
    return Check(
        "A worker was killed in each stage",
        len(outcome.kills) == 2,
        "; ".join(outcome.kills) or "none",
    )


# The figures


async def _numbers(admin: Database, statement: str, **values: Any) -> list[Any]:
    async with admin.unscoped() as session:
        return list((await session.execute(text(statement), values)).all())


async def _count(admin: Database, statement: str, **values: Any) -> int:
    return int((await _numbers(admin, statement, **values))[0][0] or 0)


async def _calls(admin: Database, organization: UUID) -> list[Calls]:
    rows = await _numbers(
        admin,
        "SELECT purpose, count(*) FILTER (WHERE status = 'ok'), "
        "count(*) FILTER (WHERE status <> 'ok'), "
        "coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0), "
        "coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) "
        "FILTER (WHERE status = 'ok'), 0) FROM ai_invocations WHERE organization_id = :org "
        "GROUP BY purpose ORDER BY purpose",
        org=organization,
    )
    return [
        Calls(str(row[0]), int(row[1]), int(row[2]), int(row[3]), int(row[4]), float(row[5]) / 1000)
        for row in rows
    ]


async def _check(
    admin: Database,
    organization: UUID,
    recruiter: Recruiter,
    redis: Redis,
    files: BulkSet,
    sent: int,
    outcome: Outcome,
) -> None:
    def note(name: str, ok: bool, detail: str) -> None:
        outcome.checks.append(Check(name, ok, detail))

    async def count(what: str) -> int:
        return await _count(admin, f"SELECT {what}", org=organization)

    resumes = await count(
        "count(*) FROM documents WHERE organization_id = :org AND kind = 'resume'"
    )
    skipped = await count(
        "coalesce(sum(jsonb_array_length(flags->'skipped')), 0) FROM documents "
        "WHERE organization_id = :org AND kind = 'archive'"
    )
    # A damaged DOCX looks like a ZIP nobody can open; it's listed as one that failed.
    damaged = await count(
        "count(*) FROM documents WHERE organization_id = :org "
        "AND kind = 'archive' AND status = 'failed'"
    )
    note(
        "No file is lost",
        resumes + skipped + damaged == sent,
        f"{sent} taken; {resumes} resumes, {skipped} named as skipped in their ZIP and {damaged} "
        "that couldn't be opened",
    )
    open_ones = await count(
        "count(*) FROM documents WHERE organization_id = :org "
        "AND status NOT IN ('parsed', 'failed', 'quarantined')"
    )
    note("Every file reached an end", open_ones == 0, f"{open_ones} still open")
    read = await count(
        "count(*) FROM documents WHERE organization_id = :org "
        "AND kind = 'resume' AND status = 'parsed'"
    )
    note(
        "Every readable resume was read",
        read == files.readable,
        f"{read} of {files.readable}",
    )
    for code, number in await _numbers(
        admin,
        "SELECT error_code, count(*) FROM documents WHERE organization_id = :org "
        "AND status = 'failed' GROUP BY 1",
        org=organization,
    ):
        outcome.reasons[str(code)] += int(number)
    people = await count("count(*) FROM candidates WHERE organization_id = :org")
    applications = await count("count(*) FROM applications WHERE organization_id = :org")
    note(
        "One candidate for each person, one application each",
        people == applications == files.people,
        f"{files.people} people; {people} candidates and {applications} applications",
    )
    ranked = await _numbers(
        admin,
        "SELECT count(rank), count(DISTINCT rank), coalesce(min(rank), 0), "
        "coalesce(max(rank), 0) FROM applications WHERE organization_id = :org",
        org=organization,
    )
    note(
        "Everyone is ranked, each place once",
        tuple(ranked[0]) == (applications, applications, 1, applications),
        f"{ranked[0][0]} ranked, from {ranked[0][2]} to {ranked[0][3]}",
    )
    summary = await recruiter.get(f"{recruiter.job}/resumes/summary")
    ranking = await recruiter.get(f"{recruiter.job}/screening-summary")
    note(
        "The pages' numbers add up",
        summary["ready"] + summary["failed"] + summary["reading"] == summary["resumes"] == resumes
        and summary["ready"] == read
        and sum(ranking["buckets"].values()) == ranking["screened"] == applications
        and ranking["unranked"] == 0,
        f"{summary['ready']} ready and {summary['failed']} not of {summary['resumes']}; "
        f"{ranking['screened']} ranked",
    )
    dead = sum([int(await redis.xlen(f"hv:dead:{topic}")) for topic in ("documents", "screening")])
    note("Nothing was given up on", dead == 0, f"{dead} events set aside")
    paid = next((one.ok for one in outcome.calls if one.purpose == "resume.parse"), 0)
    # A copy costs nothing; a killed worker's resumes are read again.
    contents = files.readable - sum(file.kind == "copy" for file in files.files)
    allowed = contents + outcome.options.at_once
    note(
        "Nothing is paid for twice",
        contents <= paid <= allowed,
        f"{paid} readings of {contents} different resumes "
        f"(up to {outcome.options.at_once} more for the killed worker)",
    )
    outcome.checks.append(killed_twice(outcome))
    waits = outcome.neighbour
    note(
        "Another organisation doesn't wait for the thousand",
        len(waits) == 2 and max(waits.values()) <= NEIGHBOUR_SECONDS,
        "; ".join(f"its one resume, {phase}: {seconds:.0f} s" for phase, seconds in waits.items())
        + f" (limit {NEIGHBOUR_SECONDS:.0f} s)",
    )
    for name, value in (await _memory(redis)).items():
        role = name.split(":")[0]
        outcome.memory[role] = max(outcome.memory.get(role, 0), int(value["peak"]))
    note(
        "Memory stays bounded",
        max(outcome.memory.values(), default=0) < MEMORY_LIMIT,
        ", ".join(f"{role} {peak // 2**20} MB at most" for role, peak in outcome.memory.items()),
    )
    for phase, limit in (
        ("at rest", UI_P95_MS),
        ("reading", BUSY_P95_MS),
        ("ranking", BUSY_P95_MS),
    ):
        slowest = max(
            ((_p95(times), page) for page, times in outcome.pages.get(phase, {}).items()),
            default=(0.0, "no page"),
        )
        note(
            f"Pages answer quickly, {phase}",
            0 < slowest[0] <= limit,
            f"the slowest: {slowest[1]}, 95% within {slowest[0]:.0f} ms (limit {limit:.0f})",
        )


def _p95(times: Sequence[float]) -> float:
    return percentile(sorted(times), 95) if times else 0.0


def machine() -> str:
    memory = ""
    if sys.platform == "win32":
        import ctypes

        size = ctypes.c_ulonglong()
        ctypes.WinDLL("kernel32").GetPhysicallyInstalledSystemMemory(ctypes.byref(size))
        memory = f", {size.value // 2**20} GB"
    elif hasattr(os, "sysconf"):
        memory = f", {os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 2**30} GB"
    return (
        f"{platform.system()} {platform.release()}, {os.cpu_count()} logical processors{memory}; "
        "the database, the queue and the file store in Docker on the same machine"
    )


async def _run(
    root: Path,
    options: Options,
    values: Mapping[str, str],
    files: BulkSet,
    say: Callable[[str], None],
) -> Outcome:
    core = core_settings(values, STORES)
    neighbour_password = secrets.token_urlsafe(18)
    organization = await _prepare(values, neighbour_password)
    env = environment(os.environ, values, options)
    env["HV_BULK_MANIFEST"] = str(files.folder / "manifest.json")
    redis = Redis.from_url(core.valkey_url(), decode_responses=True)
    admin = create_database(core, "admin")
    outcome = Outcome(options, machine(), Counter(file.kind for file in files.files), files.people)
    processes = Processes(root, env, redis)
    client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{API_PORT}", timeout=120, trust_env=False
    )
    try:
        processes.start("api", str(API_PORT))
        for _ in range(options.workers):
            processes.start("worker")
        await processes.wait_for("api", 1)
        await processes.wait_for("worker", options.workers)
        for _ in range(60):
            try:
                if (await client.get("/api/v1/health/live")).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            await asyncio.sleep(1)
        headers = await sign_in(client, DEFAULT_EMAIL, values["HV_SEED_PASSWORD"], DEFAULT_ORIGIN)
        recruiter = Recruiter(client, headers)
        await recruiter.create_job()
        neighbour = Recruiter(
            client, await sign_in(client, NEIGHBOUR_EMAIL, neighbour_password, DEFAULT_ORIGIN)
        )
        await neighbour.create_job()
        one = files.folder / next(file.name for file in files.files if file.kind == "resume")

        async def read() -> tuple[int, int]:
            now = await recruiter.get(f"{recruiter.job}/resumes/summary")
            waiting = await _count(
                admin,
                "SELECT count(*) FROM documents WHERE organization_id = :org "
                "AND kind = 'archive' AND status NOT IN ('parsed', 'failed')",
                org=organization,
            )
            return now["ready"] + now["failed"], now["resumes"] + waiting

        async def screened() -> tuple[int, int]:
            now = await recruiter.get(f"{recruiter.job}/screening-summary")
            return now["screened"], now["applications"]

        started = time.perf_counter()
        sent, refused = await _send_all(recruiter, files, say)
        outcome.stages["Uploading"] = time.perf_counter() - started
        outcome.reasons.update(f"refused: {code}" for code in refused)
        await _until_done(
            read, recruiter, "reading", processes, outcome, partial(neighbour.read_one, one), say
        )
        outcome.stages["Reading, from the first upload"] = time.perf_counter() - started
        say(f"Read in {(time.perf_counter() - started) / 60:.1f} minutes; ranking")
        started = time.perf_counter()
        ranking = await recruiter.send("POST", f"{recruiter.job}/screen", json={})
        ranking.raise_for_status()
        await _until_done(
            screened, recruiter, "ranking", processes, outcome, neighbour.rank_one, say
        )
        await asyncio.sleep(3)  # the last ranking follows the last screening
        outcome.stages["Ranking"] = time.perf_counter() - started
        say("Looking at the pages, and checking")
        await recruiter.look_closely()
        outcome.pages = {phase: dict(pages) for phase, pages in recruiter.pages.items()}
        outcome.calls = await _calls(admin, organization)
        outcome.refused = int(await redis.get("hv:bulk:refused") or 0)
        outcome.vendor_failures = int(await redis.get("hv:bulk:failed") or 0)
        await _check(admin, organization, recruiter, redis, files, sent, outcome)
        return outcome
    finally:
        await processes.stop()
        await client.aclose()
        await redis.aclose()
        await admin.dispose()


def run(
    root: Path, options: Options, *, say: Callable[[str], None] = print, keep: bool = False
) -> Outcome:
    if shutil.which("docker") is None:
        raise StackError("Docker is needed (`uv run hv doctor` says more).")
    folder = root / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    clean_up(run_docker, STORES, [AZURITE])  # what an interrupted run left
    try:
        say(f"Making {options.count} files")
        files = build(folder / "files", count=options.count, seed=options.seed)
        values = generate_local_secrets()
        say("Starting a database, a queue and a file store for this run")
        start_stores(root, STORES, values, run_docker, durable=True)
        _start_files(root, values, run_docker)
        return asyncio.run(_run(root, options, values, files, say))
    finally:
        clean_up(run_docker, STORES, [AZURITE])
        if not keep:
            shutil.rmtree(folder / "files", ignore_errors=True)


# The report


def costs(calls: Sequence[Calls], on: date) -> dict[str, Decimal | None]:
    book = PriceBook.load()
    out: dict[str, Decimal | None] = {}
    for name, (language, vectors, scans) in MODEL_SETS.items():
        total: Decimal | None = Decimal(0)
        for one in calls:
            if one.purpose.endswith(".ocr"):
                model = scans
            else:
                model = language if one.output_tokens else vectors
            cost = book.cost(
                model, input_tokens=one.input_tokens, output_tokens=one.output_tokens, on=on
            )
            total = None if cost is None or total is None else total + cost
        out[name] = total
    return out


def _time(seconds: float) -> str:
    return f"{seconds / 60:.1f} min" if seconds >= 90 else f"{seconds:.0f} s"


def markdown(outcome: Outcome) -> str:
    options = outcome.options
    now = datetime.now(UTC)
    read = max(sum(outcome.files.values()), 1)
    total = sum(seconds for name, seconds in outcome.stages.items() if name != "Uploading")
    calls = sum(one.ok for one in outcome.calls)
    tokens_in = sum(one.input_tokens for one in outcome.calls)
    tokens_out = sum(one.output_tokens for one in outcome.calls)
    lines = [
        f"# {sum(outcome.files.values()):,} resumes for one job",
        "",
        f"`uv run hv load-resumes`, {now:%Y-%m-%d}. **{'Passed' if outcome.ok else 'FAILED'}:** "
        f"{sum(check.ok for check in outcome.checks)} of {len(outcome.checks)} checks.",
        "",
        "The files went through the real API and the real workers. A stand-in took the AI "
        "vendor's place: it answers as a perfect reader would, in a real vendor's usual time, and "
        "refuses calls beyond a limit a minute. **So the times are those of this machine with an "
        "assumed vendor, and nothing here says how well the AI reads or judges.**",
        "",
        "## Result",
        "",
        "| Check | | |",
        "|---|---|---|",
        *(
            f"| {check.name} | {'yes' if check.ok else '**NO**'} | {check.detail} |"
            for check in outcome.checks
        ),
        "",
        "## Time",
        "",
        "| Stage | By the clock |",
        "|---|---|",
        *(f"| {name} | {_time(seconds)} |" for name, seconds in outcome.stages.items()),
        f"| From the first upload to the last place | {_time(total)}, "
        f"{60 * read / total if total else 0:.0f} resumes a minute |",
        "",
        "## Calls to the AI and what they cost",
        "",
        "| Call | Answered | Refused or failed | A usual call | Tokens in | Tokens out |",
        "|---|---|---|---|---|---|",
        *(
            f"| `{one.purpose}` | {one.ok:,} | {one.failed:,} | {one.seconds:.1f} s | "
            f"{one.input_tokens:,} | {one.output_tokens:,} |"
            for one in outcome.calls
        ),
        "",
        f"For each resume: {calls / read:.1f} calls, {tokens_in / read:,.0f} tokens in and "
        f"{tokens_out / read:,.0f} out.",
        "",
        "| At today's list prices | All | Each |",
        "|---|---|---|",
        *(
            f"| {name} | ${cost:.2f} | ${cost / read:.4f} |"
            if cost is not None
            else f"| {name} | no price known | |"
            for name, cost in costs(outcome.calls, now.date()).items()
        ),
        "",
        "Tokens are estimated at four characters each. A model that thinks before it answers "
        "also bills its thinking, which isn't in these figures.",
        "",
        "## Pages, while it worked and afterwards",
        "",
        "| Page | Half within | 95% within | Asked |",
        "|---|---|---|---|",
        *(
            f"| {page}, {phase} | {statistics.median(times):.0f} ms | {_p95(times):.0f} ms | "
            f"{len(times)} |"
            for phase, pages in outcome.pages.items()
            for page, times in pages.items()
            if times
        ),
        "",
        "## How it was run",
        "",
        f"- **Machine:** {outcome.machine}.",
        f"- **Processes:** one API and {options.workers} workers, each reading and ranking up to "
        f"{options.at_once} at a time.",
        "- **Files:** "
        + ", ".join(f"{number:,} {kind}" for kind, number in outcome.files.most_common())
        + f"; {outcome.people:,} people.",
        "- **Not read, and why:** "
        + (", ".join(f"{why} {n}" for why, n in outcome.reasons.most_common()) or "none")
        + ".",
        f"- **The vendor:** at most {options.per_minute} calls a minute. It refused "
        f"{outcome.refused:,} and failed {outcome.vendor_failures:,}; a refused call is asked "
        "again.",
        f"- **Another organisation:** it sent one resume when {NEIGHBOUR_AT:.0%} were read, and "
        f"asked for its ranking when {NEIGHBOUR_AT:.0%} were ranked.",
        "- **Killed on the way:** a worker while " + "; and one while ".join(outcome.kills) + ".",
        "- **Not measured:** the virus scan (switched off here) and a real vendor's own bad days.",
    ]
    return "\n".join(lines) + "\n"


__all__ = ["BulkFile", "Options", "Outcome", "markdown", "run"]
