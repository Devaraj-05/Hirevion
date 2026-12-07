"""Time-based one-time codes (RFC 6238 over RFC 4226; D4-1 SP-19, ADR-0086).

HMAC-SHA1, six digits and 30-second steps: what every authenticator app reads from an
`otpauth://` URI. A code is accepted one step either side of now (clock drift), and only for a
step later than the last one used, so a code can't be replayed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import struct
from datetime import datetime
from urllib.parse import quote

import segno

STEP_SECONDS = 30
DIGITS = 6
DRIFT_STEPS = 1
SECRET_BYTES = 20


def generate_secret() -> bytes:
    """160 random bits, the size RFC 4226 recommends for HMAC-SHA1."""
    return secrets.token_bytes(SECRET_BYTES)


def encode_secret(secret: bytes) -> str:
    """Base32 without padding, as authenticator apps expect it."""
    return base64.b32encode(secret).decode("ascii").rstrip("=")


def step_at(when: datetime) -> int:
    return int(when.timestamp()) // STEP_SECONDS


def code_at(secret: bytes, step: int, *, digits: int = DIGITS) -> str:
    """RFC 4226's HOTP value for the counter `step`."""
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**digits).zfill(digits)


def verify(secret: bytes, code: str, *, now: datetime, last_step: int | None) -> int | None:
    """The step `code` belongs to, or None. Spaces are allowed (codes are often read in two
    halves); anything else that isn't six digits is refused without a comparison."""
    given = code.replace(" ", "")
    if len(given) != DIGITS or not given.isascii() or not given.isdigit():
        return None
    current = step_at(now)
    matched: int | None = None
    # Every candidate is compared, in constant time, whatever matched first.
    for step in range(current - DRIFT_STEPS, current + DRIFT_STEPS + 1):
        if hmac.compare_digest(code_at(secret, step), given) and matched is None:
            matched = step
    if matched is None or (last_step is not None and matched <= last_step):
        return None
    return matched


def provisioning_uri(secret: bytes, *, account: str, issuer: str) -> str:
    """The `otpauth://` URI an authenticator app reads (Key Uri Format)."""
    label = f"{quote(issuer, safe='')}:{quote(account, safe='')}"
    return (
        f"otpauth://totp/{label}?secret={encode_secret(secret)}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={STEP_SECONDS}"
    )


def qr_svg(uri: str) -> str:
    """The URI as a QR code: a self-contained SVG with no script, shown as an image."""
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(
        buffer, kind="svg", scale=4, border=2, xmldecl=False, dark="#000", light="#fff"
    )
    return buffer.getvalue().decode("utf-8")


__all__ = [
    "DIGITS",
    "STEP_SECONDS",
    "code_at",
    "encode_secret",
    "generate_secret",
    "provisioning_uri",
    "qr_svg",
    "step_at",
    "verify",
]
