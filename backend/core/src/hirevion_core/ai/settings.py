"""AI configuration: the profile, the vendor keys and every model name (never in code)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
NEMOTRON_BASE_URL = "https://integrate.api.nvidia.com/v1"
# What HV_AI_PRICES may give: a model's rates, or `usd` for a unit of a service besides AI.
RATES = frozenset(
    {
        "input_per_million_tokens",
        "output_per_million_tokens",
        "per_minute",
        "per_thousand_characters",
        "usd",
    }
)
Provider = Literal["openrouter", "nemotron", "gemini", "openai"]
# OpenAI's models in the `production` profile, for each generic name left unset. gpt-5-mini was shut
# down on 2026-12-11 and gpt-5.4-nano ends on 2027-04-01; these are the replacements OpenAI names
# (developers.openai.com/api/docs/deprecations, read 2026-12-30). Not yet tried on our own tests.
OPENAI_MODELS = {
    "llm_model_fast": "gpt-6-luna",
    "llm_model_strong": "gpt-6.1-terra",
    "vision_model": "gpt-6.1-terra",
    "embedding_model": "text-embedding-3-large",
}
# What each `dev` route can use. OpenAI is the production profile (in `dev` it would get
# Gemini's model names).
ScreeningProvider = Literal["openrouter", "nemotron", "gemini"]
InterviewProvider = Literal["openrouter", "nemotron", "gemini"]
ScreeningFallback = Literal["nemotron", "openrouter", "gemini", "none"]
EmbeddingProvider = Literal["nemotron", "openrouter", "gemini"]


def _env(name: str, env: str) -> AliasChoices:
    return AliasChoices(name, env)


class AiSettings(BaseSettings):
    """`dev` = OpenRouter for screening + NVIDIA Nemotron for interviews + Deepgram for speech
    (ADR-0034; each route's provider is configurable), `production` = OpenAI + Deepgram,
    `mock` = no network. Names are read in any case (`nemotron_API_KEY` works)."""

    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    profile: Literal["dev", "production", "mock"] = Field(
        "dev", validation_alias=_env("profile", "HV_AI_PROFILE")
    )
    # The `dev` profile's providers per route (hirevion_core.ai.routing).
    screening_provider: ScreeningProvider = Field(
        "openrouter", validation_alias=_env("screening_provider", "HV_AI_SCREENING_PROVIDER")
    )
    interview_provider: InterviewProvider = Field(
        "nemotron", validation_alias=_env("interview_provider", "HV_AI_INTERVIEW_PROVIDER")
    )
    # Product-owner decision, 2026-11-14: when the screening provider can't serve (out of
    # credit, down, rate-limited) the same call goes here; `none` turns it off.
    screening_fallback: ScreeningFallback = Field(
        "nemotron", validation_alias=_env("screening_fallback", "HV_AI_SCREENING_FALLBACK")
    )
    # Every stored vector comes from this one provider, never a fallback: vectors from two
    # models aren't comparable.
    embedding_provider: EmbeddingProvider = Field(
        "nemotron", validation_alias=_env("embedding_provider", "HV_AI_EMBEDDING_PROVIDER")
    )
    openrouter_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=_env("openrouter_api_key", "OPENROUTER_API_KEY")
    )
    nemotron_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=_env("nemotron_api_key", "NEMOTRON_API_KEY")
    )
    openrouter_base_url: str = Field(
        OPENROUTER_BASE_URL, validation_alias=_env("openrouter_base_url", "HV_OPENROUTER_BASE_URL")
    )
    nemotron_base_url: str = Field(
        NEMOTRON_BASE_URL, validation_alias=_env("nemotron_base_url", "HV_NEMOTRON_BASE_URL")
    )
    openrouter_model_fast: str = Field(
        "openai/gpt-5.4-nano",
        validation_alias=_env("openrouter_model_fast", "HV_OPENROUTER_MODEL_FAST"),
    )
    openrouter_model_strong: str = Field(
        "openai/gpt-5-mini",
        validation_alias=_env("openrouter_model_strong", "HV_OPENROUTER_MODEL_STRONG"),
    )
    openrouter_embedding_model: str = Field(
        "openai/text-embedding-3-small",
        validation_alias=_env("openrouter_embedding_model", "HV_OPENROUTER_EMBEDDING_MODEL"),
    )
    # Reads scanned resumes. The live check found gpt-5.4-nano misreading a rendered word in
    # three of four runs (gpt-5-mini: none of three), and names and emails must come out exact.
    openrouter_vision_model: str = Field(
        "openai/gpt-5-mini",
        validation_alias=_env("openrouter_vision_model", "HV_OPENROUTER_VISION_MODEL"),
    )
    nemotron_model_fast: str = Field(
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        validation_alias=_env("nemotron_model_fast", "HV_NEMOTRON_MODEL_FAST"),
    )
    nemotron_model_strong: str = Field(
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        validation_alias=_env("nemotron_model_strong", "HV_NEMOTRON_MODEL_STRONG"),
    )
    # Checked on NVIDIA's API on 2026-11-14: 1,536-dimensional vectors (`dimensions`), and the
    # VL model read the live check's rendered word in two runs of two.
    nemotron_embedding_model: str = Field(
        "nvidia/nemotron-3.5-embed-1b",
        validation_alias=_env("nemotron_embedding_model", "HV_NEMOTRON_EMBEDDING_MODEL"),
    )
    nemotron_vision_model: str = Field(
        "nvidia/nemotron-3.5-super-vl-120b-a12b",
        validation_alias=_env("nemotron_vision_model", "HV_NEMOTRON_VISION_MODEL"),
    )
    gemini_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=_env("gemini_api_key", "GEMINI_API_KEY")
    )
    openai_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=_env("openai_api_key", "OPENAI_API_KEY")
    )
    deepgram_api_key: SecretStr = Field(
        SecretStr(""), validation_alias=_env("deepgram_api_key", "DEEPGRAM_API_KEY")
    )
    gemini_base_url: str = Field(
        GEMINI_OPENAI_BASE_URL, validation_alias=_env("gemini_base_url", "HV_LLM_BASE_URL")
    )
    openai_base_url: str | None = Field(
        None, validation_alias=_env("openai_base_url", "HV_OPENAI_BASE_URL")
    )
    llm_model_fast: str = Field(
        "gemini-3.1-flash-lite", validation_alias=_env("llm_model_fast", "HV_LLM_MODEL_FAST")
    )
    llm_model_strong: str = Field(
        "gemini-3.8-flash", validation_alias=_env("llm_model_strong", "HV_LLM_MODEL_STRONG")
    )
    embedding_model: str = Field(
        "gemini-embedding-2", validation_alias=_env("embedding_model", "HV_EMBEDDING_MODEL")
    )
    embedding_dimensions: int = Field(
        1536, validation_alias=_env("embedding_dimensions", "HV_EMBEDDING_DIMENSIONS")
    )
    vision_model: str = Field(
        "gemini-3.1-flash-lite", validation_alias=_env("vision_model", "HV_VISION_MODEL")
    )
    # The most tokens one answer may use, reasoning included. Every chat call sends it:
    # without it OpenRouter reserves credit for the model's whole output (65,536 tokens) and
    # refuses the call when the balance is lower.
    max_output_tokens: int = Field(
        16384, gt=0, validation_alias=_env("max_output_tokens", "HV_LLM_MAX_OUTPUT_TOKENS")
    )
    # How long one strong-tier chat call (screening, evaluation, question generation), and one
    # image or page reading, may take, the SDK's retries included.
    # Reasoning models think before they answer: Nemotron's evaluation took 13 to 65 s per
    # question on 2026-11-15, and its synthesis ran past 30 s on every try.
    llm_timeout_seconds: float = Field(
        180.0, gt=0, validation_alias=_env("llm_timeout_seconds", "HV_LLM_TIMEOUT_SECONDS")
    )
    stt_model: str = Field("nova-3", validation_alias=_env("stt_model", "HV_STT_MODEL"))
    stt_language: str = Field("en", validation_alias=_env("stt_language", "HV_STT_LANGUAGE"))
    tts_voice: str = Field("aura-2-thalia-en", validation_alias=_env("tts_voice", "HV_TTS_VOICE"))
    # The mock profile's fixed answers, as a JSON file of {purpose: answer} (end-to-end tests).
    mock_scripts: Path | None = Field(
        None, validation_alias=_env("mock_scripts", "HV_AI_MOCK_SCRIPTS")
    )
    # This deployment's own prices in US dollars, from its invoices or contract, in place of
    # prices.yaml's: {"nvidia/nemotron-3.5-embed-1b": {"input_per_million_tokens": "0.01"}}.
    prices: dict[str, dict[str, Decimal]] = Field(
        default_factory=dict, validation_alias=_env("prices", "HV_AI_PRICES")
    )
    # The monthly AI spend allowed to an organisation that has no `ai.cost.usd` quota row.
    monthly_budget_usd: Decimal = Field(
        Decimal("50"), validation_alias=_env("monthly_budget_usd", "HV_AI_MONTHLY_BUDGET_USD")
    )

    @field_validator("prices")
    @classmethod
    def _known_rates(cls, value: dict[str, dict[str, Decimal]]) -> dict[str, dict[str, Decimal]]:
        """A misspelt rate would price every call at nothing."""
        for name, rates in value.items():
            unknown = sorted(set(rates) - RATES)
            if unknown or not rates or any(rate < 0 for rate in rates.values()):
                raise ValueError(f"HV_AI_PRICES: {name} needs one of {', '.join(sorted(RATES))}")
        return value

    @model_validator(mode="after")
    def _openai_models(self) -> AiSettings:
        """The generic model names mean Gemini's in `dev` and OpenAI's in `production`: OpenAI
        answers 404 to a Gemini name, at the first candidate's first question."""
        if self.profile != "production":
            return self
        for name, model in OPENAI_MODELS.items():
            if name not in self.model_fields_set:
                setattr(self, name, model)
            elif self.openai_base_url is None and str(getattr(self, name)).startswith("gemini"):
                raise ValueError(
                    f"HV_{name.upper()} is a Gemini model, and the production profile calls "
                    f"OpenAI: leave it out for {model}, or name another OpenAI model"
                )
        return self


def load_ai_settings() -> AiSettings:
    return AiSettings(_env_file=repo_env_file())  # type: ignore[call-arg]
