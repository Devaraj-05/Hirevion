"""Read and create the gitignored root .env file used for local development."""

from __future__ import annotations

import base64
import re
import secrets
from pathlib import Path

from hirevion_core.ai.settings import AiSettings
from hirevion_core.candidate_access.tokens import generate_key_b64

# The key each `dev` route provider needs (ADR-0034); Deepgram speaks in every profile.
_ROUTE_KEYS = {
    "openrouter": "OPENROUTER_API_KEY",
    "nemotron": "NEMOTRON_API_KEY",
    "gemini": "GEMINI_API_KEY",
}
GENERATED_KEYS: dict[str, int] = {
    "POSTGRES_PASSWORD": 32,
    # Passwords for the application and outbox-relay database roles (ADR-0009).
    "POSTGRES_APP_PASSWORD": 32,
    "POSTGRES_RELAY_PASSWORD": 32,
    "VALKEY_PASSWORD": 32,
    "LIVEKIT_API_SECRET": 48,
    "GLITCHTIP_SECRET_KEY": 50,
    # The password of the development users `hv seed-identity` creates (15+ characters).
    "HV_SEED_PASSWORD": 24,
    # What Grafana shows the API with the alerting's heartbeat (ADR-0139).
    "HV_ALERT_HEARTBEAT_TOKEN": 32,
}
# Values that must be standard base64: number of random bytes. Azure storage keys, and the
# AES-256 keys that seal two-step sign-in secrets (D4-1, ADR-0086), single sign-on client secrets
# (D4-2, ADR-0087) and the links and codes in queued emails (ADR-0123).
GENERATED_BASE64_KEYS: dict[str, int] = {
    "AZURE_STORAGE_KEY": 64,
    "HV_MFA_KEY": 32,
    "HV_SSO_KEY": 32,
    "HV_MAIL_KEY": 32,
    "HV_PROTECTED_DETAILS_KEY": 32,
    "HV_INTEGRATIONS_KEY": 32,
    "HV_IDENTITY_PHOTOS_KEY": 32,
    "HV_BACKUP_KEY": 32,
}
# Signing keys: base64 PKCS #8 P-256 private keys (the candidate tokens' key, ADR-0021).
GENERATED_SIGNING_KEYS: tuple[str, ...] = ("HV_CANDIDATE_TOKEN_KEY",)
_PLACEHOLDER = re.compile(r"^(<.*>|changeme|replace[-_ ]?me|your[-_ ].*)$", re.IGNORECASE)


def parse_env(text: str) -> dict[str, str]:
    """Parse KEY=VALUE lines, ignoring blanks and comments; strips quotes and 'export '."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def is_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or _PLACEHOLDER.match(stripped) is not None


def _env_name(field: str) -> str:
    """The environment name the app reads `field` from (its last alias), in lower case."""
    alias = AiSettings.model_fields[field].validation_alias
    choices = getattr(alias, "choices", [alias])
    return str(choices[-1]).lower()


def required_keys(values: dict[str, str]) -> tuple[str, ...]:
    """The keys the providers in `values` need (the screening and interview routes, the
    screening fallback, the embeddings), with the app's defaults for unset ones."""
    by_name = {key.lower(): value.strip().lower() for key, value in values.items()}
    fields = (
        "screening_provider",
        "screening_fallback",
        "interview_provider",
        "embedding_provider",
    )
    providers = [
        by_name.get(_env_name(field)) or AiSettings.model_fields[field].default for field in fields
    ]
    keys = [_ROUTE_KEYS[provider] for provider in providers if provider in _ROUTE_KEYS]
    return tuple(dict.fromkeys([*keys, "DEEPGRAM_API_KEY"]))


def missing_required(values: dict[str, str], required: tuple[str, ...] | None = None) -> list[str]:
    by_name = {key.lower(): value for key, value in values.items()}  # names in any case
    needed = required if required is not None else required_keys(values)
    return [key for key in needed if is_placeholder(by_name.get(key.lower(), ""))]


def generate_local_secrets() -> dict[str, str]:
    values = {key: secrets.token_urlsafe(length)[:length] for key, length in GENERATED_KEYS.items()}
    for key, size in GENERATED_BASE64_KEYS.items():
        values[key] = base64.b64encode(secrets.token_bytes(size)).decode("ascii")
    for key in GENERATED_SIGNING_KEYS:
        values[key] = generate_key_b64()
    return values


def render_env(example_text: str, generated: dict[str, str]) -> str:
    """Return the example text with empty generated-secret keys filled in."""
    lines: list[str] = []
    for line in example_text.splitlines():
        name, sep, value = line.partition("=")
        name = name.strip()
        is_comment = line.lstrip().startswith("#")
        if sep and not is_comment and name in generated and not value.strip():
            lines.append(f"{name}={generated[name]}")
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


def sync_env(example_text: str, env_text: str, generated: dict[str, str]) -> tuple[str, list[str]]:
    """Append keys that are in the example but missing from the env text; keep existing values.
    Names match in any case, as the settings read them: a key written `nemotron_API_KEY` is
    the example's NEMOTRON_API_KEY, and an empty copy appended after it would override it."""
    existing = {key.lower() for key in parse_env(env_text)}
    added: list[str] = []
    lines: list[str] = []
    for key, example_value in parse_env(example_text).items():
        if key.lower() in existing:
            continue
        added.append(key)
        lines.append(f"{key}={example_value or generated.get(key, '')}")
    if not added:
        return env_text, []
    base = env_text if not env_text or env_text.endswith("\n") else env_text + "\n"
    return base + "# Added by `hv env-sync`\n" + "\n".join(lines) + "\n", added


def init_env(example_path: Path, env_path: Path) -> bool:
    """Create env_path from example_path with fresh local secrets; never overwrites."""
    if env_path.exists():
        return False
    example_text = example_path.read_text(encoding="utf-8")
    env_path.write_text(render_env(example_text, generate_local_secrets()), encoding="utf-8")
    return True
