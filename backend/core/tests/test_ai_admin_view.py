"""What the AI page says runs, against how `build_ai` actually routes each profile (ADR-0058)."""

from __future__ import annotations

from hirevion_core.ai.admin import routes_view, used_percent
from hirevion_core.ai.settings import AiSettings

MODELS = {
    "openrouter_model_fast": "or-fast",
    "openrouter_model_strong": "or-strong",
    "openrouter_embedding_model": "or-embed",
    "openrouter_vision_model": "or-vision",
    "nemotron_model_fast": "nv-fast",
    "nemotron_model_strong": "nv-strong",
    "nemotron_embedding_model": "nv-embed",
    "nemotron_vision_model": "nv-vision",
    "llm_model_fast": "oa-fast",
    "llm_model_strong": "oa-strong",
    "embedding_model": "oa-embed",
    "vision_model": "oa-vision",
}


def test_dev_shows_each_routes_provider_vision_with_screening_and_the_one_embedder() -> None:
    view = routes_view(
        AiSettings.model_validate(
            {
                "profile": "dev",
                "screening_provider": "openrouter",
                "interview_provider": "nemotron",
                "embedding_provider": "nemotron",
                "screening_fallback": "nemotron",
                **MODELS,
            }
        )
    )
    assert view["routes"] == {
        "screening": {
            "provider": "openrouter",
            "fast": "or-fast",
            "strong": "or-strong",
            "vision": "or-vision",
        },
        "interview": {"provider": "nemotron", "fast": "nv-fast", "strong": "nv-strong"},
    }
    assert view["embedding"] == {"provider": "nemotron", "model": "nv-embed"}
    assert view["screening_fallback"] == "nemotron"


def test_production_shows_openai_everywhere_whatever_the_dev_routes_say() -> None:
    view = routes_view(
        AiSettings.model_validate(
            dict(profile="production", screening_provider="openrouter", **MODELS)
        )
    )
    assert {route["provider"] for route in view["routes"].values()} == {"openai"}
    assert view["routes"]["screening"]["strong"] == "oa-strong"
    assert view["embedding"] == {"provider": "openai", "model": "oa-embed"}
    assert view["screening_fallback"] == "none"


def test_mock_calls_nothing() -> None:
    view = routes_view(AiSettings.model_validate(dict(profile="mock")))
    assert view["embedding"]["provider"] == "mock"
    assert view["speech"] == {"stt": "mock", "tts": "mock"}


def test_no_key_is_ever_in_the_view() -> None:
    view = routes_view(
        AiSettings.model_validate(
            dict(profile="dev", openrouter_api_key="sk-or-secret", nemotron_api_key="nv-secret")
        )
    )
    assert "secret" not in str(view)


def test_a_zero_limit_is_all_used_once_anything_is() -> None:
    assert used_percent(5, None) is None
    assert used_percent(0, 0) == 0.0
    assert used_percent(1, 0) == 100.0
    assert used_percent(5, 10) == 50.0
