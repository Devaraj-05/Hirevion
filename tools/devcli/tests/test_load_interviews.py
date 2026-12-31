"""The parts of `hv load-interviews` that need no Docker (audit Q154)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from hirevion_devcli import load_interviews, pc
from hirevion_devcli.cli import app
from hirevion_devcli.envfile import generate_local_secrets
from hirevion_devcli.load_figures import (
    AWAY,
    CONVERSATION_ONLY,
    MB,
    WITH_SOUND,
    Level,
    Next,
    Outcome,
    Turns,
    Use,
    as_json,
    checks,
    compare,
    container_total,
    container_use,
    level_figures,
    log_warnings,
    markdown,
    plateau,
    times,
    turns_of,
    used,
    write,
)
from hirevion_devcli.load_interviews import (
    Alive,
    Full,
    Options,
    Ports,
    Processes,
    Watch,
    environment,
    free_ports,
    groups,
    in_environment,
    levels_of,
    livekit_config,
    parts_of,
)
from hirevion_devcli.throwaway import StackError, Stores

SAID = [
    "With Python I measured timeouts first, then fixed locks.",
    "With Python I measured retries first, then fixed queues.",
    "I would like to stop the interview now, please.",
]
PORTS = Ports(5001, 5002, 5003, 5004, 5005, 5006, 5007, 5008)


# The command line


@pytest.mark.parametrize(
    ("text", "levels"), [("10,25,50", (10, 25, 50)), (" 50, 10 ,10", (10, 50)), ("3", (3,))]
)
def test_levels_run_from_the_smallest_up(text: str, levels: tuple[int, ...]) -> None:
    assert levels_of(text) == levels


@pytest.mark.parametrize("text", ["", "0", "ten", "10;25", "-5", "501", "2.5"])
def test_levels_must_be_numbers(text: str) -> None:
    with pytest.raises(ValueError, match="like 10,25,50"):
        levels_of(text)


def test_the_command_refuses_levels_it_cannot_read() -> None:
    result = CliRunner().invoke(app, ["load-interviews", "--interviews", "many"])
    assert result.exit_code == 2
    assert "--interviews" in result.output


@pytest.mark.parametrize("sound", [True, False])
def test_the_command_writes_the_report_and_fails_when_a_check_does(
    sound: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Options] = []
    level = good_level(sound)

    def run(root: Path, options: Options, *, say: Any) -> Outcome:
        asked.append(options)
        return Outcome("a PC", options.minutes, options.sound, [level])

    monkeypatch.setattr(load_interviews, "run", run)
    flag = "--sound" if sound else "--no-sound"
    command = ["load-interviews", "--interviews", "2", flag, "--minutes", "1", "--sessions", "1"]
    command += ["--json", str(tmp_path / "a.json"), "--report", str(tmp_path / "a.md")]
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 0, result.output
    assert asked == [Options((2,), sound, 1.0, 1)]
    kind = WITH_SOUND if sound else CONVERSATION_ONLY
    assert kind in (tmp_path / "a.md").read_text(encoding="utf-8").splitlines()[0]
    assert json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))["kind"] == kind

    level.turns = Turns(4, 3, 0, 1, 0)
    result = CliRunner().invoke(app, command)
    assert result.exit_code == 1
    assert "NO  No turn is lost or doubled" in result.output


def test_a_run_that_cannot_start_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    def run(*_: Any, **__: Any) -> Outcome:
        raise StackError("Docker isn't answering")

    monkeypatch.setattr(load_interviews, "run", run)
    result = CliRunner().invoke(app, ["load-interviews"])
    assert result.exit_code == 1
    assert "Docker isn't answering" in result.output


# What the processes are given


def test_no_vendor_can_be_called_and_nothing_of_the_developers_is_used() -> None:
    shell = {
        "PATH": "somewhere",
        "OPENAI_API_KEY": "real",
        "GEMINI_API_KEY": "real",
        "DEEPGRAM_API_KEY": "real",
        "ELEVENLABS_API_KEY": "real",
        "OPENROUTER_API_KEY": "real",
        "LIVEKIT_URL": "wss://somewhere.example",
        "HV_AI_PROFILE": "live",
        "POSTGRES_HOST": "db.example",
    }
    stores = Stores("test", PORTS.postgres, PORTS.valkey)
    values = generate_local_secrets()
    env = environment(shell, values, stores, PORTS, Options(sessions=4), ("key", "secret"))
    assert "real" not in env.values()
    assert env["PATH"] == "somewhere"
    assert env["HV_AI_PROFILE"] == "mock"
    assert env["LIVEKIT_URL"] == env["HV_LIVEKIT_PUBLIC_URL"] == "ws://127.0.0.1:5005"
    assert (env["POSTGRES_HOST"], env["POSTGRES_PORT"]) == ("127.0.0.1", "5001")
    assert env["VALKEY_PORT"] == "5002"
    assert env["HV_MEDIA_BACKEND"] == "livekit"
    assert env["HV_AGENT_MAX_SESSIONS"] == "4"
    assert env["POSTGRES_PASSWORD"] == values["POSTGRES_PASSWORD"]
    silent = environment(shell, values, stores, PORTS, Options(sound=False), ("key", "secret"))
    assert silent["HV_MEDIA_BACKEND"] == "fake"


def test_this_process_has_the_runs_settings_only_while_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HV_MAIL_KEY", "the shell's")
    monkeypatch.setenv("OPENAI_API_KEY", "real")
    with pytest.raises(StackError), in_environment({"HV_MAIL_KEY": "the run's"}):
        assert dict(os.environ) == {"HV_MAIL_KEY": "the run's"}
        raise StackError("stopped")
    assert os.environ["HV_MAIL_KEY"] == "the shell's"
    assert os.environ["OPENAI_API_KEY"] == "real"


def test_livekit_is_never_its_own_stun_server() -> None:
    config = livekit_config(PORTS, "192.168.1.5", "key", "secret")
    assert config["rtc"]["udp_port"] == PORTS.media_udp
    assert config["rtc"]["node_ip"] == "192.168.1.5"
    servers = config["rtc"]["stun_servers"]
    assert servers == [f"127.0.0.1:{PORTS.no_stun}"]
    assert str(PORTS.media_udp) not in servers[0]
    assert config["webhook"]["urls"] == ["http://host.docker.internal:5003/api/v1/livekit/webhook"]


def test_every_port_is_another_one() -> None:
    ports = free_ports("127.0.0.1")
    tcp = [ports.postgres, ports.valkey, ports.api, ports.vendors, ports.signal, ports.media_tcp]
    assert len(set(tcp)) == 6
    assert ports.media_udp != ports.no_stun


def test_one_candidate_in_five_drops_out_and_nobody_starts_at_the_same_moment() -> None:
    parts = parts_of([(f"i{n}", f"{n}@example.test") for n in range(25)], "org", "pw", Options())
    assert sum(part.drops for part in parts) == 5
    assert len({part.after for part in parts}) == len({part.seed for part in parts}) == 25
    assert {part.seconds for part in parts} == {180.0}
    dealt = groups(parts, 12)
    assert [len(group) for group in dealt] == [9, 8, 8]
    assert {part.interview for group in dealt for part in group} == {p.interview for p in parts}


# Its processes and the memory guard


async def test_the_processes_end_when_the_run_does(tmp_path: Path) -> None:
    code = (
        "import os, time\n"
        "from hirevion_interview_simulator.child import Notes\n"
        "Notes.of_this_process('api').note('ready')\n"
        "print('here', flush=True)\n"
        "time.sleep(120)\n"
    )
    (tmp_path / "waits.py").write_text(code, encoding="utf-8")
    with Alive() as alive:
        env = {**os.environ, "PYTHONPATH": str(tmp_path)}
        processes = Processes(tmp_path, tmp_path / "level", env, alive)
        processes.start("waits", "waits")
        await processes.wait_for("waits", lambda: "here" in processes.log("waits"), 60)
        began = time.monotonic()
        await processes.stop()
        assert processes.ended("waits")
        assert time.monotonic() - began < 10
    assert (tmp_path / "level" / "waits.log").exists()


async def test_a_process_that_fails_is_shown_by_its_last_words(tmp_path: Path) -> None:
    with Alive() as alive:
        processes = Processes(tmp_path, tmp_path / "level", os.environ, alive)
        processes.start("nothing", "no_such_module_at_all")
        with pytest.raises(StackError, match="no_such_module_at_all"):
            await processes.wait_for("nothing", lambda: False, 60)
        await processes.stop()


async def test_a_full_pc_also_ends_the_waiting_for_a_process_to_start(tmp_path: Path) -> None:
    (tmp_path / "waits.py").write_text("import time\ntime.sleep(3)\n", encoding="utf-8")
    full = asyncio.Event()
    full.set()
    with Alive() as alive:
        env = {**os.environ, "PYTHONPATH": str(tmp_path)}
        processes = Processes(tmp_path, tmp_path / "level", env, alive)
        processes.start("waits", "waits")
        with pytest.raises(Full):
            await processes.wait_for("waits", lambda: False, 60, full)
        await processes.stop()


async def test_the_run_stops_before_the_memory_is_used_up(monkeypatch: pytest.MonkeyPatch) -> None:
    free = iter([4 * 2**30, 3 * 2**30, 2**30])
    monkeypatch.setattr(pc, "memory", lambda: (16 * 2**30, next(free, 2**30)))

    async def at_once(_: float) -> None:
        await REAL_SLEEP(0)

    monkeypatch.setattr(load_interviews.asyncio, "sleep", at_once)

    def docker(_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, stdout="", stderr="")

    monkeypatch.setattr(load_interviews, "run_docker", docker)
    watch = Watch(NoDatabase(), {"hv-audit-load-lk": "livekit"})  # type: ignore[arg-type]
    async with watch():
        await asyncio.wait_for(watch.full.wait(), 10)
        assert watch.free[:3] == [4 * 2**30, 3 * 2**30, 2**30]
    assert watch.why().startswith("only 1.0 GB of memory were free")
    level = Level(2, True, 1, 2)
    watch.fill(level, None)
    assert level.memory_free_mb == 1024


REAL_SLEEP = asyncio.sleep


class NoDatabase:
    def unscoped(self) -> Any:
        raise ConnectionError("not in this test")


def test_the_pc_tells_its_memory_and_how_busy_it_is() -> None:
    total, free = pc.memory()
    assert 0 < free < total
    busy = pc.Busy()
    until = time.perf_counter() + 0.3
    while time.perf_counter() < until:
        pass
    assert 0 < busy.look() <= 1
    assert "GB" in pc.described()


# Turns


def test_a_whole_transcript_has_every_turn_once() -> None:
    assert compare(SAID, " ".join(SAID)) == Turns(3, 3, 0, 0, 0)


def test_one_turn_in_two_pieces_is_still_whole() -> None:
    written = " ".join(SAID).replace("first, then", "first, then").replace(". ", ".  ")
    assert compare(SAID, written).whole == 3


def test_a_lost_turn_a_cut_one_and_a_doubled_one_are_told_apart() -> None:
    assert compare(SAID, f"{SAID[0]} {SAID[2]}") == Turns(3, 2, 0, 1, 0)
    cut = SAID[1].rsplit(" ", 2)[0]
    assert compare(SAID, f"{SAID[0]} {cut} {SAID[2]}") == Turns(3, 2, 1, 0, 0)
    doubled = compare(SAID, f"{SAID[0]} {SAID[1]} {SAID[1]} {SAID[2]}")
    assert (doubled.whole, doubled.doubled) == (3, 1)
    assert compare(SAID, "") == Turns(3, 0, 0, 3, 0)


def test_turns_are_counted_by_interview_and_without_the_one_too_many() -> None:
    notes = [
        {"what": "said", "at": 2.0, "interview": "a", "text": SAID[1]},
        {"what": "said", "at": 1.0, "interview": "a", "text": SAID[0]},
        {"what": "said", "at": 1.0, "interview": "b", "text": SAID[2]},
        {"what": "said", "at": 1.0, "interview": "next", "text": SAID[2]},
    ]
    found = turns_of(notes, {"a": f"{SAID[0]} {SAID[1]}"}, "next")
    assert found == Turns(3, 2, 0, 1, 0)


# Figures


def test_times_are_by_the_nearest_rank() -> None:
    found = times([3.0, 1.0, 2.0, 10.0])
    assert found is not None
    assert (found.count, found.p50, found.p95, found.worst) == (4, 2.0, 10.0, 10.0)
    assert times([]) is None


def use_notes(role: str, pid: int, cores: float, memory: float, until: int = 60) -> list[Any]:
    return [
        {"what": "used", "role": role, "pid": pid, "at": float(at), "cpu": cores * at}
        | {"memory": memory * MB}
        for at in range(until)
    ]


def test_use_is_added_over_the_processes_and_only_for_the_time_asked() -> None:
    notes = [*use_notes("agent", 1, 0.5, 300), *use_notes("agent", 2, 0.25, 200)]
    notes += use_notes("api", 3, 3.0, 900)
    found = used(notes, "agent", 10, 50)
    assert found.cores == pytest.approx(0.75)
    assert found.cores_most == pytest.approx(0.75)
    assert found.memory_mb == 500
    assert used(notes, "agent", 100, 200) == Use()


def test_docker_tells_cores_and_megabytes() -> None:
    line = '{"Name":"hv-audit-load-lk","CPUPerc":"152.50%","MemUsage":"1.5GiB / 7.6GiB"}'
    assert container_use(line) == ("hv-audit-load-lk", 1.525, 1536.0)
    assert container_use('{"Name":"x","CPUPerc":"--","MemUsage":"-- / --"}') is None
    assert container_use("not json") is None
    assert container_total([(0.5, 100), (1.5, 120)]) == Use(1.0, 1.5, 120)


def test_the_same_warning_in_ten_interviews_is_one_line() -> None:
    log = "\n".join(
        [
            json.dumps(
                {
                    "level": "WARNING",
                    "message": f"slow 0.{n} in 0197c1f0-0000-7000-8000-00000000000{n}",
                }
            )
            for n in range(10)
        ]
        + [json.dumps({"level": "INFO", "message": "fine"}), "a line that isn't JSON"]
    )
    assert log_warnings(log) == Counter({"slow # in …": 10})


def test_only_the_time_in_which_every_interview_ran_counts() -> None:
    notes = [
        {"what": "greeted", "at": 10.0, "interview": "a"},
        {"what": "greeted", "at": 20.0, "interview": "b"},
        {"what": "over", "at": 90.0, "interview": "a"},
        {"what": "over", "at": 95.0, "interview": "b"},
    ]
    assert plateau(notes, {"a", "b"}) == (20.0, 90.0)
    assert plateau(notes[:1] + notes[2:], {"a", "b"}) is None
    assert plateau(notes[:2], {"a", "b"}) is None


def level_notes() -> list[dict[str, Any]]:
    """Two interviews on two workers, and a third that waits for a place."""
    notes: list[dict[str, Any]] = []
    for number, interview in enumerate(("a", "b")):
        about = {"interview": interview}
        worker = f"worker-{number + 1}"
        notes += [
            {"what": "started", "at": 9.0, "seconds": 0.4, **about},
            {"what": "job", "at": 10.0, "worker": worker, **about},
            {"what": "interviewers", "at": 11.0, "count": 1, **about},
            {"what": "greeted", "at": 12.0 + number, "seconds": 2.0, **about},
            {"what": "answer", "at": 20.0, "seconds": 1.0 + number, "question": 2.5, **about}
            | {"holes": number, "longest_hole": 0.3 * number},
            {"what": "over", "at": 50.0 + number, "how": "goodbye", "error": None, **about},
            {"what": "job_over", "at": 52.0, "worker": worker, **about},
        ]
    notes += [
        {"what": "dropped", "at": 21.0, "interview": "b"},
        {"what": "back", "at": 30.0, "interview": "b", "seconds": 3.0},
        {"what": "waiting", "at": 25.0, "interview": "next", "seconds": 10.0}
        | {"message": None, "notice": None},
        {"what": "waiting", "at": 35.0, "interview": "next", "seconds": 20.0}
        | {"message": "One moment", "notice": None},
        {"what": "waiting", "at": 45.0, "interview": "next", "seconds": 30.0}
        | {"message": None, "notice": None, "interviewer_away": True},
        {"what": "asked_again", "at": 45.0, "interview": "a"},
        {"what": "not_told", "at": 46.0, "interview": "b", "voice": "thinking"},
        {"what": "job", "at": 53.0, "interview": "next", "worker": "worker-1"},
        {"what": "greeted", "at": 54.0, "interview": "next", "seconds": 39.0},
        {"what": "over", "at": 80.0, "interview": "next", "how": "goodbye"},
        {"what": "vendor", "at": 20.0, "service": "hearing", "most": 2},
        *({"what": "late", "at": 20.0 + n, "seconds": 0.05} for n in range(39)),
        {"what": "late", "at": 60.0, "seconds": 0.9},  # one hiccup
        *use_notes("agent", 1, 0.2, 400),
        *use_notes("api", 2, 0.1, 250),
        *use_notes("worker", 4, 0.05, 190),
        *use_notes("candidates", 3, 0.3, 150),
    ]
    return notes


def test_a_levels_figures_come_from_its_notes() -> None:
    level = Level(2, True, 2, 1, next=Next(place_free=False))
    level_figures(level, level_notes(), "next")
    assert level.ended == Counter({"goodbye": 2})
    assert level.replies == {"a": [1.0], "b": [2.0]}
    assert level.greeted == [2.0, 2.0]
    assert level.by_worker == {"worker-1": 1, "worker-2": 1}
    assert (level.dropped, level.back) == (1, [3.0])
    assert (level.asked, level.holed, level.longest_hole) == (2, 1, 0.3)
    assert level.vendors == {"hearing": 2}
    assert level.interviewers_most == 1
    assert level.plateau == 37.0
    assert level.own_delay == 0.05
    assert level.agents.cores == pytest.approx(0.2)
    assert level.cores_each == pytest.approx(0.1)
    assert level.idle.memory_mb == level.agents.memory_mb == 400
    assert level.memory_each == 0
    waited = level.next
    assert waited is not None
    assert (waited.greeted_after, waited.worker, waited.how) == (39.0, "worker-1", "goodbye")
    assert waited.told == ["One moment", AWAY]
    assert (level.asked_again, level.not_told) == (1, 1)
    assert level.worker.memory_mb == 190


# Checks and report


def good_level(sound: bool = True) -> Level:
    level = Level(2, sound, 2, 1, ended=Counter(goodbye=2), completed=2)
    level.replies = {"a": [1.0, 1.2], "b": [1.1]}
    level.asked, level.turns = 3, Turns(4, 4, 0, 0, 0)
    level.greeted, level.by_worker = [1.0, 2.0], {"worker-1": 1, "worker-2": 1}
    level.interviewers_most, level.connections, level.connections_most = 1, 12, 100
    if sound:
        level.next = Next(place_free=True, greeted_after=2.0)
    return level


def failed(level: Level) -> list[str]:
    return [check.name for check in checks(level) if not check.ok]


@pytest.mark.parametrize("sound", [True, False])
def test_a_good_level_passes(sound: bool) -> None:
    assert failed(good_level(sound)) == []


@pytest.mark.parametrize(
    ("change", "name"),
    [
        ({"completed": 1}, "Every interview was finished"),
        ({"ended": Counter(goodbye=1, error=1)}, "Every interview was finished"),
        ({"replies": {"a": [1.0, 2.6]}}, "The interviewer answers in time"),
        ({"replies": {}}, "The interviewer answers in time"),
        ({"no_reply": 1}, "The interviewer answers in time"),
        ({"turns": Turns(4, 3, 1, 0, 0)}, "No turn is lost or doubled"),
        ({"turns": Turns(4, 4, 0, 0, 1)}, "No turn is lost or doubled"),
        ({"turns": Turns(0, 0, 0, 0, 0)}, "No turn is lost or doubled"),
        ({"dropped": 1}, "Who lost the connection came back"),
        ({"by_worker": {"worker-1": 2}}, "No worker held more than its places"),
        ({"connections": 85}, "The database had connections to spare"),
        ({"greeted": [1.0, 16.0]}, "The interviewer was there quickly"),
        ({"greeted": [1.0]}, "The interviewer was there quickly"),
        ({"holed": 1}, "The voice has no holes"),
        ({"not_told": 1}, "The screen said whose turn it was"),
        ({"interviewers_most": 2}, "One interviewer in a room"),
        ({"own_delay": 0.5}, "This PC kept up with the test itself"),
        ({"busy": 0.97}, "This PC kept up with the test itself"),
        ({"next": Next(place_free=True, waited=60)}, "The next interview is looked after"),
        (
            {"next": Next(place_free=False, greeted_after=40.0)},  # but nobody told them
            "The next interview is looked after",
        ),
        (
            {"next": Next(place_free=False, waited=90.0, told=["One moment"])},
            "The next interview is looked after",
        ),
    ],
)
def test_each_thing_that_can_break_fails_its_own_check(change: dict[str, Any], name: str) -> None:
    level = good_level()
    for field, value in change.items():
        setattr(level, field, value)
    assert failed(level) == [name]


def test_who_waits_for_a_place_must_be_told_and_get_one() -> None:
    level = good_level()
    level.next = Next(place_free=False, greeted_after=40.0, told=["One moment"])
    assert failed(level) == []


def test_the_two_kinds_of_run_cannot_be_mixed_up(tmp_path: Path) -> None:
    for sound, kind, other in (
        (True, WITH_SOUND, CONVERSATION_ONLY),
        (False, CONVERSATION_ONLY, WITH_SOUND),
    ):
        outcome = Outcome("a PC", 3, sound, [good_level(sound)])
        text = markdown(outcome)
        assert kind in text.splitlines()[0]
        assert other not in text.splitlines()[0]
        assert "**Passed.**" in text
        assert ("LiveKit |" in text) is sound
        told = as_json(outcome)
        assert told["kind"] == kind
        assert told["levels"][0]["reply"]["p95"] == 1.2
        write(outcome, tmp_path / "new" / "report.md", tmp_path / "figures.json")
        assert (tmp_path / "new" / "report.md").read_text(encoding="utf-8") == text
        assert json.loads((tmp_path / "figures.json").read_text(encoding="utf-8")) == told


def test_what_was_not_measured_is_not_a_zero() -> None:
    text = markdown(Outcome("a PC", 3, True, [good_level()]))
    assert "0.000 cores" not in text
    assert "| Agents, before the first interview | not measured |" in text


def test_a_run_that_stopped_says_at_which_level_and_never_passes() -> None:
    level = good_level()
    level.stopped = "only 1.1 GB of memory were free"
    outcome = Outcome("a PC", 3, True, [level], [50], f"at {level.name}: {level.stopped}")
    text = markdown(outcome)
    assert not outcome.ok
    assert "NOT passed" in text
    assert "at 2 with sound: only 1.1 GB of memory were free" in text
    assert "Not run: 50 interviews" in text


def test_nothing_measured_is_not_a_pass() -> None:
    assert not Outcome("a PC", 3).ok
