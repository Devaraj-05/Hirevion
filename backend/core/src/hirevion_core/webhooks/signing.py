"""How a webhook proves where it comes from: the open Standard Webhooks scheme
(standardwebhooks.com), for which receivers find a library in most languages.

- **Secret:** `whsec_` and 32 random bytes in base64, one per address.
- **Signature:** `v1,` and the base64 HMAC-SHA256 of `<webhook-id>.<webhook-timestamp>.<body>`.
  The time is that of the attempt, and signed, so a recorded request can't be replayed later.
- **Changing the secret:** for a while each request carries a signature with each of the two
  secrets, separated by a space, so the receiver can change over without losing one.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
from collections.abc import Mapping, Sequence
from datetime import datetime

PREFIX = "whsec_"
TOLERANCE_SECONDS = 300


def new_secret() -> str:
    return PREFIX + base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def _signature(secret: str, event_id: str, timestamp: str, body: bytes) -> str:
    try:
        key = base64.b64decode(secret.removeprefix(PREFIX), validate=True)
    except binascii.Error as error:
        raise ValueError("not a signing secret") from error
    signed = b".".join((event_id.encode("ascii"), timestamp.encode("ascii"), body))
    return "v1," + base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode("ascii")


def headers(signing: Sequence[str], event_id: str, body: bytes, *, now: datetime) -> dict[str, str]:
    timestamp = str(int(now.timestamp()))
    return {
        "webhook-id": event_id,
        "webhook-timestamp": timestamp,
        "webhook-signature": " ".join(
            _signature(secret, event_id, timestamp, body) for secret in signing
        ),
    }


def verify(secret: str, given: Mapping[str, str], body: bytes, *, now: datetime) -> bool:
    """What a receiver does (docs/api/webhooks.md has it for them): the sample's twin, for tests."""
    timestamp = given.get("webhook-timestamp", "")
    if not timestamp.isascii() or not timestamp.isdigit():
        return False
    if abs(now.timestamp() - int(timestamp)) > TOLERANCE_SECONDS:
        return False
    wanted = _signature(secret, given.get("webhook-id", ""), timestamp, body)
    return any(
        hmac.compare_digest(wanted, one) for one in given.get("webhook-signature", "").split(" ")
    )
