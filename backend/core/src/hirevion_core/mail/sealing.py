"""Secrets inside a queued email (C8-34, ADR-0091). A value only the recipient may read, such as
a candidate's password, is sealed with AES-256-GCM under `HV_MAIL_KEY` before it's written to the
outbox; only the mail consumer opens it, as it writes the email. The outbox row, the stream entry
and a dead-lettered email hold the sealed value, never the secret. The recipient's address is the
associated data, so a sealed value can't be moved to another email."""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from hirevion_core.access.errors import Unavailable
from hirevion_core.mail.settings import MailSettings

PREFIX = "sealed:v1:"
_NONCE = 12
_PURPOSE = b"mail:"


def _key(settings: MailSettings) -> bytes:
    raw = settings.mail_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable(
            "mail-key-missing", "Emails with a password can't be sent: HV_MAIL_KEY isn't set"
        )
    return key


def _associated(to: str) -> bytes:
    return _PURPOSE + to.strip().casefold().encode("utf-8")


def seal(settings: MailSettings, to: str, value: str) -> str:
    nonce = os.urandom(_NONCE)
    sealed = nonce + AESGCM(_key(settings)).encrypt(nonce, value.encode("utf-8"), _associated(to))
    return PREFIX + base64.urlsafe_b64encode(sealed).decode("ascii")


def unseal(settings: MailSettings, to: str, value: str) -> str:
    key = _key(settings)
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
