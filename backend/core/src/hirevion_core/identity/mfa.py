"""Two-step sign-in's secrets, recovery codes and policy (D4-1 SP-19, ADR-0086).

- **Secrets** are sealed with AES-256-GCM under `HV_MFA_KEY`, with the user's id and the purpose
  as associated data, so a sealed secret can't be moved to another account.
- **Recovery codes** are ten random codes shown once; only the SHA-256 of each (lowercased,
  without separators) is stored, and each works once. At about 49 bits each they don't need a
  slow hash: guessing is bounded by the sign-in lockout.
- **Who must use it:** the Platform's super admins always; in an organisation, its
  `security.mfa` setting: `everyone`, `admins` (the default) or `optional`.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import secrets
from collections.abc import Collection, Mapping
from typing import Any, Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from hirevion_core.access.errors import Unavailable
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.settings import IdentitySettings

MfaPolicy = Literal["optional", "admins", "everyone"]
MFA_POLICIES: tuple[MfaPolicy, ...] = ("optional", "admins", "everyone")
DEFAULT_POLICY: MfaPolicy = "admins"
# The roles `admins` covers; the Platform's own users are always covered.
ADMIN_ROLES = frozenset({"org_admin", "super_admin"})

RECOVERY_CODES = 10
# No 0/o, 1/l/i: codes are read off paper and typed.
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
_RECOVERY_LENGTH = 10
_NONCE = 12
_PURPOSE = b"totp"


def _key(settings: IdentitySettings) -> bytes:
    raw = settings.mfa_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable(
            "mfa-key-missing",
            "Two-step sign-in can't be set up: HV_MFA_KEY isn't set",
        )
    return key


def seal_secret(settings: IdentitySettings, user_id: UUID, secret: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(_key(settings)).encrypt(nonce, secret, user_id.bytes + _PURPOSE)


def open_secret(settings: IdentitySettings, user_id: UUID, sealed: bytes) -> bytes:
    try:
        return AESGCM(_key(settings)).decrypt(
            sealed[:_NONCE], sealed[_NONCE:], user_id.bytes + _PURPOSE
        )
    except (InvalidTag, ValueError) as error:
        raise Unavailable(
            "mfa-secret-unreadable",
            "The two-step secret can't be read (the key changed); ask an admin to reset it",
        ) from error


def new_recovery_codes(count: int = RECOVERY_CODES) -> list[str]:
    codes: set[str] = set()
    while len(codes) < count:
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(_RECOVERY_LENGTH))
        codes.add(f"{raw[:5]}-{raw[5:]}")
    return sorted(codes)


def normalise_recovery_code(text: str) -> str | None:
    """The code as stored (lowercase, no spaces or dashes), or None if it can't be one."""
    code = "".join(text.split()).replace("-", "").lower()
    if len(code) != _RECOVERY_LENGTH or any(c not in RECOVERY_ALPHABET for c in code):
        return None
    return code


def hash_recovery_code(code: str) -> bytes:
    normalised = normalise_recovery_code(code) or ""
    return hashlib.sha256(normalised.encode("ascii")).digest()


def mfa_policy(security: Mapping[str, Any] | None) -> MfaPolicy:
    value = (security or {}).get("mfa")
    for policy in MFA_POLICIES:
        if value == policy:
            return policy
    return DEFAULT_POLICY


def mfa_required(*, organization_id: UUID, role_keys: Collection[str], policy: MfaPolicy) -> bool:
    if organization_id == PLATFORM_ORGANIZATION_ID:
        return True
    if policy == "everyone":
        return True
    if policy == "admins":
        return any(role in ADMIN_ROLES for role in role_keys)
    return False


__all__ = [
    "DEFAULT_POLICY",
    "MFA_POLICIES",
    "MfaPolicy",
    "hash_recovery_code",
    "mfa_policy",
    "mfa_required",
    "new_recovery_codes",
    "normalise_recovery_code",
    "open_secret",
    "seal_secret",
]
