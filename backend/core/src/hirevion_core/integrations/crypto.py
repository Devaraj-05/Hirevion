"""Integration credentials at rest (ADR-0064): AES-256-GCM under `HV_INTEGRATIONS_KEY`, with the
integration's id as associated data, so a sealed value can't be moved to another integration."""

from __future__ import annotations

import base64
import binascii
import json
import os
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.access.errors import Unavailable

_NONCE = 12


class IntegrationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    # 32 random bytes, base64 (for example `openssl rand -base64 32`).
    integrations_key: SecretStr = SecretStr("")
    # Lets integrations call private and loopback addresses (local mocks only; never in production).
    integrations_allow_private: bool = False


def _key(settings: IntegrationSettings) -> bytes:
    raw = settings.integrations_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable(
            "integrations-key-missing",
            "Integration credentials can't be stored: HV_INTEGRATIONS_KEY isn't set",
        )
    return key


def seal(settings: IntegrationSettings, integration_id: UUID, secrets: dict[str, str]) -> bytes:
    nonce = os.urandom(_NONCE)
    data = json.dumps(secrets, sort_keys=True).encode("utf-8")
    return nonce + AESGCM(_key(settings)).encrypt(nonce, data, integration_id.bytes)


def open_sealed(
    settings: IntegrationSettings, integration_id: UUID, sealed: bytes | None
) -> dict[str, Any]:
    if not sealed:
        return {}
    try:
        plain = AESGCM(_key(settings)).decrypt(
            sealed[:_NONCE], sealed[_NONCE:], integration_id.bytes
        )
    except InvalidTag as error:
        raise Unavailable(
            "integration-credentials-unreadable",
            "The stored credentials can't be read (the key changed); enter them again",
        ) from error
    loaded: dict[str, Any] = json.loads(plain)
    return loaded
