"""The parts of `hv whole-path` that need no Docker and no browser (audit Q45)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from hirevion_core.documents.jd import JdExtraction
from hirevion_core.documents.resume import ResumeExtraction
from hirevion_devcli import whole_path, whole_path_set
from hirevion_devcli.cli import app
from hirevion_devcli.envfile import generate_local_secrets
from hirevion_devcli.load_interviews import Ports
from hirevion_devcli.throwaway import StackError, Stores
from hirevion_devcli.whole_path import (
    Places,
    build_commands,
    find_places,
    playwright_command,
    program_environment,
    suite_environment,
    troubles,
)

PLACES = Places(
    Ports(5001, 5002, 5003, 5004, 5005, 5006, 5007, 5008), 5010, 5011, 5012, 5013, 5014, 5015
)
STORES = Stores("hv-audit-test", 5001, 5002)
VALUES = generate_local_secrets()
LIVEKIT = ("key", "a made-up secret")


def _programs(base: dict[str, str] | None = None) -> dict[str, str]:
    return program_environment(base or {}, VALUES, STORES, PLACES, LIVEKIT, "/tools/ffmpeg")


# Where everything is


def test_every_part_gets_a_port_of_its_own() -> None:
    places = find_places("127.0.0.1")
    ports = [getattr(places.ports, name) for name in Ports.__slots__]
    ports += [places.files, places.smtp, places.mailbox, places.web, places.front, places.line]
    assert len(set(ports)) == len(ports)


def test_people_use_one_address_and_the_product_is_told_the_same_one() -> None:
    env = _programs()
    assert env["HV_WEB_ORIGIN"] == env["HV_API_ALLOWED_ORIGINS"] == PLACES.app
    assert env["HV_CANDIDATE_ORIGIN"] == env["HV_API_PORTAL_ORIGINS"] == PLACES.portal
    suite = suite_environment({}, VALUES, PLACES, Path("out"), alive=Path("alive"))
    assert suite["HV_GATEWAY_PORT"] == "5014"
    assert suite["HV_API_INTERNAL_URL"] == PLACES.api
    # The page's own policy lets it reach these two, and nothing else.
    assert suite["HV_STORAGE_PUBLIC_ORIGIN"] in env["STORAGE_PUBLIC_ENDPOINT"]
    # The candidate's way to the media server leads through the browser's side, which can cut it.
    assert suite["HV_LIVEKIT_PUBLIC_URL"] == env["HV_LIVEKIT_PUBLIC_URL"] == "ws://127.0.0.1:5015"
    assert suite["HV_WHOLE_PATH_LINE"] == f"5015:{PLACES.ports.signal}"
    assert env["LIVEKIT_URL"].endswith(f":{PLACES.ports.signal}")


def test_nothing_is_spent_and_nothing_leaves_this_pc() -> None:
    shell = {"OPENAI_API_KEY": "real", "HV_AI_PROFILE": "live", "HV_SMTP_HOST": "smtp.example"}
    env = _programs(shell)
    assert env["HV_AI_PROFILE"] == "mock"
    assert "OPENAI_API_KEY" not in env
    assert env["DEEPGRAM_API_KEY"] == env["ELEVENLABS_API_KEY"] == "stand-in"
    addresses = [value for value in env.values() if value.startswith(("http", "ws"))]
    assert all("127.0.0.1" in one or ".hirevion.localhost" in one for one in addresses)
    assert env["HV_SMTP_HOST"] == "127.0.0.1"


def test_the_runner_removes_only_its_own_containers() -> None:
    assert _programs()["HV_RUNNER_PREFIX"].startswith("hv-audit-e2e")


def test_the_interviews_page_is_built_before_the_web_app_that_serves_it() -> None:
    commands = [command for _, command in build_commands("pnpm")]
    assert [command[-1] for command in commands] == ["build:browser", "build"]
    root = Path(__file__).parents[3]
    for command, folder in zip(
        commands, ("ai-interviewer-desktop", "recruitment-platform"), strict=True
    ):
        package = json.loads((root / folder / "package.json").read_text(encoding="utf-8"))
        assert command[2] == package["name"]
        assert command[-1] in package["scripts"]
    assert (root / "recruitment-platform" / playwright_command("pnpm")[-1]).is_file()


# What the programs wrote


def test_an_error_in_a_programs_log_is_told_once() -> None:
    log = "\n".join(
        [
            "INFO:     started",
            "2026-12-30 10:00:00 ERROR hirevion_core.mail the letter was refused",
            "Traceback (most recent call last):",
            '  File "x.py", line 1, in <module>',
            "ValueError: no address",
            "2026-12-30 10:00:00 ERROR hirevion_core.mail the letter was refused",
        ]
    )
    assert troubles(log) == [
        "2026-12-30 10:00:00 ERROR hirevion_core.mail the letter was refused",
        "ValueError: no address",
    ]
    assert troubles("INFO: no errors\nWARNING: an ERRORLESS day") == []


WEBRTC = "ERROR livekit libwebrtc:67:libwebrtc::imp::peer_connection_factory - "


@pytest.mark.parametrize(
    "said",
    [
        "(stun_port.cc:324): Port[a]: UDP send of 20 bytes to host x failed with error 10049",
        "(stun_port.cc:124): Binding request timed out from 172.25.176.x:50317 (2)",
        "(sdp_offer_answer.cc:575): A BUNDLE group contains a codec collision between {a} and {b}",
        "(sdp_offer_answer.cc:5511): Warning: Inconsistent congestion control feedback types",
    ],
)
def test_what_webrtc_says_of_a_working_call_is_no_error(said: str) -> None:
    assert troubles(WEBRTC + said) == []


def test_anything_else_webrtc_calls_an_error_is_told() -> None:
    for said in (
        "(sdp_offer_answer.cc:3100): Failed to set remote audio description send parameters",
        "(stun_port.cc:200): UDP socket creation failed",
    ):
        assert troubles(WEBRTC + said) == [WEBRTC + said]
    # The same words from a program of ours are ours to look at.
    ours = "ERROR hirevion_core.mail Binding request timed out"
    assert troubles(ours) == [ours]


# The made-up set


def _said(text: str) -> list[Any]:
    return [{"role": "system", "content": "…"}, {"role": "user", "content": text}]


def test_the_files_say_what_the_stand_in_reads_in_them(tmp_path: Path) -> None:
    whole_path_set.write_set(tmp_path, "a1b2c3")
    told = json.loads((tmp_path / whole_path_set.SET).read_text(encoding="utf-8"))
    description = (tmp_path / told["job"]["description"]).read_text(encoding="utf-8")
    job = JdExtraction.model_validate(whole_path_set.read_job(_said(description)))
    assert job.title == told["job"]["title"]
    for skill in (*job.required_skills, *job.preferred_skills):
        assert skill.quote in description
    assert [one["name"] for one in told["people"]] == ["Meera Iyer", "Arjun Menon", "Kabir Rao"]
    for one in told["people"]:
        assert one["email"].endswith(".a1b2c3@example.test")
        assert (tmp_path / one["resume"]).read_bytes().startswith(b"%PDF-")


def test_a_resume_is_read_from_its_own_words() -> None:
    text = (
        "Meera Iyer\nmeera.iyer.a1b2c3@example.test | +91 98450 12345 | Chennai\n"
        "Python, PostgreSQL, Kubernetes, Go\nPlatform Engineer, Globex Analytics (2020 - Present)"
    )
    read = ResumeExtraction.model_validate(whole_path_set.read_resume(_said(text)))
    assert read.email is not None
    assert read.email.value == "meera.iyer.a1b2c3@example.test"
    assert {skill.name for skill in read.skills} == {"Python", "PostgreSQL", "Kubernetes", "Go"}
    assert whole_path_set.read_resume(_said("Somebody else")) == {}


def test_the_candidates_code_is_right() -> None:
    space: dict[str, Any] = {}
    exec(whole_path_set.CODE, space)  # noqa: S102 - our own text, above
    assert space["merge_intervals"]([[2, 6], [1, 3], [8, 9]]) == [[1, 6], [8, 9]]


def test_the_candidates_voice_is_understood_by_the_recognisers_stand_in(tmp_path: Path) -> None:
    import numpy as np

    from hirevion_voice_bench.audio import read_wav
    from hirevion_voice_bench.load_sound import HEARING_RATE, Ears

    whole_path_set.write_voice(tmp_path)
    voice = json.loads((tmp_path / "voice.json").read_text(encoding="utf-8"))
    assert {"answer-1", "answer-30"} <= set(voice)
    samples, rate = read_wav(tmp_path / voice["answer-1"]["file"])
    times = np.arange(0, len(samples) / rate, 1 / HEARING_RATE)
    as_heard = np.interp(times, np.arange(len(samples)) / rate, samples).astype(np.int16)
    ears = Ears()
    heard = ears.feed(as_heard) + ears.feed(np.zeros(HEARING_RATE, dtype=np.int16))
    assert " ".join(word.text for word in heard) == voice["answer-1"]["text"]


def test_the_programs_never_read_a_developers_env_file() -> None:
    code = (
        "from hirevion_devcli.whole_path_part import own_settings_only; own_settings_only();"
        "from hirevion_core.ai.settings import repo_env_file as ai;"
        "from hirevion_api.settings import repo_env_file as api;"
        "from hirevion_core.mail.settings import repo_env_file as mail;"
        "print(ai(), api(), mail())"
    )
    told = subprocess.run(  # noqa: S603 - our own words
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert told.stdout.split() == ["None", "None", "None"]


# The command


def test_the_command_says_what_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object, **__: object) -> int:
        raise StackError("The image that runs a candidate's code is missing")

    monkeypatch.setattr(whole_path, "run", refuse)
    result = CliRunner().invoke(app, ["whole-path"])
    assert result.exit_code == 1
    assert "candidate's code is missing" in result.output


@pytest.mark.parametrize("code", [0, 1])
def test_the_command_passes_on_what_it_was_asked(
    monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    asked: dict[str, Any] = {}

    def walk(_: Path, **options: Any) -> int:
        asked.update(options)
        return code

    monkeypatch.setattr(whole_path, "run", walk)
    result = CliRunner().invoke(app, ["whole-path", "--no-build"])
    assert result.exit_code == code
    assert asked["build"] is False


def _docker(missing: str) -> Any:
    def run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(list(command), int(missing in command), "", "")

    return run


def test_a_missing_tool_is_said_before_anything_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(whole_path.shutil, "which", lambda name: f"/tools/{name}")
    with pytest.raises(StackError, match="hv code-images python"):
        whole_path._tools(_docker(whole_path.CODE_IMAGE))
    monkeypatch.setattr(whole_path, "_prints_reports", lambda: False)
    with pytest.raises(StackError, match="playwright install chromium"):
        whole_path._tools(_docker("nothing"))
    monkeypatch.setattr(whole_path, "_prints_reports", lambda: True)
    assert whole_path._tools(_docker("nothing")) == ("/tools/pnpm", "/tools/ffmpeg")
