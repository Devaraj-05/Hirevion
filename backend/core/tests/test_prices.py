"""Every AI call has a cost (audit Q159; ADR-0138): each model the product is configured to use
has a price, an estimate says it is one, and a call without a price is never worth nothing."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from hirevion_core.ai.admin import configured_models
from hirevion_core.ai.prices import PriceBook
from hirevion_core.ai.settings import AiSettings

ROOT = Path(__file__).resolve().parents[3]
MODEL_FIELD = re.compile(r"(_model|^llm_model_\w+|_model_\w+|^tts_voice)$")
# What the interviewer speaks and listens with (`interview_agent/settings.py`, `speech.py`).
SPEECH = ("nova-3", "nova-3-live", "aura-2-thalia-en", "eleven_flash_v2_5", "scribe_v2_realtime")


def named_models() -> dict[str, str]:
    """Every model name in the settings' defaults and in .env.example."""
    found = {
        name: str(field.default)
        for name, field in AiSettings.model_fields.items()
        if MODEL_FIELD.search(name)
    }
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    for key, value in re.findall(r"^(HV_\w*(?:MODEL|TTS_VOICE)\w*)=(\S+)$", example, re.M):
        found[key] = value
    return found


@pytest.mark.parametrize(("setting", "model"), sorted(named_models().items()))
def test_every_configured_model_has_a_price(setting: str, model: str) -> None:
    assert PriceBook.load().basis(model) != "unpriced", f"{setting}: add {model} to prices.yaml"


@pytest.mark.parametrize("model", SPEECH)
def test_speech_has_a_price(model: str) -> None:
    cost = PriceBook.load().price(model, seconds=60, characters=1000)
    assert cost.usd is not None and cost.usd > 0


def test_what_the_page_calls_configured_is_priced_in_each_profile() -> None:
    for profile in ("dev", "production", "mock"):
        settings = AiSettings.model_validate({"profile": profile})
        assert PriceBook.of(settings).without_price(configured_models(settings)) == [], profile


def test_an_estimate_says_it_is_one_and_where_it_comes_from() -> None:
    book = PriceBook.load()
    nvidia = [name for name in book.models if name.startswith("nvidia/")]
    assert len(nvidia) == 3
    for name in nvidia:
        assert book.price(name, input_tokens=1000).basis == "estimate"
        assert book.entries[name]["basis"]
    assert book.price("nova-3", seconds=1).basis == "list"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", book.version)


def test_a_call_without_a_price_counts_at_the_dearest_rates() -> None:
    book = PriceBook(
        {
            "cheap": {"input_per_million_tokens": "1", "output_per_million_tokens": "2"},
            "dear": {
                "periods": [
                    {"until": date(2026, 12, 31), "input_per_million_tokens": "3"},
                    {"output_per_million_tokens": "9"},
                ]
            },
        }
    )
    cost = book.price("nobody-knows", input_tokens=1_000_000, output_tokens=1_000_000)
    assert (cost.usd, cost.basis, cost.assumed_usd) == (None, "unpriced", Decimal(12))
    assert book.cost("nobody-knows", input_tokens=1) is None
    assert book.price("cheap", input_tokens=1_000_000).assumed_usd is None


def test_the_deployments_own_prices_take_the_shipped_ones_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "HV_AI_PRICES",
        '{"nvidia/nemotron-3.5-embed-1b": {"input_per_million_tokens": "0.5"},'
        ' "our-own": {"per_minute": "1"}, "storage.gb_month": {"usd": "0.05"}}',
    )
    settings = AiSettings(profile="mock")  # type: ignore[call-arg]
    book = PriceBook.of(settings)
    cost = book.price("nvidia/nemotron-3.5-embed-1b", input_tokens=1_000_000)
    assert (cost.usd, cost.basis) == (Decimal("0.5"), "set")
    assert book.price("our-own", seconds=30).usd == Decimal("0.5")
    assert book.service("storage.gb_month") == Decimal("0.05")
    assert book.version == f"{PriceBook.load().version}+own"


@pytest.mark.parametrize(
    "value", ['{"m": {"per_token": "1"}}', '{"m": {}}', '{"m": {"per_minute": "-1"}}']
)
def test_a_misspelt_price_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("HV_AI_PRICES", value)
    with pytest.raises(ValueError, match="HV_AI_PRICES"):
        AiSettings(profile="mock")  # type: ignore[call-arg]


def test_a_unit_price_belongs_to_a_service_only() -> None:
    with pytest.raises(ValueError, match="usd"):
        PriceBook.load(own={"a-model": {"usd": "1"}})
    with pytest.raises(ValueError, match="usd"):
        PriceBook.load(own={"storage.gb_month": {"per_minute": "1"}})


def test_every_service_names_its_source() -> None:
    services = PriceBook.load().services
    assert set(services) == {
        "call.participant_minute",
        "call.interviewer_minute",
        "call.recording_minute",
        "storage.gb_month",
    }
    for name, entry in services.items():
        assert str(entry["source"]).startswith("https://"), name
        assert isinstance(entry["retrieved"], date), name
        assert Decimal(str(entry["usd"])) > 0 and entry["basis"], name
