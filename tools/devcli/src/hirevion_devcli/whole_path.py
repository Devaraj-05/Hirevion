"""`hv whole-path` (audit Q45, ADR-0165): the whole path once, as people walk it, through the real
web app and the real interview.

One command starts everything the path needs, on free ports and in containers of its own
(`hv-audit-e2e-*`): a database, a queue, a file store, a mailbox and a media server; the API with
its workers, the interviewer, the code runner; and the web app as it is built for production,
which also serves the interview's page (ADR-0164). Only the vendors are made up: the AI is the
mock, and the speech vendors are the load test's stand-ins, which hear what really came through
the media server. Then one test (`recruitment-platform/e2e/whole-path`) clicks through it as the
admin, the recruiter, the candidate and a second person.

Everything is stopped and removed at the end, also after an error or Ctrl+C: each program ends
itself when the run's file is gone (`simulator.child`), and what a killed run left is removed by
the next one. No `.env` is read, nothing is spent, and nothing leaves this PC."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright
from pydantic import SecretStr

from hirevion_core.db.migrate import migrate
from hirevion_core.db.session import create_database
from hirevion_core.identity.bootstrap import seed_identity
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.recordings.ffmpeg import portable_ffmpeg
from hirevion_core.storage.service import StorageSettings, ensure_storage
from hirevion_interview_simulator.child import ALIVE, read_notes

from .envfile import generate_local_secrets
from .ffmpeg_setup import GET_IT
from .load_interviews import (
    Alive,
    Options,
    Ports,
    Processes,
    environment,
    free_ports,
    livekit_config,
    own_address,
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
from .whole_path_set import write_set, write_voice

NAME = "hv-audit-e2e"
LIVEKIT, FILES, MAILBOX = f"{NAME}-lk", f"{NAME}-files", f"{NAME}-mail"
FOLDER = Path(".ci-local/whole-path")
CONFIG = "playwright.whole-path.config.ts"
ACCOUNT = "devstoreaccount1"
CODE_IMAGE = "hirevion-code-python:1"
SEED = 45


@dataclass(frozen=True, slots=True)
class Places:
    """Where each part of this run answers."""

    ports: Ports
    files: int
    smtp: int
    mailbox: int
    web: int
    front: int
    """The one address people use: the web app, with /api/* going to the API."""
    line: int
    """The candidate's way to the media server, which the browser's side holds and can cut."""

    @property
    def app(self) -> str:
        return f"http://app.hirevion.localhost:{self.front}"

    @property
    def portal(self) -> str:
        return f"http://candidate.hirevion.localhost:{self.front}"

    @property
    def api(self) -> str:
        return f"http://127.0.0.1:{self.ports.api}"

    @property
    def storage(self) -> str:
        return f"http://127.0.0.1:{self.files}"

    @property
    def media(self) -> str:
        return f"ws://127.0.0.1:{self.line}"


def find_places(lan: str) -> Places:
    """Ports nobody uses now. All are held until each is known, so that none is given twice."""
    ports = free_ports(lan)
    taken = {getattr(ports, name) for name in Ports.__slots__}
    held: list[socket.socket] = []
    found: list[int] = []
    try:
        while len(found) < 6:
            one = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            held.append(one)
            one.bind(("127.0.0.1", 0))
            if (port := int(one.getsockname()[1])) not in taken:
                found.append(port)
    finally:
        for one in held:
            one.close()
    return Places(ports, *found)


def program_environment(
    base: Mapping[str, str],
    values: Mapping[str, str],
    stores: Stores,
    places: Places,
    livekit: tuple[str, str],
    ffmpeg: str,
) -> dict[str, str]:
    """The settings of the API, the interviewer and the code runner: the load test's, which spend
    nothing and read no `.env`, with what it does without: files, emails, workers, recordings."""
    storage = f"{places.storage}/{ACCOUNT}"
    return {
        **environment(base, values, stores, places.ports, Options(sessions=2), livekit),
        "AZURE_STORAGE_ACCOUNT": ACCOUNT,
        "AZURE_STORAGE_ENDPOINT": storage,
        "STORAGE_PUBLIC_ENDPOINT": storage,
        "HV_LIVEKIT_PUBLIC_URL": places.media,
        "HV_WEB_ORIGIN": places.app,
        "HV_API_ALLOWED_ORIGINS": places.app,
        "HV_CANDIDATE_ORIGIN": places.portal,
        "HV_API_PORTAL_ORIGINS": places.portal,
        "HV_API_RUN_WORKERS": "true",
        "HV_SMTP_HOST": "127.0.0.1",
        "HV_SMTP_PORT": str(places.smtp),
        "HV_FFMPEG_PATH": ffmpeg,
        # Production looks every 15 seconds and waits two minutes for a late piece.
        "HV_RECORDING_POLL_SECONDS": "2",
        "HV_RECORDING_SETTLE_SECONDS": "20",
        # Its own containers only: a runner removes what "it" left behind when it starts.
        "HV_RUNNER_PREFIX": f"{NAME}-code",
        "HV_LOAD_VENDORS": f"http://127.0.0.1:{places.ports.vendors}/v1",
        "HV_LOAD_WORKER": "interviewer",
        "NO_PROXY": "127.0.0.1,localhost,.localhost",
    }


def suite_environment(
    base: Mapping[str, str],
    values: Mapping[str, str],
    places: Places,
    folder: Path,
    *,
    alive: Path,
) -> dict[str, str]:
    """What the browser's side, and the web app it serves, needs to know."""
    return {
        **base,
        "HV_API_INTERNAL_URL": places.api,
        "HV_LIVEKIT_PUBLIC_URL": places.media,
        "HV_WHOLE_PATH_LINE": f"{places.line}:{places.ports.signal}",
        "HV_STORAGE_PUBLIC_ORIGIN": places.storage,
        "HV_MAILPIT_URL": f"http://127.0.0.1:{places.mailbox}",
        "HV_SEED_PASSWORD": values["HV_SEED_PASSWORD"],
        "HV_GATEWAY_PORT": str(places.front),
        "HV_WEB_PORT": str(places.web),
        "HV_WEB_DEV_TOOLS": "false",
        "HV_WHOLE_PATH_FOLDER": str(folder),
        ALIVE: str(alive),
        "NO_PROXY": "127.0.0.1,localhost,.localhost",
    }


def playwright_command(pnpm: str) -> list[str]:
    web = "@hirevion/recruitment-platform"
    return [pnpm, "--filter", web, "exec", "playwright", "test", "--config", CONFIG]


def build_commands(pnpm: str) -> list[tuple[str, list[str]]]:
    """In this order: the web app serves the interview's page out of its own folder."""
    return [
        (
            "the interview's page",
            [pnpm, "--filter", "@hirevion/ai-interviewer-desktop", "run", "build:browser"],
        ),
        ("the web app", [pnpm, "--filter", "@hirevion/recruitment-platform", "run", "build"]),
    ]


# LiveKit's WebRTC library says these at level ERROR in a call that works: it tries every network
# adapter of the computer, also those that lead nowhere, and compares what both sides offer.
USUAL = re.compile(
    r"libwebrtc:.*("
    r"\(stun_port\.cc:\d+\): .*(failed with error \d+|Binding request timed out)"
    r"|BUNDLE group contains a codec collision"
    r"|Inconsistent congestion control feedback types)"
)


def troubles(log: str) -> list[str]:
    """What a program wrote about itself that nobody expected: its errors, one line for each."""
    found: list[str] = []
    lines = log.splitlines()
    for at, line in enumerate(lines):
        if USUAL.search(line):
            continue
        if re.search(r"\b(ERROR|CRITICAL)\b", line):
            found.append(line.strip()[:300])
        elif line.startswith("Traceback (most recent call last)"):
            last = next((one for one in lines[at + 1 :] if one and not one[0].isspace()), "")
            found.append(last.strip()[:300])
    return list(dict.fromkeys(found))


# The containers


def _start_files(compose: str, values: Mapping[str, str], places: Places, docker: Docker) -> None:
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", FILES, "--memory", "512m"),
            *("--publish", f"127.0.0.1:{places.files}:10000"),
            *("--env", f"AZURITE_ACCOUNTS={ACCOUNT}:{values['AZURE_STORAGE_KEY']}"),
            compose_image(compose, "azurite"),
            *("azurite-blob", "--blobHost", "0.0.0.0", "--location", "/data"),  # noqa: S104  # nosec B104
            *("--skipApiVersionCheck", "--loose", "--disableProductStyleUrl"),
        ],
        "The file store didn't start",
    )


def _start_mailbox(compose: str, places: Places, docker: Docker) -> None:
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", MAILBOX, "--memory", "128m"),
            *("--publish", f"127.0.0.1:{places.smtp}:1025"),
            *("--publish", f"127.0.0.1:{places.mailbox}:8025"),
            *("--env", "MP_SMTP_AUTH_ACCEPT_ANY=true", "--env", "MP_SMTP_AUTH_ALLOW_INSECURE=true"),
            compose_image(compose, "mailpit"),
        ],
        "The mailbox didn't start",
    )
    address = f"http://127.0.0.1:{places.mailbox}/readyz"
    wait_until("The mailbox", lambda: answers(address), 60, docker, MAILBOX)


def _start_livekit(
    compose: str, places: Places, lan: str, livekit: tuple[str, str], docker: Docker
) -> None:
    ports = places.ports
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", LIVEKIT, "--network", NAME),
            *("--add-host", "host.docker.internal:host-gateway", "--memory", "1g"),
            *("--publish", f"127.0.0.1:{ports.signal}:{ports.signal}"),
            *("--publish", f"{lan}:{ports.media_udp}:{ports.media_udp}/udp"),
            *("--env", f"LIVEKIT_CONFIG={json.dumps(livekit_config(ports, lan, *livekit))}"),
            compose_image(compose, "livekit"),
        ],
        "LiveKit didn't start",
    )
    address = f"http://127.0.0.1:{ports.signal}/"
    wait_until("LiveKit", lambda: answers(address), 60, docker, LIVEKIT)


def remove(stores: Stores, docker: Docker) -> None:
    clean_up(docker, stores, (LIVEKIT, FILES, MAILBOX))


# The data


async def prepare(values: Mapping[str, str], stores: Stores, places: Places) -> None:
    """The schema, one development account for each role, and a place for files."""
    core = core_settings(values, stores)
    await migrate(core)
    storage = StorageSettings(
        _env_file=None,  # type: ignore[call-arg]
        azure_storage_account=ACCOUNT,
        azure_storage_key=SecretStr(values["AZURE_STORAGE_KEY"]),
        azure_storage_endpoint=f"{places.storage}/{ACCOUNT}",
    )
    for attempt in range(20):
        try:
            await ensure_storage(storage, [places.app, places.portal])
            break
        except Exception:
            if attempt == 19:
                raise
            await asyncio.sleep(1)
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        await seed_identity(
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
    finally:
        await db.dispose()
        await admin.dispose()


# The programs


def _ready(api: str) -> bool:
    """The API takes sign-ins only when its queue and database are reached; a page that needs a
    key says so by then, and an error before."""
    try:
        return httpx.get(f"{api}/api/v1/public/jobs", timeout=5, trust_env=False).status_code == 401
    except httpx.HTTPError:
        return False


async def start_programs(
    processes: Processes, places: Places, folder: Path, say: Callable[[str], None]
) -> None:
    part = "hirevion_devcli.whole_path_part"
    say("Starting the API, the interviewer and the code runner")
    processes.start("api", part, "api", str(places.ports.api))
    processes.start("vendors", part, "vendors", str(places.ports.vendors), str(SEED))
    processes.start("runner", part, "runner")
    await processes.wait_for("api", lambda: _ready(places.api), 240)
    await processes.wait_for(
        "vendors", lambda: any(one["what"] == "ready" for one in read_notes(folder)), 240
    )
    processes.start("interviewer", part, "agent")
    await processes.wait_for(
        "interviewer", lambda: "registered worker" in processes.log("interviewer"), 300
    )
    await processes.wait_for("runner", lambda: "takes jobs" in processes.log("runner"), 120)


def _build(root: Path, pnpm: str, say: Callable[[str], None]) -> None:
    for what, command in build_commands(pnpm):
        say(f"Building {what}")
        done = subprocess.run(  # noqa: S603 - our own scripts
            command, cwd=root, check=False, capture_output=True, text=True, encoding="utf-8"
        )
        if done.returncode != 0:
            raise StackError(f"Building {what} failed:\n{(done.stdout + done.stderr)[-2000:]}")


def _prints_reports() -> bool:
    """Whether the browser is there that the API makes a report's PDF with."""
    with sync_playwright() as playwright:
        return Path(playwright.chromium.executable_path).exists()


def _tools(docker: Docker) -> tuple[str, str]:
    """pnpm and ffmpeg; whatever is missing is said before anything is started."""
    pnpm = shutil.which("pnpm")
    if shutil.which("docker") is None or pnpm is None:
        raise StackError("Docker and pnpm are needed (`uv run hv doctor` says more).")
    ffmpeg = shutil.which("ffmpeg") or portable_ffmpeg()
    if ffmpeg is None:
        raise StackError(f"The recording can't be put together without ffmpeg: {GET_IT}.")
    if docker(["docker", "image", "inspect", "--format", "{{.Id}}", CODE_IMAGE]).returncode != 0:
        raise StackError(
            "The image that runs a candidate's code is missing: run `uv run hv code-images python`."
        )
    if not _prints_reports():
        raise StackError(
            "The browser that makes a report's PDF is missing: run "
            "`uv run playwright install chromium`."
        )
    return pnpm, ffmpeg


def run(
    root: Path,
    *,
    build: bool = True,
    say: Callable[[str], None] = print,
) -> int:
    """Walks the path once; the browser test's exit code, or 1 when a program had an error.
    `build` False serves the last builds."""
    pnpm, ffmpeg = _tools(run_docker)
    folder = root / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    if build:
        _build(root, pnpm, say)
    lan = own_address()
    places = find_places(lan)
    stores = Stores(NAME, places.ports.postgres, places.ports.valkey)
    values = generate_local_secrets()
    livekit = ("whole-path", secrets.token_hex(24))
    remove(stores, run_docker)  # what a killed run left
    try:
        say("Starting a database, a queue, a file store, a mailbox and a media server")
        compose = (root / COMPOSE).read_text(encoding="utf-8")
        start_stores(root, stores, values, run_docker)
        _start_files(compose, values, places, run_docker)
        _start_mailbox(compose, places, run_docker)
        _start_livekit(compose, places, lan, livekit, run_docker)
        asyncio.run(prepare(values, stores, places))
        write_set(folder / "set", secrets.token_hex(3))
        write_voice(folder / "voice")
        env = program_environment(os.environ, values, stores, places, livekit, ffmpeg)
        with Alive() as alive:
            programs = folder / "programs"
            processes = Processes(root, programs, env, alive)
            try:
                asyncio.run(start_programs(processes, places, programs, say))
                say("Walking the path: a picture of each step is kept in " + FOLDER.as_posix())
                suite = suite_environment(
                    os.environ, values, places, folder, alive=programs / "alive"
                )
                code = _walk(root, playwright_command(pnpm), suite)
                return code or _look_at_logs(processes, say)
            finally:
                asyncio.run(processes.stop())
    finally:
        _keep_livekit_log(folder)
        remove(stores, run_docker)


def _walk(root: Path, command: Sequence[str], env: Mapping[str, str]) -> int:
    # Ctrl+C reaches the browser's side too, which then ends its browsers and servers; if it is
    # left alone, it ends itself when the run's file is gone (the config watches it).
    return subprocess.run(  # noqa: S603 - our own suite
        list(command), check=False, cwd=root, env=dict(env)
    ).returncode


def _look_at_logs(processes: Processes, say: Callable[[str], None]) -> int:
    code = 0
    for name in ("api", "interviewer", "runner"):
        for line in troubles(processes.log(name)):
            say(f"The {name} had an error nobody saw: {line}")
            code = 1
    return code


def _keep_livekit_log(folder: Path) -> None:
    """LiveKit's own words, without the tokens it is sent in addresses."""
    log = run_docker(["docker", "logs", LIVEKIT])
    words = re.sub(r"access_token=[^&\s\"]+", "access_token=…", log.stdout + log.stderr)
    with contextlib.suppress(OSError):
        (folder / "livekit.log").write_text(words, encoding="utf-8")
