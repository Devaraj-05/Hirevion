"""How outgoing webhooks are signed (Q164; ADR-0127): the Standard Webhooks scheme, checked
against the example its libraries test themselves with, and what a receiver must refuse."""

from __future__ import annotations

import asyncio
import ssl
from datetime import UTC, datetime, timedelta

import httpcore
import httpx
import pytest

from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.webhooks import signing
from hirevion_core.webhooks.delivery import LONGEST_WAIT, Request, new_client, send

KNOWN = {
    "secret": "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw",
    "id": "msg_p5jXN8AQM9LWM0D4loKWxJek",
    "body": b'{"test": 2432232314}',
    "signature": "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
}
AT = datetime.fromtimestamp(1614265330, UTC)
BODY = b'{"type":"interview.completed"}'


def request(url: str = "https://hooks.example.test/in", **changes: object) -> Request:
    values: dict[str, object] = {
        "organization_id": uuid7(),
        "delivery_id": uuid7(),
        "url": url,
        "event_id": uuid7(),
        "body": BODY,
        "secrets": [signing.new_secret()],
        **changes,
    }
    return Request(**values)  # type: ignore[arg-type]


def test_it_signs_as_the_standards_own_example_does() -> None:
    found = signing.headers([str(KNOWN["secret"])], str(KNOWN["id"]), KNOWN["body"], now=AT)  # type: ignore[arg-type]
    assert found == {
        "webhook-id": KNOWN["id"],
        "webhook-timestamp": "1614265330",
        "webhook-signature": KNOWN["signature"],
    }


def test_a_receiver_accepts_ours_and_refuses_everything_else() -> None:
    secret, other = signing.new_secret(), signing.new_secret()
    assert secret.startswith("whsec_") and secret != other
    sent = signing.headers([secret], "evt", BODY, now=AT)
    assert signing.verify(secret, sent, BODY, now=AT + timedelta(minutes=4))
    assert not signing.verify(other, sent, BODY, now=AT)
    assert not signing.verify(secret, sent, BODY + b" ", now=AT)
    assert not signing.verify(secret, {**sent, "webhook-id": "another"}, BODY, now=AT)
    # Recorded and sent again later, with its own time or a newer one that wasn't signed.
    later = AT + timedelta(minutes=6)
    assert not signing.verify(secret, sent, BODY, now=later)
    fresh = {**sent, "webhook-timestamp": str(int(later.timestamp()))}
    assert not signing.verify(secret, fresh, BODY, now=later)
    assert not signing.verify(secret, {}, BODY, now=AT)


def test_two_secrets_sign_while_one_replaces_the_other() -> None:
    old, new = signing.new_secret(), signing.new_secret()
    sent = signing.headers([new, old], "evt", BODY, now=AT)
    assert signing.verify(old, sent, BODY, now=AT) and signing.verify(new, sent, BODY, now=AT)


@pytest.mark.parametrize(
    ("status", "headers", "problem", "wait"),
    [
        (200, {}, None, None),
        (204, {}, None, None),
        (302, {"location": "http://169.254.169.254/"}, "redirect", None),
        (404, {"retry-after": "10"}, "refused", None),
        (410, {}, "gone", None),
        (429, {"retry-after": "7200"}, "refused", timedelta(hours=2)),
        (503, {"retry-after": "9" * 40}, "refused", LONGEST_WAIT),
        (503, {"retry-after": "Thu, 25 Feb 2021 16:02:10 GMT"}, "refused", timedelta(hours=1)),
        (503, {"retry-after": "soon"}, "refused", None),
    ],
)
async def test_what_each_answer_means(
    status: int, headers: dict[str, str], problem: str | None, wait: timedelta | None
) -> None:
    asked: list[httpx.Request] = []

    def answer(incoming: httpx.Request) -> httpx.Response:
        asked.append(incoming)
        return httpx.Response(status, headers=headers, text="x" * 1000)

    async with new_client(IntegrationSettings(), httpx.MockTransport(answer)) as client:
        found = await send(client, request(), now=AT)
    assert (found.problem, found.status, found.wait) == (problem, status, wait)
    assert len(asked) == 1, "a redirect is never followed"
    assert asked[0].headers["content-type"] == "application/json"
    assert asked[0].headers["user-agent"].startswith("Hirevion-Webhooks/")


@pytest.mark.parametrize(
    ("error", "problem"),
    [
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectError("refused"), "connection"),
        (httpx.RemoteProtocolError("nonsense"), "connection"),
    ],
)
async def test_what_goes_wrong_on_the_way_is_named(error: Exception, problem: str) -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        raise error

    async with new_client(IntegrationSettings(), httpx.MockTransport(fail)) as client:
        assert (await send(client, request(), now=AT)).problem == problem


async def test_a_certificate_that_isnt_right_is_named() -> None:
    def fail(_: httpx.Request) -> httpx.Response:
        try:
            try:
                raise ssl.SSLCertVerificationError("self-signed certificate")
            except ssl.SSLError as error:
                raise httpcore.ConnectError(str(error)) from error
        except httpcore.ConnectError as error:
            raise httpx.ConnectError(str(error)) from error

    async with new_client(IntegrationSettings(), httpx.MockTransport(fail)) as client:
        assert (await send(client, request(), now=AT)).problem == "certificate"


async def test_it_never_connects_to_our_own_network() -> None:
    """With the client that is really used: the address was fine when it was saved and points
    inside now."""
    reached: list[bool] = []

    async def inside(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        reached.append(True)
        writer.close()

    server = await asyncio.start_server(inside, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server, new_client(IntegrationSettings(integrations_allow_private=False)) as client:
        for host in ("127.0.0.1", "localhost"):
            found = await send(client, request(f"https://{host}:{port}/"), now=AT)
            assert found.problem == "address" and found.status is None
    assert not reached


async def test_nothing_is_sent_that_cant_be_signed() -> None:
    async with new_client(
        IntegrationSettings(), httpx.MockTransport(lambda _: httpx.Response(200))
    ) as client:
        assert (await send(client, request(secrets=[]), now=AT)).problem == "secret"
