import json
import socket
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx
import respx

from hirevion_core.ai.settings import AiSettings
from hirevion_devcli.doctor import gather, summarize_models
from hirevion_devcli.vendors import (
    DEEPGRAM_PROJECTS_URL,
    GEMINI_MODELS_URL,
    NEMOTRON_CHAT_URL,
    OPENAI_MODELS_URL,
    OPENROUTER_KEY_URL,
)

GEMINI_KEY = "gemini-test-" + "g" * 40
OPENAI_KEY = "openai-test-" + "x" * 40
DEEPGRAM_KEY = "deepgram-test-" + "y" * 40
OPENROUTER_KEY = "openrouter-test-" + "r" * 40
NEMOTRON_KEY = "nemotron-test-" + "n" * 40


def runner(args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    if list(args[1:2]) == ["info"]:
        return subprocess.CompletedProcess(
            list(args), 0, stdout='{"MemTotal": 17179869184, "NCPU": 8}', stderr=""
        )
    return subprocess.CompletedProcess(list(args), 0, stdout="v99.0.0", stderr="")


def write_env(root: Path, **keys: str) -> None:
    (root / ".env").write_text(
        "".join(f"{name}={value}\n" for name, value in keys.items()), encoding="utf-8"
    )


def loopback(name: str, port: int) -> Sequence[tuple[Any, ...]]:
    return [(socket.AF_INET, 1, 6, "", ("127.0.0.1", port))]


def unknown(name: str, port: int) -> Sequence[tuple[Any, ...]]:
    raise socket.gaierror("not found")


def test_gather_without_env_skips_vendor_checks(tmp_path: Path) -> None:
    results, models = gather(tmp_path, which=lambda name: name, runner=runner, resolve=loopback)
    names = [r.name for r in results]
    assert names == ["git", "docker", "uv", "node", "pnpm", "cargo", "hostnames", ".env", "ffmpeg"]
    assert models == {}


def test_hostnames_check_warns_with_a_fix(tmp_path: Path) -> None:
    results, _ = gather(tmp_path, which=lambda name: name, runner=runner, resolve=unknown)
    hostnames = {r.name: r for r in results}["hostnames"]
    assert hostnames.status == "warn"
    assert "hv hosts" in hostnames.detail


@respx.mock
def test_gather_checks_gemini_and_deepgram(tmp_path: Path) -> None:
    write_env(tmp_path, GEMINI_API_KEY=GEMINI_KEY, DEEPGRAM_API_KEY=DEEPGRAM_KEY)
    respx.get(GEMINI_MODELS_URL).mock(
        return_value=httpx.Response(200, json={"models": [{"name": "models/gemini-test"}]})
    )
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(200, json={"projects": []}))
    with httpx.Client() as client:
        results, models = gather(
            tmp_path, which=lambda name: name, runner=runner, client=client, resolve=loopback
        )
    by_name = {r.name: r for r in results}
    # Gemini is optional now (ADR-0034): still checked when its key is set.
    assert by_name[".env"].status == "fail"
    assert by_name["gemini"].status == "ok"
    assert by_name["deepgram"].status == "ok"
    assert "openai" not in by_name
    assert models == {"gemini": ["gemini-test"]}
    keys = (GEMINI_KEY, DEEPGRAM_KEY)
    assert all(key not in r.detail for r in results for key in keys)


@respx.mock
def test_gather_checks_openai_when_its_key_is_set(tmp_path: Path) -> None:
    write_env(
        tmp_path,
        GEMINI_API_KEY=GEMINI_KEY,
        DEEPGRAM_API_KEY=DEEPGRAM_KEY,
        OPENAI_API_KEY=OPENAI_KEY,
    )
    respx.get(GEMINI_MODELS_URL).mock(return_value=httpx.Response(200, json={"models": []}))
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(200, json={"projects": []}))
    respx.get(OPENAI_MODELS_URL).mock(
        return_value=httpx.Response(200, json={"data": [{"id": "gpt-test"}]})
    )
    with httpx.Client() as client:
        results, models = gather(
            tmp_path, which=lambda name: name, runner=runner, client=client, resolve=loopback
        )
    assert {r.name: r.status for r in results}["openai"] == "ok"
    assert models["openai"] == ["gpt-test"]


@respx.mock
def test_gather_checks_each_vendor_independently(tmp_path: Path) -> None:
    write_env(tmp_path, DEEPGRAM_API_KEY=DEEPGRAM_KEY)
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(200, json={"projects": []}))
    with httpx.Client() as client:
        results, _ = gather(
            tmp_path, which=lambda name: name, runner=runner, client=client, resolve=loopback
        )
    by_name = {r.name: r for r in results}
    assert by_name[".env"].status == "fail"
    assert by_name["deepgram"].status == "ok"
    assert "gemini" not in by_name


def test_summarize_models_keeps_relevant_families() -> None:
    models = [
        "dall-e-3",
        "gemini-2.5-flash",
        "gemini-embedding-001",
        "gpt-4o-mini-tts",
        "gpt-5",
        "imagen-4.0-generate-001",
        "omni-moderation-latest",
        "text-embedding-3-large",
        "whisper-1",
    ]
    assert summarize_models(models) == [
        "gemini-2.5-flash",
        "gemini-embedding-001",
        "gpt-4o-mini-tts",
        "gpt-5",
        "text-embedding-3-large",
        "whisper-1",
    ]


@respx.mock
def test_gather_checks_openrouter_and_nemotron_whatever_the_case_of_their_names(
    tmp_path: Path,
) -> None:
    write_env(
        tmp_path,
        OpenRouter_API_KEY=OPENROUTER_KEY,
        nemotron_API_KEY=NEMOTRON_KEY,
        DEEPGRAM_API_KEY=DEEPGRAM_KEY,
        HV_NEMOTRON_MODEL_FAST="nvidia/test-fast",
    )
    respx.get(OPENROUTER_KEY_URL).mock(
        return_value=httpx.Response(200, json={"data": {"usage": 0, "limit": None}})
    )
    nemotron = respx.post(NEMOTRON_CHAT_URL).mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    )
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(200, json={"projects": []}))
    with httpx.Client() as client:
        results, _ = gather(
            tmp_path, which=lambda name: name, runner=runner, client=client, resolve=loopback
        )
    by_name = {r.name: r for r in results}
    assert by_name[".env"].status == "ok"
    assert by_name["openrouter"].status == "ok"
    assert by_name["nemotron"].status == "ok"
    assert json.loads(nemotron.calls.last.request.content)["model"] == "nvidia/test-fast"
    keys = (OPENROUTER_KEY, NEMOTRON_KEY, DEEPGRAM_KEY)
    assert all(key not in r.detail for r in results for key in keys)


@respx.mock
def test_gather_probes_the_endpoints_and_model_the_app_uses(tmp_path: Path) -> None:
    """The doctor asks what the app would ask: its base URLs (overridable) and its model."""
    write_env(
        tmp_path,
        OPENROUTER_API_KEY=OPENROUTER_KEY,
        NEMOTRON_API_KEY=NEMOTRON_KEY,
        DEEPGRAM_API_KEY=DEEPGRAM_KEY,
        HV_OPENROUTER_BASE_URL="https://router.test/api/v1",
        HV_NEMOTRON_BASE_URL="https://nim.test/v1/",
    )
    key = respx.get("https://router.test/api/v1/key").mock(
        return_value=httpx.Response(200, json={"data": {"usage": 0, "limit": None}})
    )
    chat = respx.post("https://nim.test/v1/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
    )
    respx.get(DEEPGRAM_PROJECTS_URL).mock(return_value=httpx.Response(200, json={"projects": []}))
    with httpx.Client() as client:
        results, _ = gather(
            tmp_path, which=lambda name: name, runner=runner, client=client, resolve=loopback
        )
    by_name = {r.name: r for r in results}
    assert by_name["openrouter"].status == "ok" and key.called
    assert by_name["nemotron"].status == "ok"
    default = AiSettings.model_fields["nemotron_model_fast"].default
    assert json.loads(chat.calls.last.request.content)["model"] == default
