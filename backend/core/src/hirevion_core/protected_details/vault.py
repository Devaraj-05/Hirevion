"""The answers' safe: who somebody is becomes a key that can't be turned back, and what they
said is sealed, before either reaches the database.

- **The key of a person** is an HMAC of their id under `HV_PROTECTED_DETAILS_KEY`, which the
  database never sees. So nobody who can only query the database can say whose a row is, or find
  a candidate's.
- **The answers** are sealed with AES-256-GCM, bound to that key, and always the same length, so
  their size gives nothing away.
- **The table** can't be read by the role the services connect as. They call five functions of
  the schema `protected_details`; this module is the only place that does."""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Unavailable

_NONCE = 12
_LENGTH = 512
"""Every sealed answer is this long before sealing."""


class VaultSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    # 32 random bytes, base64 (for example `openssl rand -base64 32`).
    protected_details_key: SecretStr = SecretStr("")


@dataclass(frozen=True, slots=True)
class Kept:
    """One person's own answers, for that person."""

    answers: dict[str, str]
    notice_version: str
    answered_on: date
    keep_until: date


@dataclass(frozen=True, slots=True)
class Answered:
    answers: dict[str, str]
    on: date


@lru_cache(maxsize=4)
def _derived(raw: bytes, use: bytes) -> bytes:
    return HKDF(SHA256(), 32, None, b"hirevion protected details: " + use).derive(raw)


class Vault:
    def __init__(self, settings: VaultSettings | None = None) -> None:
        given = (settings or VaultSettings()).protected_details_key.get_secret_value()
        try:
            raw = base64.b64decode(given, validate=True) if given else b""
        except (binascii.Error, ValueError):
            raw = b""
        self._raw = raw if len(raw) == 32 else None

    @property
    def ready(self) -> bool:
        return self._raw is not None

    def _key(self, use: bytes) -> bytes:
        if self._raw is None:
            raise Unavailable(
                "protected-details-key-missing",
                "Protected details can't be kept: HV_PROTECTED_DETAILS_KEY isn't set",
            )
        return _derived(self._raw, use)

    def person(self, organization_id: UUID, candidate_id: UUID) -> bytes:
        return hmac.digest(
            self._key(b"person"), organization_id.bytes + candidate_id.bytes, hashlib.sha256
        )

    def _seal(self, person: bytes, answers: Mapping[str, str]) -> bytes:
        plain = json.dumps(dict(answers), sort_keys=True).encode().ljust(_LENGTH)
        nonce = os.urandom(_NONCE)
        return nonce + AESGCM(self._key(b"answers")).encrypt(nonce, plain, person)

    def _open(self, person: bytes, sealed: bytes) -> dict[str, str]:
        try:
            plain = AESGCM(self._key(b"answers")).decrypt(sealed[:_NONCE], sealed[_NONCE:], person)
        except InvalidTag as error:
            raise Unavailable(
                "protected-details-unreadable", "The answers can't be read: the key changed"
            ) from error
        found: dict[str, str] = json.loads(plain)
        return found

    async def save(
        self,
        session: AsyncSession,
        organization_id: UUID,
        candidate_id: UUID,
        answers: Mapping[str, str],
        *,
        notice_version: str,
        locale: str,
        today: date,
        keep_until: date,
    ) -> None:
        person = self.person(organization_id, candidate_id)
        await session.execute(
            text("SELECT protected_details.save(:person, :sealed, :notice, :locale, :day, :until)"),
            {
                "person": person,
                "sealed": self._seal(person, answers),
                "notice": notice_version,
                "locale": locale,
                "day": today,
                "until": keep_until,
            },
        )

    async def own(
        self, session: AsyncSession, organization_id: UUID, candidate_id: UUID
    ) -> Kept | None:
        """The person's own answers: only the portal asks, for whoever is signed in."""
        person = self.person(organization_id, candidate_id)
        row = (
            await session.execute(
                text("SELECT * FROM protected_details.own(:person)"), {"person": person}
            )
        ).first()
        if row is None:
            return None
        return Kept(
            self._open(person, row.sealed), row.notice_version, row.answered_on, row.keep_until
        )

    async def forget(
        self, session: AsyncSession, organization_id: UUID, candidate_id: UUID
    ) -> bool:
        """Deletes the person's answers, at their word or with everything else about them. With no
        key none can have been kept."""
        if not self.ready:
            return False
        return bool(
            await session.scalar(
                text("SELECT protected_details.forget(:person)"),
                {"person": self.person(organization_id, candidate_id)},
            )
        )

    async def for_figures(self, session: AsyncSession, today: date) -> dict[bytes, Answered]:
        """Everybody's answers by their key. Only `figures` may use this, and what it gives out
        is about groups."""
        rows = await session.execute(
            text("SELECT * FROM protected_details.for_figures(:today)"), {"today": today}
        )
        return {
            bytes(row.person): Answered(
                self._open(bytes(row.person), bytes(row.sealed)), row.answered_on
            )
            for row in rows
        }


async def expire(session: AsyncSession, today: date) -> int:
    """Deletes the organisation's answers whose time is over."""
    return int(
        await session.scalar(text("SELECT protected_details.expire(:today)"), {"today": today}) or 0
    )
