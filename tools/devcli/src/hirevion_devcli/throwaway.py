"""A database and a queue for one run, thrown away afterwards: what `hv identity-e2e` and
`hv load-resumes` stand on. Each run names its own containers and ports, which the local stack
doesn't use, and makes its own secrets; nothing here reads a developer's `.env`."""

from __future__ import annotations

import re
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import httpx
from pydantic import SecretStr

from hirevion_core.settings import CoreSettings

COMPOSE = Path("infrastructure/local/compose.yaml")
FAST_WRITES = ("-c", "fsync=off", "-c", "synchronous_commit=off", "-c", "full_page_writes=off")


@dataclass(frozen=True, slots=True)
class Stores:
    name: str
    """The start of every container's name."""
    postgres_port: int
    valkey_port: int

    @property
    def postgres(self) -> str:
        return f"{self.name}-postgres"

    @property
    def valkey(self) -> str:
        return f"{self.name}-valkey"

    @property
    def network(self) -> str:
        return self.name


class StackError(Exception):
    """The run couldn't start; the message says why."""


Docker = Callable[[Sequence[str]], "subprocess.CompletedProcess[str]"]


def run_docker(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 (fixed commands, never a shell)
        list(command), check=False, capture_output=True, text=True, encoding="utf-8"
    )


def compose_image(compose: str, service: str) -> str:
    """The image the local stack pins for `service`, so that this suite runs the same one."""
    found = re.search(rf"(?ms)^  {re.escape(service)}:\n(?:    .*?\n)*?    image: (\S+)$", compose)
    if found is None:
        raise StackError(f"{COMPOSE.as_posix()} has no image for {service}")
    return found.group(1)


def core_settings(values: Mapping[str, str], stack: Stores) -> CoreSettings:
    return CoreSettings(
        _env_file=None,  # type: ignore[call-arg]
        postgres_host="127.0.0.1",
        postgres_port=stack.postgres_port,
        postgres_db="hirevion",
        postgres_user="hirevion",
        postgres_password=SecretStr(values["POSTGRES_PASSWORD"]),
        postgres_app_password=SecretStr(values["POSTGRES_APP_PASSWORD"]),
        postgres_relay_password=SecretStr(values["POSTGRES_RELAY_PASSWORD"]),
        valkey_host="127.0.0.1",
        valkey_port=stack.valkey_port,
        valkey_password=SecretStr(values["VALKEY_PASSWORD"]),
    )


def clean_up(docker: Docker, stack: Stores, others: Sequence[str] = ()) -> None:
    docker(["docker", "rm", "--force", "--volumes", *others, stack.valkey, stack.postgres])
    docker(["docker", "network", "rm", stack.network])


def must(docker: Docker, command: Sequence[str], what: str) -> str:
    result = docker(command)
    if result.returncode != 0:
        raise StackError(f"{what}: {result.stderr.strip()[-600:]}")
    return result.stdout


def wait_until(
    what: str, ready: Callable[[], bool], seconds: int, docker: Docker, name: str
) -> None:
    """Until `ready`; a container that stopped, or never gets there, is shown by its last words."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if ready():
            return
        state = docker(["docker", "inspect", "--format", "{{.State.Running}}", name])
        if state.returncode == 0 and state.stdout.strip() == "false":
            break
        time.sleep(2)
    log = docker(["docker", "logs", "--tail", "400", name])
    raise StackError(f"{what} didn't start.\n{last_words(log.stdout + log.stderr)}")


def last_words(log: str) -> str:
    """The lines that name a failure, or else the last ones; in characters any console shows."""
    lines = log.splitlines()
    told = [line for line in lines if re.search(r"error|exception|fatal", line, re.IGNORECASE)]
    words = "\n".join(line[:600] for line in (told or lines)[-15:])
    return words.encode("ascii", "replace").decode()


def answers(url: str) -> bool:
    try:
        return httpx.get(url, timeout=5, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def start_stores(
    root: Path, stack: Stores, values: Mapping[str, str], docker: Docker, *, durable: bool = False
) -> None:
    """A database and a Valkey of their own. `durable` keeps the database's usual writing to disk,
    for a run that measures time."""
    compose = (root / COMPOSE).read_text(encoding="utf-8")
    must(docker, ["docker", "network", "create", stack.network], "Docker isn't answering")
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", stack.postgres, "--network", stack.network),
            *("--publish", f"127.0.0.1:{stack.postgres_port}:5432", "--memory", "768m"),
            *("--env", "POSTGRES_USER=hirevion", "--env", "POSTGRES_DB=hirevion"),
            *("--env", f"POSTGRES_PASSWORD={values['POSTGRES_PASSWORD']}"),
            compose_image(compose, "postgres"),
            # It is thrown away, so it needn't survive a power cut.
            *(() if durable else FAST_WRITES),
        ],
        "The database didn't start",
    )
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", stack.valkey, "--network", stack.network),
            *("--publish", f"127.0.0.1:{stack.valkey_port}:6379", "--memory", "256m"),
            # For `valkey-cli` inside, which the tests use to forget rate limits.
            *("--env", f"REDISCLI_AUTH={values['VALKEY_PASSWORD']}"),
            compose_image(compose, "valkey"),
            *("valkey-server", "--save", "", "--requirepass", values["VALKEY_PASSWORD"]),
        ],
        "Valkey didn't start",
    )

    def accepts() -> bool:
        # Over TCP: while it creates the database, the server listens on its socket only.
        asked = ["docker", "exec", stack.postgres, "pg_isready", "--host", "127.0.0.1", "--quiet"]
        return docker(asked).returncode == 0

    wait_until("The database", accepts, 120, docker, stack.postgres)
    extensions = "".join(
        f"CREATE EXTENSION IF NOT EXISTS {name};" for name in ("vector", "pg_trgm", "citext")
    )
    psql(docker, stack, extensions)


def psql(docker: Docker, stack: Stores, statement: str) -> None:
    command = ["docker", "exec", stack.postgres, "psql", "-U", "hirevion", "-d", "hirevion", "-q"]
    must(docker, [*command, "-c", statement], "The database refused its set-up")


def stop(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=20)
