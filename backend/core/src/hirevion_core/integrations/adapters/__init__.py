"""The providers (ADR-0064). The only place that knows which ATS it is talking to:
`tests/test_adapter_boundary.py` fails the build if a provider's name or API appears elsewhere.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from hirevion_core.integrations.adapters import (
    custom_rest,
    greenhouse,
    icims,
    lever,
    oracle,
    successfactors,
    workday,
)
from hirevion_core.integrations.adapters.http import HttpClient
from hirevion_core.integrations.model import AdapterError, AtsAdapter

Factory = Callable[[dict[str, Any], dict[str, Any], HttpClient], AtsAdapter]
Validator = Callable[[dict[str, Any]], dict[str, Any]]

# provider -> (validate the non-secret configuration, build an adapter, the secret fields)
PROVIDERS: dict[str, tuple[Validator, Factory, tuple[str, ...]]] = {
    custom_rest.PROVIDER: (custom_rest.validate_config, custom_rest.CustomRestAdapter, ("token",)),
    greenhouse.PROVIDER: (
        greenhouse.validate_config,
        greenhouse.GreenhouseAdapter,
        greenhouse.SECRETS,
    ),
    lever.PROVIDER: (lever.validate_config, lever.LeverAdapter, lever.SECRETS),
    successfactors.PROVIDER: (
        successfactors.validate_config,
        successfactors.SuccessFactorsAdapter,
        successfactors.SECRETS,
    ),
    oracle.PROVIDER: (oracle.validate_config, oracle.OracleRecruitingAdapter, oracle.SECRETS),
    workday.PROVIDER: (workday.validate_config, workday.WorkdayAdapter, workday.SECRETS),
    icims.PROVIDER: (icims.validate_config, icims.IcimsAdapter, icims.SECRETS),
}


def provider_names() -> list[str]:
    return sorted(PROVIDERS)


def validate(provider: str, config: dict[str, Any]) -> dict[str, Any]:
    if provider not in PROVIDERS:
        raise AdapterError(f"Unknown provider: {provider[:40]}")
    return PROVIDERS[provider][0](config)


def secret_fields(provider: str) -> tuple[str, ...]:
    return PROVIDERS[provider][2] if provider in PROVIDERS else ()


async def build_adapter(
    provider: str,
    config: dict[str, Any],
    secrets: dict[str, Any],
    *,
    allow_private: bool,
    transport: httpx.AsyncBaseTransport | None = None,
    patient: bool = True,
) -> AtsAdapter:
    checked = validate(provider, config)
    http = await HttpClient.open(
        str(checked["base_url"]),
        allow_private=allow_private,
        transport=transport,
        patient=patient,
    )
    try:
        return PROVIDERS[provider][1](checked, secrets, http)
    except Exception:
        await http.aclose()
        raise
