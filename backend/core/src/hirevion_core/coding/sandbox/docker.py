"""One job in one disposable container (ADR-0141).

The container has no network, no mounts, a read-only root, a small scratch folder in memory, a
user without rights, no capabilities, no way to gain any, Docker's own seccomp filter, and limits
on memory, processors, processes, open files and file size. What it needs comes in through its
standard input. Everything about time and output is decided out here, where the code can't reach:
a test that takes too long or prints too much ends the container, and a new one goes on with the
test after it.

This module calls the `docker` command and blocks: the service runs it in threads.
"""

from __future__ import annotations

import base64
import json
import logging
import queue
import secrets
import subprocess
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import IO, Any

from hirevion_core.coding.cases import BadCase, expand
from hirevion_core.coding.sandbox.drivers import (
    COMPILED,
    MACHINES,
    Machine,
    read_tokens,
    result_type,
    stdin_for,
)
from hirevion_core.coding.sandbox.jobs import (
    ERROR_MAX,
    PRINTED_MAX,
    CaseResult,
    CaseStatus,
    Job,
    RunResult,
    not_run,
)
from hirevion_core.coding.starters import BadSignature, plan_of

log = logging.getLogger(__name__)

OUTPUT_MAX = 8 * 1024 * 1024
"""The most a container may write before it is stopped, answers and prints together."""
RESTARTS_MAX = 3
"""How often a run goes on in a new container after a test stopped one. The tests after that are
`not_reached`."""
LABEL = "hirevion.code-runner"
IMAGES = ("python", "node", "java", "cpp", "go", "csharp")


@dataclass(frozen=True, slots=True)
class SandboxSettings:
    docker: str = "docker"
    images: str = "hirevion-code-{image}:1"
    """The images' name; `{image}` is one of `IMAGES`."""
    prefix: str = "hirevion-code"
    """What the containers' names start with; only these are ever removed."""
    runtime: str = ""
    """A stronger runtime for production: `runsc` (gVisor), `kata-runtime`. Empty: the default."""
    cpus: float = 1.0
    seccomp: str = ""
    """A stricter seccomp profile's path. Empty: Docker's own."""


def command(settings: SandboxSettings, name: str, machine: Machine) -> list[str]:
    """The `docker run` that locks the container down."""
    memory = f"{machine.memory_mb}m"
    scratch = "rw,nosuid,nodev,size=96m,mode=1777" + (
        # Docker's own default is noexec, so what is compiled there has to be allowed to run.
        ",exec" if machine.executes_tmp else ",noexec"
    )
    line = [
        settings.docker,
        "run",
        "--interactive",
        "--name",
        name,
        "--label",
        f"{LABEL}={settings.prefix}",
        "--pull=never",
        "--network=none",
        "--read-only",
        f"--tmpfs=/tmp:{scratch}",
        "--user=65534:65534",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--memory={memory}",
        f"--memory-swap={memory}",
        f"--cpus={settings.cpus:g}",
        "--pids-limit=96",
        "--ulimit=nofile=256:256",
        "--ulimit=fsize=67108864:67108864",
        "--ulimit=core=0:0",
        "--ipc=none",
        "--log-driver=none",
        "--hostname=sandbox",
        "--stop-timeout=1",
    ]
    if settings.runtime:
        line.append(f"--runtime={settings.runtime}")
    if settings.seccomp:
        line.append(f"--security-opt=seccomp={settings.seccomp}")
    return [*line, settings.images.format(image=machine.image)]


@dataclass(slots=True)
class _Seen:
    """What one container said, as it says it."""

    lines: queue.Queue[bytes | None] = field(default_factory=lambda: queue.Queue(maxsize=1_000))
    printed: bytearray = field(default_factory=bytearray)
    written: int = 0
    flooded: bool = False


def _answers(stream: IO[bytes], seen: _Seen, stop: threading.Event) -> None:
    """The lines on stdout, until there are too many bytes."""
    held = b""
    while chunk := stream.read1(65_536):  # type: ignore[attr-defined]
        seen.written += len(chunk)
        if seen.written > OUTPUT_MAX:
            seen.flooded = True
            break
        *whole, held = (held + chunk).split(b"\n")
        for line in whole:
            if line:
                while not stop.is_set():
                    with suppress(queue.Full):
                        seen.lines.put(line, timeout=0.5)
                        break
    while not stop.is_set():
        with suppress(queue.Full):
            seen.lines.put(None, timeout=0.5)
            break


def _prints(stream: IO[bytes], seen: _Seen) -> None:
    """What the code printed: the start of it is kept, too much of it ends the run."""
    while chunk := stream.read1(65_536):  # type: ignore[attr-defined]
        seen.written += len(chunk)
        if len(seen.printed) < PRINTED_MAX:
            seen.printed += chunk[: PRINTED_MAX - len(seen.printed)]
        if seen.written > OUTPUT_MAX:
            seen.flooded = True
            with suppress(queue.Full):
                seen.lines.put_nowait(None)
            break


def _feed(stream: IO[bytes], data: bytes) -> None:
    with suppress(OSError, ValueError):
        stream.write(data)
        stream.close()


@dataclass(slots=True)
class _Outcome:
    """How far one container got."""

    loading: bool = False
    """The machine is up and the code compiled: from here on the time is the code's own."""
    ready: bool = False
    renamed: bool = False
    fault: tuple[str, str] | None = None
    """What stopped the code before the first test: the word and the message."""
    results: dict[int, CaseResult] = field(default_factory=dict)
    ended: CaseStatus | None = None
    """Why the container stopped in the middle of a test."""
    printed: str = ""


def _clean(text: str, limit: int) -> str:
    """Text out of the sandbox, fit to store and show: no control characters, no end of it."""
    kept = "".join(ch for ch in text if ch in "\n\t" or (ch.isprintable() and ch != "\ufffe"))
    return kept.replace("/tmp/", "")[:limit]  # noqa: S108  # nosec B108 - inside the sandbox


def _case(word: str, body: str, job: Job) -> CaseResult:
    try:
        if word == "ok":
            given = json.loads(body)
            ms = given.get("ms")
            return CaseResult(
                status="ok", value=given["value"], ms=ms if isinstance(ms, int) else None
            )
        if word == "error":
            return CaseResult(status="error", error=_clean(str(json.loads(body)), ERROR_MAX))
        if word == "err":
            told = bytes.fromhex(body.strip()[1:]).decode("utf-8", "replace")
            return CaseResult(status="error", error=_clean(told, ERROR_MAX))
        if word == "tok" and job.signature is not None:
            plan = plan_of(job.signature)
            kind = result_type(plan)
            value = read_tokens(body, kind, plan) if kind is not None else None
            return CaseResult(status="ok", value=value)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    return CaseResult(status="error", error="The result couldn't be read")


def _once(
    settings: SandboxSettings, job: Job, machine: Machine, cases: Sequence[tuple[int, list[Any]]]
) -> _Outcome:
    """One container, from its start to its end: it is always removed."""
    nonce = secrets.token_hex(16)
    name = f"{settings.prefix}-{secrets.token_hex(6)}"
    given = stdin_for(job, nonce, cases)
    outcome = _Outcome()
    seen = _Seen()
    stop = threading.Event()
    process = subprocess.Popen(  # noqa: S603 (our own command; the code is on stdin)
        command(settings, name, machine),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdin and process.stdout and process.stderr  # noqa: S101 (typing)
    threads = [
        threading.Thread(target=_feed, args=(process.stdin, given), daemon=True),
        threading.Thread(target=_answers, args=(process.stdout, seen, stop), daemon=True),
        threading.Thread(target=_prints, args=(process.stderr, seen), daemon=True),
    ]
    for thread in threads:
        thread.start()
    waiting = [index for index, _ in cases]
    mark = nonce.encode()
    deadline = time.monotonic() + machine.start_seconds
    try:
        while waiting:
            try:
                line = seen.lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                outcome.ended = "timeout"
                break
            if line is None:
                outcome.ended = "output" if seen.flooded else "crashed"
                break
            head, _, rest = line.decode("utf-8", "replace").partition(" ")
            if head.encode() != mark:
                continue  # something the code wrote itself
            number, _, rest = rest.partition(" ")
            word, _, body = rest.partition(" ")
            if number == "-1":
                if word == "loading":
                    if not outcome.loading:
                        outcome.loading = True
                        deadline = time.monotonic() + machine.start_seconds
                    continue
                if word == "ready":
                    outcome.loading = outcome.ready = True
                    outcome.renamed = '"renamed": true' in body or '"renamed":true' in body
                    deadline = time.monotonic() + job.case_ms / 1000
                    continue
                with suppress(ValueError):
                    told = (
                        base64.b64decode(body).decode("utf-8", "replace")
                        if word == "compile64"
                        else str(json.loads(body))
                    )
                    outcome.fault = (word, _clean(told, PRINTED_MAX))
                    break
                outcome.fault = (word, "")
                break
            # Tests are answered in order, once each. Anything else was not our harness.
            if not outcome.ready or number != str(waiting[0]):
                continue
            outcome.results[waiting.pop(0)] = _case(word, body, job)
            deadline = time.monotonic() + job.case_ms / 1000
        if outcome.ended == "crashed" and _ran_out_of_memory(settings, name):
            outcome.ended = "memory"
    finally:
        stop.set()
        removed = _remove(settings, name)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=10)
        if process.poll() is None:
            process.kill()
            process.wait()
        if not removed:
            # A busy Docker may only make the container after we gave up on it.
            _remove(settings, name)
        for thread in threads:
            thread.join(timeout=2)
    outcome.printed = _clean(bytes(seen.printed).decode("utf-8", "replace"), PRINTED_MAX)
    if not outcome.ready and outcome.fault is None and process.returncode in (125, 126, 127):
        raise RunnerError(outcome.printed[:300])
    return outcome


class RunnerError(RuntimeError):
    """Docker itself couldn't start the container: our side, never the candidate's."""


def _docker(settings: SandboxSettings, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603 (our own command)
        [settings.docker, *args], capture_output=True, timeout=30, check=False
    )


def _ran_out_of_memory(settings: SandboxSettings, name: str) -> bool:
    with suppress(subprocess.TimeoutExpired):
        # The exit code arrives a moment after the output ends.
        _docker(settings, "wait", name)
        state = _docker(settings, "inspect", "-f", "{{.State.OOMKilled}}", name)
        return state.stdout.strip() == b"true"
    return False


def _remove(settings: SandboxSettings, name: str) -> bool:
    """Whether there was a container to remove: Docker answers with the names it removed."""
    try:
        return name.encode() in _docker(settings, "rm", "--force", name).stdout
    except subprocess.TimeoutExpired:
        log.warning("The container %s wasn't removed in time", name)
        return False


def sweep(settings: SandboxSettings) -> int:
    """Removes what an earlier runner of this name left behind (it died in the middle of a run)."""
    found = _docker(
        settings, "ps", "--all", "--quiet", "--filter", f"label={LABEL}={settings.prefix}"
    )
    names = found.stdout.decode().split()
    if names:
        _docker(settings, "rm", "--force", *names)
    return len(names)


def languages(settings: SandboxSettings) -> list[str]:
    """The languages whose image is here."""
    present = set()
    for image in IMAGES:
        name = settings.images.format(image=image)
        with suppress(subprocess.TimeoutExpired, OSError):
            if _docker(settings, "image", "inspect", "-f", "{{.Id}}", name).returncode == 0:
                present.add(image)
    return [language for language, machine in MACHINES.items() if machine.image in present]


def run_job(settings: SandboxSettings, job: Job) -> RunResult:
    """Runs a job to its end. Raises nothing the candidate's code can cause."""
    machine = MACHINES.get(job.language)
    if machine is None or (job.language in COMPILED and job.signature is None):
        return not_run("language")
    started = time.monotonic()
    try:
        shifts = job.shifts or [0] * len(job.cases)
        cases = [(index, expand(args, shifts[index])) for index, args in enumerate(job.cases)]
        results: dict[int, CaseResult] = {}
        printed, renamed, error = "", False, ""
        left = cases
        for _ in range(RESTARTS_MAX + 1):
            outcome = _once(settings, job, machine, left)
            results |= outcome.results
            printed = printed or outcome.printed
            renamed = renamed or outcome.renamed
            if outcome.fault is not None and not results:
                word, error = outcome.fault
                error = error or "The code stopped before the first test"
                log.info("A run stopped before its tests: %s", word)
                break
            left = [case for case in left if case[0] not in results]
            if not left:
                break
            if not outcome.loading and not results:
                # A machine too busy to start a container or a compiler isn't the code's fault.
                log.warning("A run didn't get to the code: %s", outcome.ended)
                return not_run("busy")
            if not outcome.ready and not results:
                error = {
                    "timeout": "The code took too long to start",
                    "memory": "The code used too much memory before the first test",
                    "output": "The code printed too much before the first test",
                }.get(outcome.ended or "", "The code stopped before the first test")
                break
            # The test it stopped in is this test's own result; the others get a new container.
            index = left[0][0]
            results[index] = CaseResult(status=outcome.ended or "crashed")
            left = left[1:]
            if not left:
                break
    except (BadCase, BadSignature, RunnerError, OSError, subprocess.SubprocessError) as problem:
        log.exception("A run couldn't be carried out")
        return not_run("language" if isinstance(problem, BadSignature) else "runner_error")
    return RunResult(
        status="compile_error" if error else "ran",
        error=error,
        cases=[]
        if error
        else [
            results.get(index, CaseResult(status="not_reached")) for index in range(len(job.cases))
        ],
        printed=printed,
        renamed=renamed,
        ms=int((time.monotonic() - started) * 1000),
    )
