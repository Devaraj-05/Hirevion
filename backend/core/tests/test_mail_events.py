"""Reports about emails (ADR-0121): the signatures each provider documents, and what each says."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID

from hirevion_core.mail import events
from hirevion_core.mail.deliveries import nobody_there, parse_reference, reference
from hirevion_core.mail.smtp import provider_id

ORG, DELIVERY = UUID(int=0xA1), UUID(int=0xB2)
REFERENCE = reference(ORG, DELIVERY)


# SendGrid: the example in their own library (sendgrid-python, test_eventwebhook.py)

SENDGRID_KEY = (
    "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE83T4O/n84iotIvIW4mdBgQ/7dAfSmpqIM8kF9mN1flpVKS3GRqe62gw+"
    "2fNNRaINXvVpiglSI8eNEc6wEA3F+g=="
)
SENDGRID_SIGNATURE = (
    "MEUCIGHQVtGj+Y3LkG9fLcxf3qfI10QysgDWmMOVmxG0u6ZUAiEAyBiXDWzM+uOe5W0J"
    "uG+luQAbPIqHh89M15TluLtEZtM="
)
SENDGRID_TIMESTAMP = "1600112502"
SENDGRID_BODY = (
    json.dumps(
        [
            {
                "email": "hello@world.com",
                "event": "dropped",
                "reason": "Bounced Address",
                "sg_event_id": "ZHJvcC0xMDk5NDkxOS1MUnpYbF9OSFN0T0doUTRrb2ZTbV9BLTA",
                "sg_message_id": "LRzXl_NHStOGhQ4kofSm_A.filterdrecv-p3mdw1-756b745b58-kmzbl-18-"
                "5F5FC76C-9.0",
                "smtp-id": "<LRzXl_NHStOGhQ4kofSm_A@ismtpd0039p1iad1.sendgrid.net>",
                "timestamp": 1600112492,
            }
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    + "\r\n"
).encode()
THEN = datetime.fromtimestamp(1600112502, UTC)


def _sendgrid(body: bytes = SENDGRID_BODY, **headers: str) -> Any:
    sent = {
        events.SENDGRID_SIGNATURE: SENDGRID_SIGNATURE,
        events.SENDGRID_TIMESTAMP: SENDGRID_TIMESTAMP,
        **headers,
    }
    return events.sendgrid_events(SENDGRID_KEY, body, sent, now=THEN)


def test_sendgrid_s_own_example_is_accepted() -> None:
    [event] = _sendgrid()
    assert (event.kind, event.permanent, event.recipient) == ("bounced", True, "hello@world.com")


def test_a_changed_or_replayed_sendgrid_report_is_refused() -> None:
    with pytest.raises(events.Unverified):
        _sendgrid(SENDGRID_BODY.replace(b"hello@", b"other@"))
    with pytest.raises(events.Unverified):
        _sendgrid(**{events.SENDGRID_TIMESTAMP: "1600112503"})
    with pytest.raises(events.Unverified):
        _sendgrid(**{events.SENDGRID_SIGNATURE: ""})
    with pytest.raises(events.Unverified, match="old"):
        events.sendgrid_events(
            SENDGRID_KEY,
            SENDGRID_BODY,
            {
                events.SENDGRID_SIGNATURE: SENDGRID_SIGNATURE,
                events.SENDGRID_TIMESTAMP: SENDGRID_TIMESTAMP,
            },
            now=THEN + timedelta(hours=26),
        )


@pytest.mark.parametrize(
    ("said", "kind", "permanent"),
    [
        ({"event": "delivered"}, "delivered", False),
        ({"event": "bounce", "type": "bounce"}, "bounced", True),
        ({"event": "bounce", "type": "blocked"}, "bounced", False),
        ({"event": "deferred", "response": "451 later"}, "delayed", False),
        ({"event": "dropped", "reason": "Spam Reporting Address"}, "complaint", False),
        ({"event": "dropped", "reason": "Unsubscribed Address"}, "unsubscribed", False),
        ({"event": "spamreport"}, "complaint", False),
        ({"event": "group_unsubscribe"}, "unsubscribed", False),
        ({"event": "open"}, None, False),
    ],
)
def test_what_each_sendgrid_event_means(
    said: dict[str, str], kind: str | None, permanent: bool
) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    public = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    ).decode()
    now = datetime.now(UTC)
    stamp = str(int(now.timestamp()))
    body = json.dumps([{"email": "a@x.test", "hirevion": REFERENCE, **said}]).encode()
    signature = base64.b64encode(
        key.sign(stamp.encode() + body, ec.ECDSA(hashes.SHA256()))
    ).decode()
    found = events.sendgrid_events(
        public,
        body,
        {events.SENDGRID_SIGNATURE: signature, events.SENDGRID_TIMESTAMP: stamp},
        now=now,
    )
    if kind is None:
        assert found == []
        return
    assert [(e.kind, e.permanent, e.recipient) for e in found] == [(kind, permanent, "a@x.test")]
    assert parse_reference(found[0].reference) == (ORG, DELIVERY)


# Amazon SNS and SES, with the messages from their documentation

TOPIC = "arn:aws:sns:us-east-1:123456789012:hirevion-mail"
CERTIFICATE_AT = "https://sns.us-east-1.amazonaws.com/SimpleNotificationService-0123.pem"
NOW = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)


class Amazon:
    """Signs as SNS does: the certificate it points to, and the text its documentation gives."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(1)
            .not_valid_before(NOW - timedelta(days=1))
            .not_valid_after(NOW + timedelta(days=30))
            .sign(self.key, hashes.SHA256())
        )
        self.pem = certificate.public_bytes(serialization.Encoding.PEM)
        self.asked: list[str] = []

    async def fetch(self, url: str) -> bytes:
        self.asked.append(url)
        return self.pem

    def notification(self, report: dict[str, Any] | str, **changes: Any) -> dict[str, Any]:
        message: dict[str, Any] = {
            "Type": "Notification",
            "MessageId": "4d4dc071-ddbf-465d-bba8-08f81c89da64",
            "TopicArn": TOPIC,
            "Subject": "Amazon SES Email Event Notification",
            "Message": report if isinstance(report, str) else json.dumps(report),
            "Timestamp": "2026-12-23T07:59:58.321Z",
            "SignatureVersion": "1",
            "SigningCertURL": CERTIFICATE_AT,
            **changes,
        }
        order = ["Message", "MessageId", "Subject", "Timestamp", "TopicArn", "Type"]
        text = "".join(f"{n}\n{message[n]}\n" for n in order if message.get(n) is not None)
        digest = hashes.SHA256() if message["SignatureVersion"] == "2" else hashes.SHA1()  # noqa: S303
        signed = self.key.sign(text.encode(), padding.PKCS1v15(), digest)
        return {**message, "Signature": base64.b64encode(signed).decode()}


def _verify(amazon: Amazon, message: dict[str, Any]) -> None:
    asyncio.run(events.verify_sns(message, TOPIC, amazon.fetch, now=NOW))


def test_an_sns_message_is_accepted_in_both_signature_versions() -> None:
    amazon = Amazon()
    _verify(amazon, amazon.notification({"a": 1}))
    _verify(amazon, amazon.notification({"a": 1}, SignatureVersion="2", Subject=None))
    assert amazon.asked == [CERTIFICATE_AT] * 2


@pytest.mark.parametrize(
    "changes",
    [
        {"Message": "{}"},
        {"TopicArn": "arn:aws:sns:us-east-1:999999999999:other"},
        {"SigningCertURL": "https://sns.us-east-1.amazonaws.com.evil.test/x.pem"},
        {"SigningCertURL": "http://sns.us-east-1.amazonaws.com/x.pem"},
        {"SigningCertURL": "https://me@sns.us-east-1.amazonaws.com/x.pem"},
        {"SigningCertURL": "https://sns.us-east-1.amazonaws.com:8443/x.pem"},
        {"SigningCertURL": "https://evil.test/sns.us-east-1.amazonaws.com/x.pem"},
        {"Timestamp": "2026-12-21T05:00:00.000Z"},
        {"Signature": "AAAA"},
        {"SignatureVersion": "3"},
        {"Type": "Something"},
    ],
)
def test_a_changed_or_foreign_sns_message_is_refused(changes: dict[str, str]) -> None:
    amazon = Amazon()
    message = {**amazon.notification({"a": 1}), **changes}
    with pytest.raises(events.Unverified):
        _verify(amazon, message)
    assert amazon.asked in ([], [CERTIFICATE_AT])  # nothing is ever fetched from elsewhere


SES_MAIL = {
    "timestamp": "2017-08-05T00:40:02.012Z",
    "source": "Sender Name <sender@example.com>",
    "messageId": "EXAMPLE7c191be45-e9aedb9a-02f9-4d12-a87d-dd0099a07f8a-000000",
    "destination": ["recipient@example.com"],
    "headersTruncated": False,
    "headers": [{"name": "From", "value": "Sender Name <sender@example.com>"}],
    "tags": {"ses:configuration-set": ["ConfigSet"], "hirevion": [REFERENCE]},
}


def _ses(report: dict[str, Any]) -> list[events.DeliveryEvent]:
    return events.ses_events({"Message": json.dumps({"mail": SES_MAIL, **report})})


def test_what_each_ses_event_means() -> None:
    [bounce] = _ses(
        {
            "eventType": "Bounce",
            "bounce": {
                "bounceType": "Permanent",
                "bounceSubType": "General",
                "bouncedRecipients": [
                    {
                        "emailAddress": "recipient@example.com",
                        "action": "failed",
                        "status": "5.1.1",
                        "diagnosticCode": "smtp; 550 5.1.1 user unknown",
                    }
                ],
            },
        }
    )
    assert (bounce.kind, bounce.permanent, bounce.recipient) == (
        "bounced",
        True,
        "recipient@example.com",
    )
    assert bounce.detail == "5.1.1 smtp; 550 5.1.1 user unknown"
    assert bounce.provider_id == SES_MAIL["messageId"]
    assert parse_reference(bounce.reference) == (ORG, DELIVERY)

    [full] = _ses(
        {
            "notificationType": "Bounce",
            "bounce": {
                "bounceType": "Transient",
                "bounceSubType": "MailboxFull",
                "bouncedRecipients": [{"emailAddress": "recipient@example.com"}],
            },
        }
    )
    assert (full.kind, full.permanent) == ("bounced", False)
    [delivered] = _ses(
        {"eventType": "Delivery", "delivery": {"recipients": ["recipient@example.com"]}}
    )
    assert (delivered.kind, delivered.recipient) == ("delivered", "recipient@example.com")
    [spam] = _ses(
        {
            "eventType": "Complaint",
            "complaint": {
                "complainedRecipients": [{"emailAddress": "recipient@example.com"}],
                "complaintFeedbackType": "abuse",
            },
        }
    )
    assert spam.kind == "complaint"
    [late] = _ses(
        {
            "eventType": "DeliveryDelay",
            "deliveryDelay": {
                "delayedRecipients": [
                    {"emailAddress": "recipient@example.com", "diagnosticCode": "smtp; 421 4.4.1"}
                ]
            },
        }
    )
    assert late.kind == "delayed"
    assert _ses({"eventType": "Open", "open": {}}) == []
    assert events.ses_events({"Message": "Successfully validated SNS topic"}) == []


# Bounce messages: the shape of RFC 3464's own example, giving back our headers


def _bounce(
    *,
    action: str = "failed",
    status: str = "5.1.1",
    said: str = "smtp; 550 5.1.1 <louisl@larry.slip.umd.edu>... User unknown",
    original: str = f"Message-ID: <{REFERENCE}@hirevion.example>\r\n",
    kind: str = "message/rfc822",
) -> bytes:
    return (
        "Date: Thu, 7 Jul 1994 17:16:05 -0400\r\n"
        "From: Mail Delivery Subsystem <MAILER-DAEMON@CS.UTK.EDU>\r\n"
        "To: <bounces@hirevion.example>\r\n"
        "MIME-Version: 1.0\r\n"
        "Content-Type: multipart/report; report-type=delivery-status;\r\n"
        '      boundary="RAA14128.773615765/CS.UTK.EDU"\r\n'
        "Subject: Returned mail: Cannot send message for 5 days\r\n\r\n"
        "--RAA14128.773615765/CS.UTK.EDU\r\n\r\n"
        "The original message was received at Sat, 2 Jul 1994 17:10:28 -0400\r\n\r\n"
        "--RAA14128.773615765/CS.UTK.EDU\r\n"
        "content-type: message/delivery-status\r\n\r\n"
        "Reporting-MTA: dns; cs.utk.edu\r\n\r\n"
        "Original-Recipient: rfc822;louisl@larry.slip.umd.edu\r\n"
        "Final-Recipient: rfc822;louisl@larry.slip.umd.edu\r\n"
        f"Action: {action}\r\nStatus: {status}\r\nDiagnostic-Code: {said}\r\n"
        "Last-Attempt-Date: Thu, 7 Jul 1994 17:15:49 -0400\r\n\r\n"
        "--RAA14128.773615765/CS.UTK.EDU\r\n"
        f"content-type: {kind}\r\n\r\n"
        f"From: no-reply@hirevion.example\r\n{original}Subject: Hello\r\n\r\nHello\r\n"
        "--RAA14128.773615765/CS.UTK.EDU--\r\n"
    ).encode()


@pytest.mark.parametrize("kind", ["message/rfc822", "text/rfc822-headers"])
def test_a_returned_email_says_which_one_and_for_whom(kind: str) -> None:
    [event] = events.bounce_events(_bounce(kind=kind))
    assert (event.kind, event.permanent) == ("bounced", True)
    assert event.recipient == "louisl@larry.slip.umd.edu"
    assert parse_reference(event.reference) == (ORG, DELIVERY)
    assert "User unknown" in (event.detail or "")


def test_a_full_mailbox_or_a_refused_text_doesn_t_mean_that_nobody_is_there() -> None:
    [full] = events.bounce_events(_bounce(status="5.2.2", said="smtp; 552 5.2.2 Mailbox full"))
    assert (full.kind, full.permanent) == ("bounced", False)
    [late] = events.bounce_events(_bounce(action="delayed", status="4.4.7"))
    assert late.kind == "delayed"


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"From: someone@example.test\r\nSubject: Out of office\r\n\r\nBack on Monday",
        b"Content-Type: message/delivery-status\r\n\r\n\xff\xfe\x00",
        b'Content-Type: multipart/report; boundary="x"\r\n\r\n--x\r\n',
    ],
)
def test_anything_else_in_the_mailbox_says_nothing(raw: bytes) -> None:
    assert events.bounce_events(raw) == []


def test_a_posted_bounce_needs_its_signature() -> None:
    good = hmac.new(b"secret", b"body", hashlib.sha256).hexdigest()
    events.verify_posted("secret", b"body", good.upper())
    for secret, body, signature in (
        ("secret", b"other", good),
        ("secret", b"body", ""),
        ("secret", b"body", "é"),
        ("", b"body", hmac.new(b"", b"body", hashlib.sha256).hexdigest()),
    ):
        with pytest.raises(events.Unverified):
            events.verify_posted(secret, body, signature)


@pytest.mark.parametrize(
    ("said", "nobody"),
    [
        ("550 5.1.1 The email account that you tried to reach does not exist", True),
        ("550 No such user here", True),
        ("553 sorry, no mailbox here by that name", True),
        ("550 5.1.10 RESOLVER.ADR.RecipientNotFound", True),
        ("550 5.2.1 The email account is disabled", True),
        ("554 5.7.1 Relay access denied", False),
        ("550 relay not permitted", False),
        ("550 5.7.26 This mail is unauthenticated", False),
        ("550 5.1.8 Sender address rejected: Domain not found", False),
        ("552 5.2.2 Mailbox full", False),
        ("450 4.2.1 try later", False),
    ],
)
def test_only_a_missing_person_blocks_the_address(said: str, nobody: bool) -> None:
    assert nobody_there(said) is nobody


@pytest.mark.parametrize(
    ("answer", "known"),
    [
        (
            "Ok 0100018f3a2b4c5d-1a2b3c4d-0000-4a5b-8c9d-000000000000-000000",
            "0100018f3a2b4c5d-1a2b3c4d-0000-4a5b-8c9d-000000000000-000000",
        ),
        ("2.0.0 Ok: queued as 4XbQ1s0Vz2z9sT", "4XbQ1s0Vz2z9sT"),
        ("Ok", None),
        ("Message accepted", None),
    ],
)
def test_the_server_s_own_id_for_an_email(answer: str, known: str | None) -> None:
    assert provider_id(answer) == known
