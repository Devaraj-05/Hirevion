"""Runs every environment check for `hv doctor`."""

from __future__ import annotations

import os
import socket
from pathlib import Path

import httpx

from hirevion_core.ai.settings import NEMOTRON_BASE_URL, OPENROUTER_BASE_URL, AiSettings

from . import hosts
from .checks import (
    CheckResult,
    Runner,
    Which,
    check_docker,
    check_env,
    check_tool,
    find_tool,
    run_command,
)
from .envfile import is_placeholder, parse_env
from .ffmpeg_setup import check_ffmpeg
from .vendors import (
    ELEVENLABS_VOICE,
    check_deepgram,
    check_elevenlabs,
    check_gemini,
    check_nemotron,
    check_openai,
    check_openrouter,
)

_MODEL_PREFIXES = ("gemini-", "gpt-", "o1", "o3", "o4", "text-embedding-", "tts-", "whisper-")
_VENDOR_KEYS = (
    "OPENROUTER_API_KEY",
    "NEMOTRON_API_KEY",
    "DEEPGRAM_API_KEY",
    "ELEVENLABS_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_API_KEY",
)
# The interview model the Nemotron check asks: the app's default, or HV_NEMOTRON_MODEL_FAST.
DEFAULT_NEMOTRON_MODEL: str = AiSettings.model_fields["nemotron_model_fast"].default


def summarize_models(models: list[str]) -> list[str]:
    """Keep the model families Hirevion can use (LLM, embeddings, speech)."""
    return sorted(model for model in models if model.startswith(_MODEL_PREFIXES))


def check_hostnames(resolve: hosts.Resolver = socket.getaddrinfo) -> CheckResult:
    names = hosts.hostnames()
    missing = hosts.unresolved(names, resolve)
    if missing:
        return CheckResult(
            "hostnames",
            "warn",
            f"{len(missing)} of {len(names)} *.{hosts.DOMAIN} names don't resolve; "
            "run `uv run hv hosts`",
        )
    return CheckResult("hostnames", "ok", f"all *.{hosts.DOMAIN} names resolve to this PC")


def gather(
    repo_root: Path,
    *,
    which: Which = find_tool,
    runner: Runner = run_command,
    client: httpx.Client | None = None,
    resolve: hosts.Resolver = socket.getaddrinfo,
) -> tuple[list[CheckResult], dict[str, list[str]]]:
    results = [
        check_tool("git", ["--version"], (2, 40, 0), which=which, runner=runner),
        check_docker(which=which, runner=runner),
        check_tool("uv", ["--version"], (0, 5, 0), which=which, runner=runner),
        check_tool("node", ["--version"], (24, 0, 0), which=which, runner=runner),
        check_tool("pnpm", ["--version"], (9, 0, 0), which=which, runner=runner),
        check_tool("cargo", ["--version"], (1, 85, 0), required=False, which=which, runner=runner),
        check_hostnames(resolve),
    ]
    env_path = repo_root / ".env"
    values = parse_env(env_path.read_text(encoding="utf-8")) if env_path.exists() else None
    results.append(check_env(values))
    configured = os.environ.get("HV_FFMPEG_PATH") or (values or {}).get("HV_FFMPEG_PATH")
    results.append(
        check_ffmpeg(
            configured or None,
            which=which,
            version=lambda path: runner([path, "-version"]).stdout,
        )
    )
    models: dict[str, list[str]] = {}
    if values is None:
        return results, models
    # The settings read names in any case (`nemotron_API_KEY`), and so does the doctor.
    values = {key.upper(): value for key, value in values.items()}
    present = {key for key in _VENDOR_KEYS if not is_placeholder(values.get(key, ""))}
    if not present:
        return results, models
    http = client if client is not None else httpx.Client(timeout=20)
    try:
        if "OPENROUTER_API_KEY" in present:
            base = values.get("HV_OPENROUTER_BASE_URL") or OPENROUTER_BASE_URL
            results.append(check_openrouter(values["OPENROUTER_API_KEY"], http, base))
        if "NEMOTRON_API_KEY" in present:
            model = values.get("HV_NEMOTRON_MODEL_FAST") or DEFAULT_NEMOTRON_MODEL
            base = values.get("HV_NEMOTRON_BASE_URL") or NEMOTRON_BASE_URL
            results.append(check_nemotron(values["NEMOTRON_API_KEY"], model, http, base))
        if "GEMINI_API_KEY" in present:
            gemini_result, models["gemini"] = check_gemini(values["GEMINI_API_KEY"], http)
            results.append(gemini_result)
        if "DEEPGRAM_API_KEY" in present:
            results.append(check_deepgram(values["DEEPGRAM_API_KEY"], http))
        if "ELEVENLABS_API_KEY" in present:
            voice = values.get("HV_ELEVENLABS_VOICE") or ELEVENLABS_VOICE
            results.append(check_elevenlabs(values["ELEVENLABS_API_KEY"], http, voice))
        if "OPENAI_API_KEY" in present:
            openai_result, models["openai"] = check_openai(values["OPENAI_API_KEY"], http)
            results.append(openai_result)
    finally:
        if client is None:
            http.close()
    return results, models
