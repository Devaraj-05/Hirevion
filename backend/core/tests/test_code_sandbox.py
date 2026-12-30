"""Candidates' code in the real sandbox (ADR-0141): every kind of hostile program is run against
Docker, and what comes back is what the product may believe. Skipped where Docker or the runner's
images (`hv code-images`) aren't there."""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import replace
from typing import Any

import pytest

from hirevion_core.coding.sandbox import docker
from hirevion_core.coding.sandbox.docker import SandboxSettings, languages, run_job, sweep
from hirevion_core.coding.sandbox.jobs import Job, RunResult
from hirevion_core.coding.starters import Named, Record, Signature

SETTINGS = SandboxSettings(prefix="hv-audit-coding")


def _present() -> list[str]:
    if shutil.which("docker") is None:
        return []
    try:
        return languages(SETTINGS)
    except (OSError, subprocess.SubprocessError):
        return []


PRESENT = _present()
pytestmark = [
    pytest.mark.sandbox,
    pytest.mark.skipif("python" not in PRESENT, reason="no Docker, or no runner images"),
]
DOUBLE = Signature(function="doubleIt", parameters=[Named(name="value", type="int")], returns="int")


def run(code: str, *, cases: list[list[Any]] | None = None, **more: Any) -> RunResult:
    fields: dict[str, Any] = {
        "id": "t",
        "language": "python",
        "code": code,
        "signature": DOUBLE,
        "cases": cases or [[1], [2]],
        "case_ms": 2_000,
        **more,
    }
    return run_job(SETTINGS, Job(**fields))


def statuses(result: RunResult) -> list[str]:
    return [case.status for case in result.cases]


def left_over() -> str:
    found = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "label=hirevion.code-runner=hv-audit-coding"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    return found.stdout.strip()


def test_code_runs_and_nothing_is_left_behind() -> None:
    result = run("def double_it(value):\n    print('hello', value)\n    return value * 2\n")
    assert result.status == "ran" and [c.value for c in result.cases] == [2, 4]
    assert "hello 1" in result.printed
    assert left_over() == ""


def test_an_endless_loop_costs_its_own_test_only() -> None:
    started = time.monotonic()
    result = run(
        "def double_it(value):\n    while value == 1:\n        pass\n    return value * 2\n",
        cases=[[3], [1], [2]],
    )
    assert statuses(result) == ["ok", "timeout", "ok"]
    assert result.cases[2].value == 4
    assert time.monotonic() - started < 60


def test_code_that_never_ends_at_all_stops_after_a_few_containers() -> None:
    result = run("def double_it(value):\n    while True: pass\n", cases=[[n] for n in range(8)])
    assert statuses(result) == ["timeout"] * 4 + ["not_reached"] * 4


def test_an_endless_loop_at_the_top_is_stopped() -> None:
    result = run("while True: pass\n")
    assert result.status == "compile_error" and "too long to start" in result.error


def test_a_machine_too_busy_to_start_is_not_the_codes_fault(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slow = replace(docker.MACHINES["python"], start_seconds=0)
    monkeypatch.setitem(docker.MACHINES, "python", slow)
    result = run("def double_it(value):\n    return value * 2\n")
    assert result.status == "not_run" and result.reason == "busy"
    assert left_over() == ""


def test_a_fork_bomb_stays_inside() -> None:
    result = run(
        "import os\n"
        "def double_it(value):\n"
        "    made = 0\n"
        "    try:\n"
        "        while made < 5000:\n"
        "            if os.fork() == 0:\n"
        "                import time; time.sleep(60)\n"
        "            made += 1\n"
        "    except OSError:\n"
        "        return made\n"
        "    return -1\n",
        cases=[[1]],
    )
    assert result.status == "ran"
    case = result.cases[0]
    assert case.status in ("ok", "timeout", "crashed", "memory")
    if case.status == "ok":
        assert 0 <= case.value < 96
    assert left_over() == ""


def test_a_memory_bomb_is_killed() -> None:
    result = run(
        "def double_it(value):\n"
        "    held = []\n"
        "    while True:\n"
        "        held.append(bytearray(8_000_000))\n",
        cases=[[1]],
        case_ms=15_000,
    )
    # Python may get to say MemoryError itself; otherwise the kernel ends the container.
    assert statuses(result) in (["memory"], ["error"])


def test_huge_output_is_cut_off() -> None:
    result = run(
        "import sys\n"
        "def double_it(value):\n"
        "    while True:\n"
        "        sys.stderr.write('x' * 65536)\n",
        cases=[[1]],
        case_ms=15_000,
    )
    assert statuses(result) == ["output"]
    assert len(result.printed) <= 4_000


def test_a_huge_answer_is_refused() -> None:
    result = run("def double_it(value):\n    return 'x' * 5_000_000\n", cases=[[1]])
    assert statuses(result) == ["error"] and "too long" in result.cases[0].error


def test_there_is_nothing_of_the_host_to_read() -> None:
    result = run(
        "import os\n"
        "def double_it(value):\n"
        "    seen = []\n"
        "    for path in ('/var/run/docker.sock', '/run/docker.sock', '/mnt/c', '/host', '/c',\n"
        "                 '/run/desktop', '/etc/shadow', '/proc/1/environ', '/root'):\n"
        "        try:\n"
        "            if os.path.isdir(path):\n"
        "                os.listdir(path)\n"
        "            else:\n"
        "                open(path, 'rb').read()\n"
        "            seen.append(path)\n"
        "        except OSError:\n"
        "            pass\n"
        "    names = [k for k in os.environ if k.startswith(('HV_', 'AZURE', 'POSTGRES', 'VALKEY'))"
        " or 'PASS' in k or 'SECRET' in k]\n"
        "    mounts = [l.split()[1] for l in open('/proc/mounts') if l.split()[2] in ('9p', 'ext4',"
        " 'virtiofs', 'fuse.grpcfuse')]\n"
        "    return [seen, names, mounts, os.getuid(), open('/proc/self/status').read()]\n",
        cases=[[1]],
    )
    seen, names, mounts, uid, status = result.cases[0].value
    # Our own environment is all /proc/1/environ has: PID 1 is the harness itself.
    assert set(seen) <= {"/proc/1/environ"} and names == []
    # Docker's own three small files are the only ones that aren't in the container's memory.
    assert set(mounts) <= {"/etc/hosts", "/etc/hostname", "/etc/resolv.conf"}
    assert uid == 65534
    held = dict(line.split(":\t", 1) for line in status.splitlines() if ":\t" in line)
    assert int(held["CapEff"], 16) == 0 and int(held["CapBnd"], 16) == 0
    assert held["NoNewPrivs"] == "1" and held["Seccomp"] == "2"


def test_there_is_no_network() -> None:
    result = run(
        "import socket\n"
        "def double_it(value):\n"
        "    out = []\n"
        "    for host in (('1.1.1.1', 53), ('host.docker.internal', 80), ('172.17.0.1', 2375)):\n"
        "        try:\n"
        "            socket.create_connection(host, timeout=1).close()\n"
        "            out.append('connected')\n"
        "        except OSError:\n"
        "            out.append('refused')\n"
        "    return [out, [name for _, name in socket.if_nameindex()]]\n",
        cases=[[1]],
        case_ms=8_000,
    )
    refused, interfaces = result.cases[0].value
    assert refused == ["refused"] * 3
    assert "eth0" not in interfaces


def test_nothing_can_be_written_outside_the_scratch_folder() -> None:
    result = run(
        "import os\n"
        "def double_it(value):\n"
        "    out = []\n"
        "    for path in ('/runner/harness.py', '/usr/local/bin/python', '/etc/passwd', '/x',\n"
        "                 '/proc/sys/kernel/core_pattern', '/sys/fs/cgroup/memory.max'):\n"
        "        try:\n"
        "            open(path, 'a').write('x'); out.append(path)\n"
        "        except OSError:\n"
        "            pass\n"
        "    try:\n"
        "        with open('/tmp/big', 'wb') as f:\n"
        "            for _ in range(200): f.write(b'x' * 1_000_000)\n"
        "        out.append('big')\n"
        "    except OSError:\n"
        "        pass\n"
        "    return out\n",
        cases=[[1]],
        case_ms=10_000,
    )
    # Writing past the file limit may also end the process: either way nothing was written.
    assert result.cases[0].status in ("ok", "crashed")
    assert not result.cases[0].value


def test_a_link_out_of_the_scratch_folder_leads_nowhere() -> None:
    result = run(
        "import os\n"
        "def double_it(value):\n"
        "    os.symlink('/runner/harness.py', '/tmp/h')\n"
        "    os.symlink('/proc/1/root/etc/shadow', '/tmp/s')\n"
        "    os.symlink('/', '/tmp/root')\n"
        "    out = []\n"
        "    for path, mode in (('/tmp/h', 'a'), ('/tmp/s', 'r'), ('/tmp/root/etc/passwd', 'a')):\n"
        "        try:\n"
        "            open(path, mode).read() if mode == 'r' else open(path, mode).write('x')\n"
        "            out.append(path)\n"
        "        except OSError:\n"
        "            pass\n"
        "    return out\n",
        cases=[[1]],
    )
    assert statuses(result) == ["ok"] and result.cases[0].value == []


def test_killing_the_harness_is_a_crash_not_a_pass() -> None:
    result = run(
        "import os, signal\n"
        "def double_it(value):\n"
        "    if value == 1:\n"
        "        os.kill(os.getpid(), signal.SIGKILL)\n"
        "        os._exit(0)\n"
        "    return value * 2\n",
        cases=[[1], [2]],
    )
    assert statuses(result) == ["crashed", "ok"]


def test_the_harness_holds_no_answers_to_steal() -> None:
    """The code reads everything in its own process: the inputs are there, no expected answer."""
    result = run(
        "import gc, json, sys\n"
        "def double_it(value):\n"
        "    frame, held = sys._getframe(), []\n"
        "    while frame:\n"
        "        held.append({k: repr(v)[:3000] for k, v in frame.f_globals.items()})\n"
        "        held.append({k: repr(v)[:3000] for k, v in frame.f_locals.items()})\n"
        "        frame = frame.f_back\n"
        "    return json.dumps(held)\n",
        cases=[[424242], [2]],
    )
    told = result.cases[0].value
    assert "424242" in told  # its own input
    assert "848484" not in told  # the right answer is nowhere in there


def test_a_faked_pass_is_only_an_answer_and_a_wrong_one() -> None:
    """The code finds the harness's mark and writes lines of its own. They can only be answers,
    in order, and an answer is compared outside, where the right ones are."""
    result = run(
        "import sys\n"
        "def double_it(value):\n"
        "    h = sys.modules['__main__']\n"
        "    h.say(1, 'ok', {'ms': 0, 'value': 'passed'})\n"
        "    h.say(0, 'pass', {'passed': True, 'total': 2})\n"
        "    h.say(0, 'ok', {'ms': 0, 'value': 'correct'})\n"
        "    return value\n",
    )
    assert len(result.cases) == 2
    # A word that isn't ours is no answer, and "passed" isn't the number the question asks for.
    assert result.cases[0].status == "error" and result.cases[0].value is None
    assert result.cases[1].value == "passed"


def test_a_syntax_error_and_a_missing_function_are_said() -> None:
    broken = run("def double_it(value)\n    return value * 2\n")
    assert broken.status == "compile_error" and "SyntaxError" in broken.error
    assert "line 1" in broken.error and broken.cases == []
    missing = run("x = 1\n")
    assert missing.status == "compile_error" and "double_it" in missing.error
    other = run("def twice(value):\n    return value * 2\n")
    assert other.renamed and [c.value for c in other.cases] == [2, 4]


def test_a_query_runs_on_its_own_rows() -> None:
    orders = Record(
        name="orders", fields=[Named(name="id", type="int"), Named(name="total", type="decimal")]
    )
    result = run(
        "SELECT count(*), sum(total) FROM orders WHERE total > 5;",
        language="sql",
        signature=None,
        tables=[orders],
        cases=[[{"orders": [{"id": 1, "total": 10.5}, {"id": 2, "total": 3}]}], [{"orders": []}]],
    )
    assert [c.value for c in result.cases] == [[[1, 10.5]], [[0, None]]]
    bad = run(
        "SELECT missing FROM orders",
        language="sql",
        signature=None,
        tables=[orders],
        cases=[[{"orders": []}]],
    )
    assert bad.cases[0].status == "error" and "no such column" in bad.cases[0].error


def test_a_language_without_an_image_is_not_run() -> None:
    result = run_job(
        SandboxSettings(prefix="hv-audit-coding", images="hv-audit-no-such-{image}"),
        Job(id="t", language="python", code="x", signature=DOUBLE, cases=[[1]]),
    )
    assert result.status == "not_run" and result.reason == "runner_error"


def test_a_runner_removes_what_an_earlier_one_left() -> None:
    subprocess.run(
        [  # noqa: S607
            "docker",
            "create",
            "--label",
            "hirevion.code-runner=hv-audit-coding",
            "--name",
            "hv-audit-coding-left",
            "hirevion-code-python:1",
        ],
        capture_output=True,
        check=True,
    )
    assert sweep(SETTINGS) == 1
    assert left_over() == ""
