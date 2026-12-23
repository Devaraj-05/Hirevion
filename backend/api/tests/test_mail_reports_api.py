"""Reports about emails over HTTP (ADR-0121): a provider's are believed for their signature alone,
and the endpoints aren't there at all until somebody sets them up."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.messages.reports import AwsPages
from hirevion_core.mail import events
from hirevion_core.mail.deliveries import reference
from hirevion_core.mail.settings import load_mail_settings

pytestmark = pytest.mark.db

TOPIC = "arn:aws:sns:us-east-1:123456789012:hirevion-mail"
CERTIFICATE_AT = "https://sns.us-east-1.amazonaws.com/SimpleNotificationService-0123.pem"
CONFIRM_AT = "https://sns.us-east-1.amazonaws.com/?Action=ConfirmSubscription&Token=x"
Setup = Callable[..., AsyncClient]


@pytest.fixture
async def email(
    make_organization: Any, make_hiring: Any, signed_in: Any, admin_engine: AsyncEngine
) -> tuple[AsyncClient, str, str, str]:
    """A message to a candidate: who sent it, its reference, its address and its batch."""
    scene = await make_hiring(await make_organization("Acme"))
    recruiter = await signed_in(scene.organization_id, scene.recruiter_id)
    answer = await recruiter.post(
        "/api/v1/messages",
        json={
            "application_ids": [str(scene.application_id)],
            "subject": "Hello",
            "body": "Hello {{name}}",
        },
    )
    assert answer.status_code == 201, answer.text
    async with admin_engine.connect() as conn:
        delivery, address = (
            await conn.execute(
                text("SELECT id, address FROM mail_deliveries WHERE organization_id = :o"),
                {"o": scene.organization_id},
            )
        ).one()
    return recruiter, reference(scene.organization_id, delivery), address, answer.json()["id"]


@pytest.fixture
def provider(api: FastAPI, client_for: Any) -> Setup:
    def make(**settings: Any) -> AsyncClient:
        api.state.mail = load_mail_settings().model_copy(update=settings)
        client: AsyncClient = client_for(api)
        return client

    return make


async def state(recruiter: AsyncClient, batch: str) -> str:
    [item] = (await recruiter.get(f"/api/v1/messages/{batch}")).json()["items"]
    return str(item["status"])


async def test_nothing_is_taken_from_a_provider_nobody_set_up(provider: Setup) -> None:
    client = provider(mail_events="none", mail_events_secret=SecretStr(""))
    for path in ("sendgrid", "ses", "bounce-message"):
        answer = await client.post(f"/api/v1/mail/events/{path}", content=b"[]")
        assert answer.status_code == 404


async def test_sendgrid_s_signed_report_changes_the_email_and_an_unsigned_one_doesn_t(
    provider: Setup, email: Any
) -> None:
    recruiter, ours, address, batch = email
    key = ec.generate_private_key(ec.SECP256R1())
    public = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    ).decode()
    client = provider(mail_events="sendgrid", sendgrid_webhook_key=public)
    report = {
        "email": address,
        "hirevion": ours,
        "event": "bounce",
        "type": "bounce",
        "status": "5.1.1",
        "reason": "550 5.1.1 The email account does not exist",
    }
    body = json.dumps([{"event": "processed"}, report]).encode()
    stamp = str(int(datetime.now(UTC).timestamp()))
    signature = base64.b64encode(
        key.sign(stamp.encode() + body, ec.ECDSA(hashes.SHA256()))
    ).decode()
    headers = {events.SENDGRID_SIGNATURE: signature, events.SENDGRID_TIMESTAMP: stamp}
    path = "/api/v1/mail/events/sendgrid"
    for wrong_body, wrong in (
        (body, {}),
        (body.replace(b"bounce", b"jounce"), headers),
        (body, {**headers, events.SENDGRID_TIMESTAMP: "1"}),
    ):
        answer = await client.post(path, content=wrong_body, headers=wrong)
        assert (answer.status_code, answer.json()["code"]) == (401, "report-refused")
    assert await state(recruiter, batch) == "waiting"
    # SendGrid may send the same report again.
    for _ in range(2):
        assert (await client.post(path, content=body, headers=headers)).status_code == 204
    assert await state(recruiter, batch) == "bounced"
    huge = await client.post(path, content=b" " * (events.MAX_BYTES + 1), headers=headers)
    assert huge.status_code == 413


async def test_amazon_s_topic_is_confirmed_and_its_reports_are_applied(
    provider: Setup, api: FastAPI, email: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    recruiter, ours, address, batch = email
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sns.amazonaws.com")])
    pem = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
    )
    asked: list[str] = []

    async def amazon(self: AwsPages, url: str) -> bytes:
        asked.append(url)
        return pem if url == CERTIFICATE_AT else b"<ConfirmSubscriptionResponse/>"

    def message(kind: str, said: str, order: list[str], **more: str) -> bytes:
        fields = {
            "Type": kind,
            "MessageId": "4d4dc071-ddbf-465d-bba8-08f81c89da64",
            "TopicArn": TOPIC,
            "Message": said,
            "Timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            "SignatureVersion": "2",
            "SigningCertURL": CERTIFICATE_AT,
            **more,
        }
        signed = "".join(f"{part}\n{fields[part]}\n" for part in order).encode()
        signature = key.sign(signed, padding.PKCS1v15(), hashes.SHA256())
        return json.dumps({**fields, "Signature": base64.b64encode(signature).decode()}).encode()

    client = provider(mail_events="ses", ses_topic_arn=TOPIC)
    path = "/api/v1/mail/events/ses"
    confirm_order = ["Message", "MessageId", "SubscribeURL", "Timestamp", "Token", "TopicArn"]
    confirm = message(
        "SubscriptionConfirmation",
        "You have chosen to subscribe",
        [*confirm_order, "Type"],
        SubscribeURL=CONFIRM_AT,
        Token="x",
    )
    # The real fetcher never goes anywhere but Amazon.
    pages = AwsPages()
    for elsewhere in ("https://evil.test/x.pem", "http://169.254.169.254/latest", "file:///etc"):
        with pytest.raises(events.Unverified):
            await pages.confirm(elsewhere)
    monkeypatch.setattr(AwsPages, "_get", amazon)
    assert (await client.post(path, content=confirm)).status_code == 204
    assert asked == [CERTIFICATE_AT, CONFIRM_AT]

    report = {
        "eventType": "Delivery",
        "mail": {"messageId": "0100-x", "tags": {"hirevion": [ours]}},
        "delivery": {"recipients": [address], "smtpResponse": "250 2.6.0 Message received"},
    }
    order = ["Message", "MessageId", "Timestamp", "TopicArn", "Type"]
    notice = message("Notification", json.dumps(report), order)
    forged = await client.post(path, content=notice.replace(b"Delivery", b"Bouncing"))
    assert (forged.status_code, forged.json()["code"]) == (401, "report-refused")
    assert (await client.post(path, content=b"not json")).status_code == 401
    assert await state(recruiter, batch) == "waiting"
    assert (await client.post(path, content=notice)).status_code == 204
    assert await state(recruiter, batch) == "delivered"
    assert asked.count(CERTIFICATE_AT) == 1  # kept, not fetched for every report


async def test_a_mail_server_may_post_what_it_returned(provider: Setup, email: Any) -> None:
    recruiter, ours, address, batch = email
    client = provider(mail_events_secret=SecretStr("shared-with-the-mail-server"))
    returned = (
        'Content-Type: multipart/report; report-type=delivery-status; boundary="b"\n\n'
        "--b\nContent-Type: message/delivery-status\n\nReporting-MTA: dns; mx.test\n\n"
        f"Final-Recipient: rfc822; {address}\nAction: failed\nStatus: 5.1.1\n\n"
        f"--b\nContent-Type: text/rfc822-headers\n\nX-Hirevion-Delivery: {ours}\n\n--b--\n"
    ).encode()
    path = "/api/v1/mail/events/bounce-message"
    signature = hmac.new(b"shared-with-the-mail-server", returned, hashlib.sha256).hexdigest()
    for wrong in ("", "0" * 64):
        answer = await client.post(path, content=returned, headers={events.SIGNATURE_HEADER: wrong})
        assert answer.status_code == 401
    answer = await client.post(path, content=returned, headers={events.SIGNATURE_HEADER: signature})
    assert answer.status_code == 204
    assert await state(recruiter, batch) == "bounced"
