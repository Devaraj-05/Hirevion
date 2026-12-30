"""Reports about emails, from whoever sends them (Q44; ADR-0121), as `DeliveryEvent`s:

- **Amazon SES** through an SNS topic. Each message is signed by SNS; the certificate is only
  fetched from an SNS address of Amazon's, and only our own topic is listened to.
- **SendGrid's** signed event webhook (ECDSA over the timestamp and the body).
- **Bounce messages** (RFC 3464, "delivery status notifications"), as any mail server returns them:
  read from a mailbox, or posted here by a mail server's own rule.

Nothing here changes anything: `deliveries.apply` does.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
from collections.abc import Awaitable, Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.message import Message
from email.policy import compat32
from typing import Any
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import load_der_public_key

from hirevion_core.mail.deliveries import DeliveryEvent, nobody_there

MAX_BYTES = 2 * 1024 * 1024
# A provider that couldn't reach us tries again for up to a day, and a report applied twice changes
# nothing: one that is refused for its age would be lost for good.
MAX_AGE = timedelta(hours=25)
"""How old a signed report may be: a recorded one can't be played back later."""


class Unverified(Exception):
    """The report's signature isn't the provider's; nothing in it is believed."""


def _decoded(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as error:
        raise Unverified("the signature isn't base64") from error


def _json(body: bytes | str) -> Any:
    try:
        return json.loads(body)
    except ValueError as error:
        raise Unverified("the report isn't JSON") from error


# SendGrid

SENDGRID_SIGNATURE = "x-twilio-email-event-webhook-signature"
SENDGRID_TIMESTAMP = "x-twilio-email-event-webhook-timestamp"


def verify_sendgrid(public_key: str, body: bytes, signature: str, timestamp: str) -> None:
    try:
        key = load_der_public_key(base64.b64decode(public_key))
    except (ValueError, binascii.Error) as error:
        raise Unverified("HV_SENDGRID_WEBHOOK_KEY isn't a public key") from error
    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise Unverified("HV_SENDGRID_WEBHOOK_KEY isn't an elliptic-curve key")
    try:
        key.verify(_decoded(signature), timestamp.encode() + body, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature as error:
        raise Unverified("the signature doesn't match") from error


def sendgrid_events(
    public_key: str, body: bytes, headers: Mapping[str, str], *, now: datetime | None = None
) -> list[DeliveryEvent]:
    timestamp = headers.get(SENDGRID_TIMESTAMP, "")
    verify_sendgrid(public_key, body, headers.get(SENDGRID_SIGNATURE, ""), timestamp)
    try:
        sent = datetime.fromtimestamp(int(timestamp), UTC)
    except (ValueError, OverflowError, OSError) as error:
        raise Unverified("the timestamp isn't a time") from error
    if abs((now or datetime.now(UTC)) - sent) > MAX_AGE:
        raise Unverified("the report is too old")
    found = _json(body)
    return [
        event
        for item in (found if isinstance(found, list) else [])
        if isinstance(item, dict) and (event := _sendgrid(item)) is not None
    ]


def _sendgrid(item: dict[str, Any]) -> DeliveryEvent | None:
    said = str(item.get("reason") or item.get("response") or "") or None
    about: dict[str, Any] = {
        "reference": str(item.get("hirevion") or item.get("smtp-id") or "") or None,
        "recipient": str(item.get("email") or "") or None,
        "detail": said,
    }
    match item.get("event"):
        case "delivered":
            return DeliveryEvent("delivered", **about)
        case "deferred":
            return DeliveryEvent("delayed", **about)
        case "bounce":
            # "blocked" is the receiving server refusing for now, for its own reasons.
            lasting = item.get("type") != "blocked"
            return DeliveryEvent("bounced", permanent=lasting, **about)
        case "dropped":
            # Not tried, because the address is on SendGrid's own list of failed ones.
            known = (said or "").lower()
            if "spam" in known:
                return DeliveryEvent("complaint", **about)
            if "unsubscribed" in known:
                return DeliveryEvent("unsubscribed", **about)
            lasting = "bounced" in known or "invalid" in known
            return DeliveryEvent("bounced", permanent=lasting, **about)
        case "spamreport":
            return DeliveryEvent("complaint", **about)
        case "unsubscribe" | "group_unsubscribe":
            return DeliveryEvent("unsubscribed", **about)
    return None


# Amazon SES, through Amazon SNS

FetchCertificate = Callable[[str], Awaitable[bytes]]
_SNS_HOST = re.compile(r"sns\.[a-z0-9-]{3,40}\.amazonaws\.com(\.cn)?")
_SIGNED = {
    "Notification": ("Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type"),
    "SubscriptionConfirmation": (
        "Message",
        "MessageId",
        "SubscribeURL",
        "Timestamp",
        "Token",
        "TopicArn",
        "Type",
    ),
}
_SIGNED["UnsubscribeConfirmation"] = _SIGNED["SubscriptionConfirmation"]


def sns_address(url: str) -> bool:
    """Whether `url` is an SNS address of Amazon's own, over https."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and port in (None, 443)
        and parts.username is None
        and _SNS_HOST.fullmatch(parts.hostname or "") is not None
    )


def _to_sign(message: Mapping[str, Any]) -> bytes:
    names = _SIGNED.get(str(message.get("Type")))
    if names is None:
        raise Unverified("an unknown kind of SNS message")
    lines = [f"{name}\n{message[name]}\n" for name in names if message.get(name) is not None]
    return "".join(lines).encode("utf-8")


async def verify_sns(
    message: Mapping[str, Any], topic: str, fetch: FetchCertificate, *, now: datetime | None = None
) -> None:
    """Refuses anything SNS didn't sign, for another topic, or old."""
    if not topic or message.get("TopicArn") != topic:
        raise Unverified("another topic")
    address = str(message.get("SigningCertURL") or "")
    if not sns_address(address) or not address.endswith(".pem"):
        raise Unverified("the certificate isn't at an Amazon SNS address")
    moment = now or datetime.now(UTC)
    try:
        stamped = datetime.fromisoformat(str(message.get("Timestamp")))
        fresh = abs(moment - stamped) <= MAX_AGE
    except (TypeError, ValueError) as error:
        raise Unverified("the timestamp isn't a time") from error
    if not fresh:
        raise Unverified("the report is too old")
    try:
        certificate = x509.load_pem_x509_certificate(await fetch(address))
    except ValueError as error:
        raise Unverified("the certificate can't be read") from error
    key = certificate.public_key()
    valid = certificate.not_valid_before_utc <= moment <= certificate.not_valid_after_utc
    if not isinstance(key, rsa.RSAPublicKey) or not valid:
        raise Unverified("the certificate isn't valid")
    # SNS signs with SHA-1 (version 1) unless the topic asks for SHA-256 (version 2).
    version = str(message.get("SignatureVersion"))
    if version not in ("1", "2"):
        raise Unverified("an unknown signature version")
    # nosemgrep: python.cryptography.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1
    digest = hashes.SHA256() if version == "2" else hashes.SHA1()  # noqa: S303  # nosec B303
    try:
        key.verify(
            _decoded(str(message.get("Signature") or "")),
            _to_sign(message),
            padding.PKCS1v15(),
            digest,
        )
    except InvalidSignature as error:
        raise Unverified("the signature doesn't match") from error


def sns_message(body: bytes) -> dict[str, Any]:
    found = _json(body)
    if not isinstance(found, dict):
        raise Unverified("the report isn't an SNS message")
    return found


def ses_events(message: Mapping[str, Any]) -> list[DeliveryEvent]:
    """What a (verified) SNS notification says, whether SES sent it as an event of a
    configuration set (`eventType`) or as an identity's feedback (`notificationType`)."""
    try:
        report = json.loads(str(message.get("Message") or ""))
    except ValueError:
        return []  # SES's own test sentence when a destination is set up
    if not isinstance(report, dict):
        return []
    mail = report.get("mail") or {}
    tagged = (mail.get("tags") or {}).get("hirevion") or []
    headers = {
        str(h.get("name", "")).lower(): str(h.get("value", "")) for h in mail.get("headers") or []
    }
    about: dict[str, Any] = {
        "reference": str(tagged[0]) if tagged else headers.get("x-hirevion-delivery"),
        "provider_id": mail.get("messageId"),
    }

    def each(part: str, people: str) -> Iterator[tuple[str | None, dict[str, Any]]]:
        for person in (report.get(part) or {}).get(people) or []:
            entry = person if isinstance(person, dict) else {"emailAddress": person}
            said = " ".join(
                str(entry[name]) for name in ("status", "diagnosticCode") if entry.get(name)
            )
            yield entry.get("emailAddress"), {"detail": said or None}

    match report.get("eventType") or report.get("notificationType"):
        case "Delivery":
            return [
                DeliveryEvent("delivered", recipient=to, **about, **more)
                for to, more in each("delivery", "recipients")
            ]
        case "Bounce":
            bounce = report.get("bounce") or {}
            if bounce.get("bounceSubType") == "UnsubscribedRecipient":
                kind: Any = "unsubscribed"
            else:
                kind = "bounced"
            return [
                DeliveryEvent(
                    kind,
                    recipient=to,
                    permanent=bounce.get("bounceType") == "Permanent",
                    **about,
                    **more,
                )
                for to, more in each("bounce", "bouncedRecipients")
            ]
        case "DeliveryDelay":
            return [
                DeliveryEvent("delayed", recipient=to, **about, **more)
                for to, more in each("deliveryDelay", "delayedRecipients")
            ]
        case "Complaint":
            said = (report.get("complaint") or {}).get("complaintFeedbackType")
            if said == "not-spam":
                return []
            return [
                DeliveryEvent("complaint", recipient=to, detail=said, **about)
                for to, _ in each("complaint", "complainedRecipients")
            ]
    return []


# Bounce messages (RFC 3464)

SIGNATURE_HEADER = "x-hirevion-signature"


def verify_posted(secret: str, body: bytes, signature: str) -> None:
    """A posted bounce message carries the hex HMAC-SHA256 of its bytes."""
    wanted = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(wanted.encode(), signature.strip().lower().encode()):
        raise Unverified("the signature doesn't match")


def _address(value: Any) -> str | None:
    """`rfc822; someone@example.com` as the address alone."""
    text = str(value or "")
    found = text.split(";", 1)[-1].strip().strip("<>")
    return found if "@" in found else None


def _original(report: Message) -> str | None:
    """Our reference, from the headers of our own email that the bounce gives back."""
    for part in report.walk():
        kind = part.get_content_type()
        if kind == "message/rfc822":
            inner = part.get_payload()
            own = inner[0] if isinstance(inner, list) and inner else None
        elif kind in ("text/rfc822-headers", "message/rfc822-headers"):
            raw = part.get_payload(decode=True)
            own = message_from_bytes(raw, policy=compat32) if isinstance(raw, bytes) else None
        else:
            continue
        if isinstance(own, Message):
            said = own.get("X-Hirevion-Delivery") or own.get("Message-ID")
            if said:
                return str(said)
    # Some servers give nothing back; the bounce then answers our Message-ID.
    said = report.get("In-Reply-To") or report.get("References")
    return str(said) if said else None


def bounce_events(raw: bytes) -> list[DeliveryEvent]:
    """What a bounce message reports, one event for each recipient in it; empty for anything
    else that arrives (an out-of-office answer, a person's reply, spam)."""
    if len(raw) > MAX_BYTES:
        return []
    report = message_from_bytes(raw, policy=compat32)
    events: list[DeliveryEvent] = []
    status = next(
        (p for p in report.walk() if p.get_content_type() == "message/delivery-status"), None
    )
    if status is None:
        return []
    about = _original(report)
    groups = status.get_payload()
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, Message):
            continue
        recipient = _address(group.get("Final-Recipient") or group.get("Original-Recipient"))
        if recipient is None:
            continue  # the first group is about the message, not a person
        code = str(group.get("Status") or "").strip().split(" ")[0]
        said = " ".join(
            x for x in (code, str(group.get("Diagnostic-Code") or "").split(";", 1)[-1]) if x
        )
        match str(group.get("Action") or "").strip().lower():
            case "failed":
                lasting = nobody_there(code or said)
                events.append(
                    DeliveryEvent(
                        "bounced", about, recipient=recipient, permanent=lasting, detail=said
                    )
                )
            case "delayed":
                events.append(DeliveryEvent("delayed", about, recipient=recipient, detail=said))
            case "delivered" | "relayed" | "expanded":
                events.append(DeliveryEvent("delivered", about, recipient=recipient))
    return events
