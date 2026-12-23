"""Secrets inside a queued email (C8-34, ADR-0091; ADR-0123). What lets its reader in, a single-use
link or a code, is sealed with AES-256-GCM under `HV_MAIL_KEY` before it's written to the outbox;
only the mail consumer opens it, as it writes the email. The outbox row, the stream entry and a
dead-lettered email hold the sealed value, never the secret. The recipient's address is the
associated data, so a sealed value can't be moved to another email."""

from __future__ import annotations

import base64
import binascii
import os
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from hirevion_core.access.errors import Unavailable
from hirevion_core.mail.settings import MailSettings

PREFIX = "sealed:v1:"
# The values of an email's context that may let its reader in.
SECRET_NAMES = ("link", "account_link", "code")
_NONCE = 12
_PURPOSE = b"mail:"


def mail_key(settings: MailSettings) -> bytes:
    raw = settings.mail_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable("mail-key-missing", "This email can't be sent: HV_MAIL_KEY isn't set")
    return key


def _associated(to: str) -> bytes:
    return _PURPOSE + to.strip().casefold().encode("utf-8")


def seal(settings: MailSettings, to: str, value: str) -> str:
    nonce = os.urandom(_NONCE)
    sealed = nonce + AESGCM(mail_key(settings)).encrypt(
        nonce, value.encode("utf-8"), _associated(to)
    )
    return PREFIX + base64.urlsafe_b64encode(sealed).decode("ascii")


def unseal(settings: MailSettings, to: str, value: str) -> str:
    key = mail_key(settings)
    try:
        if not value.startswith(PREFIX):
            raise ValueError("not a sealed value")
        raw = base64.urlsafe_b64decode(value[len(PREFIX) :])
        return AESGCM(key).decrypt(raw[:_NONCE], raw[_NONCE:], _associated(to)).decode("utf-8")
    except (InvalidTag, ValueError, binascii.Error) as error:
        raise Unavailable(
            "mail-secret-unreadable",
            "A sealed part of this email can't be read (HV_MAIL_KEY changed); send it again",
        ) from error


def sealed_context(
    settings: MailSettings, to: str, context: Mapping[str, str]
) -> tuple[dict[str, str], list[str]]:
    """The context with its secrets sealed, and which those are."""
    names = [name for name in SECRET_NAMES if context.get(name)]
    return {**context, **{name: seal(settings, to, context[name]) for name in names}}, names


def opened_context(settings: MailSettings, payload: Mapping[str, Any]) -> dict[str, Any]:
    """A queued email's context with its secrets opened: only to write the email."""
    context = dict(payload["context"])
    for name in payload.get("sealed") or []:
        context[name] = unseal(settings, payload["to"], str(context[name]))
    return context
