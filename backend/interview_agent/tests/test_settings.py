from pathlib import Path

import pytest
from pydantic import ValidationError

from hirevion_core.engine.silence import SilenceSettings
from hirevion_interview_agent.settings import AgentSettings

DEEPGRAM = "deepgram-test-" + "d" * 30
LIVEKIT_SECRET = "livekit-test-" + "l" * 30


def write_env(path: Path, **values: str) -> Path:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GEMINI_API_KEY", "DEEPGRAM_API_KEY", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"):
        monkeypatch.delenv(name, raising=False)


def test_settings_load_from_env_file_with_defaults(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / ".env",
        DEEPGRAM_API_KEY=DEEPGRAM,
        LIVEKIT_API_KEY="hirevion-local",
        LIVEKIT_API_SECRET=LIVEKIT_SECRET,
        HV_TTS_VOICE="aura-2-test-en",
    )
    # No LLM key here: the agent's AI calls go through hirevion_core's routed services, whose
    # keys AiSettings checks (ADR-0034).
    settings = AgentSettings(_env_file=env)
    assert settings.livekit_url == "ws://127.0.0.1:7880"
    assert settings.hv_tts_voice == "aura-2-test-en"
    assert settings.hv_turn_detection == "vad"


def test_secrets_never_appear_in_repr(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / ".env",
        DEEPGRAM_API_KEY=DEEPGRAM,
        LIVEKIT_API_KEY="hirevion-local",
        LIVEKIT_API_SECRET=LIVEKIT_SECRET,
    )
    text = repr(AgentSettings(_env_file=env))
    assert DEEPGRAM not in text
    assert LIVEKIT_SECRET not in text


def test_missing_key_is_named_without_values(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / ".env",
        LIVEKIT_API_KEY="hirevion-local",
        LIVEKIT_API_SECRET=LIVEKIT_SECRET,
    )
    with pytest.raises(ValidationError) as error:
        AgentSettings(_env_file=env)
    message = str(error.value)
    assert "deepgram_api_key" in message
    assert LIVEKIT_SECRET not in message


def test_turn_detection_rejects_unknown_modes(tmp_path: Path) -> None:
    env = write_env(
        tmp_path / ".env",
        DEEPGRAM_API_KEY=DEEPGRAM,
        LIVEKIT_API_KEY="hirevion-local",
        LIVEKIT_API_SECRET=LIVEKIT_SECRET,
        HV_TURN_DETECTION="telepathy",
    )
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=env)


def test_preemptive_generation_is_off_unless_enabled(tmp_path: Path) -> None:
    base = {
        "DEEPGRAM_API_KEY": DEEPGRAM,
        "LIVEKIT_API_KEY": "hirevion-local",
        "LIVEKIT_API_SECRET": LIVEKIT_SECRET,
    }
    assert (
        AgentSettings(_env_file=write_env(tmp_path / "a.env", **base)).hv_preemptive_generation
        is False
    )
    enabled = write_env(tmp_path / "b.env", **base, HV_PREEMPTIVE_GENERATION="true")
    assert AgentSettings(_env_file=enabled).hv_preemptive_generation is True


def test_max_sessions_defaults_to_ten_and_must_be_positive(tmp_path: Path) -> None:
    base = {
        "DEEPGRAM_API_KEY": DEEPGRAM,
        "LIVEKIT_API_KEY": "hirevion-local",
        "LIVEKIT_API_SECRET": LIVEKIT_SECRET,
    }
    assert (
        AgentSettings(_env_file=write_env(tmp_path / "a.env", **base)).hv_agent_max_sessions == 10
    )
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=write_env(tmp_path / "b.env", **base, HV_AGENT_MAX_SESSIONS="0"))


def test_each_step_of_silence_has_a_named_setting(tmp_path: Path) -> None:
    base = {
        "DEEPGRAM_API_KEY": DEEPGRAM,
        "LIVEKIT_API_KEY": "hirevion-local",
        "LIVEKIT_API_SECRET": LIVEKIT_SECRET,
    }
    assert AgentSettings(_env_file=write_env(tmp_path / "a.env", **base)).silence() == (
        SilenceSettings()
    )
    tuned = write_env(tmp_path / "b.env", **base, HV_SILENCE_NUDGE="20", HV_SILENCE_GIVE_UP="120")
    assert AgentSettings(_env_file=tuned).silence() == SilenceSettings(nudge=20, give_up=120)
    with pytest.raises(ValidationError):
        AgentSettings(_env_file=write_env(tmp_path / "c.env", **base, HV_SILENCE_NUDGE="0"))
