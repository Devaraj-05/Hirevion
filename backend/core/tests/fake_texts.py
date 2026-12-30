"""Stand-ins for Twilio, MSG91 and Meta's WhatsApp Cloud API: they answer as the providers'
documentation says, refuse what it says they refuse, and sign their reports the same way. Its
addresses are at the top of `hirevion_core.texts.providers`."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlencode

import httpx

ACCOUNT, TOKEN = "AC" + "a1" * 16, "twilio-test-token"
MSG91_KEY, MSG91_SECRET = "msg91-test-key", "msg91-report-secret"
PHONE_ID, META_TOKEN = "106540352242922", "meta-test-token"
APP_SECRET, VERIFY = "meta-app-secret", "meta-verify-token"
KEYS = {
    "twilio_auth_token": TOKEN,
    "msg91_auth_key": MSG91_KEY,
    "msg91_report_secret": MSG91_SECRET,
    "meta_access_token": META_TOKEN,
    "meta_app_secret": APP_SECRET,
    "meta_verify_token": VERIFY,
}


class FakeTexts:
    """All three. `sent` is what they accepted; `says` answers the next request instead."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.says: Callable[[httpx.Request], httpx.Response] | None = None
        self.opted_out: set[str] = set()

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if self.says is not None:
            says, self.says = self.says, None
            return says(request)
        assert request.method == "POST" and request.url.scheme == "https"
        match request.url.host:
            case "api.twilio.com":
                return self._twilio(request)
            case "control.msg91.com":
                return self._msg91(request)
            case "graph.facebook.com":
                return self._meta(request)
        raise AssertionError(f"An unknown provider was called: {request.url}")

    def _twilio(self, request: httpx.Request) -> httpx.Response:
        signed_in = "Basic " + base64.b64encode(f"{ACCOUNT}:{TOKEN}".encode()).decode()
        assert request.url.path == f"/2010-04-01/Accounts/{ACCOUNT}/Messages.json"
        if request.headers.get("authorization") != signed_in:
            return httpx.Response(401, json={"code": 20003, "message": "Authenticate"})
        form = {name: values[0] for name, values in parse_qs(request.content.decode()).items()}
        assert "To" in form and ("From" in form or "MessagingServiceSid" in form)
        assert "Body" in form or "ContentSid" in form
        if form["To"] in self.opted_out:
            said = {"code": 21610, "message": "Attempt to send to unsubscribed recipient"}
            return httpx.Response(400, json=said)
        sid = f"SM{len(self.sent):032x}"
        self.sent.append({"provider": "twilio", "id": sid, **form})
        return httpx.Response(
            201, json={"sid": sid, "status": "queued", "num_segments": "0", "price": None}
        )

    def _msg91(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v5/flow/"
        if request.headers.get("authkey") != MSG91_KEY:
            return httpx.Response(401, json={"message": "Unauthorized", "type": "error"})
        said = json.loads(request.content)
        if not said.get("flow_id"):
            return httpx.Response(200, json={"message": "flow id missing", "type": "error"})
        [recipient] = said["recipients"]
        assert not recipient["mobiles"].startswith("+")
        request_id = f"3763646c30{len(self.sent):014x}"
        self.sent.append({"provider": "msg91", "id": request_id, **said, **recipient})
        return httpx.Response(200, json={"message": request_id, "type": "success"})

    def _meta(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith(f"/{PHONE_ID}/messages")
        if request.headers.get("authorization") != f"Bearer {META_TOKEN}":
            error = {"message": "Invalid OAuth access token", "type": "OAuthException", "code": 190}
            return httpx.Response(401, json={"error": error})
        said = json.loads(request.content)
        assert said["messaging_product"] == "whatsapp"
        wamid = f"wamid.{len(self.sent)}"
        self.sent.append({"provider": "meta", "id": wamid, **said})
        return httpx.Response(
            200,
            json={
                "messaging_product": "whatsapp",
                "contacts": [{"input": said["to"], "wa_id": said["to"].removeprefix("+")}],
                "messages": [{"id": wamid}],
            },
        )


def twilio_report(address: str, **fields: str) -> tuple[bytes, dict[str, str]]:
    signed = address + "".join(name + value for name, value in sorted(fields.items()))
    signature = base64.b64encode(hmac.digest(TOKEN.encode(), signed.encode(), hashlib.sha1))
    return urlencode(fields).encode(), {"x-twilio-signature": signature.decode()}


def meta_report(value: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [{"id": "1", "changes": [{"field": "messages", "value": value}]}],
        }
    ).encode()
    signature = hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return body, {"x-hub-signature-256": f"sha256={signature}"}


def msg91_report(*reports: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    return json.dumps(list(reports)).encode(), {"x-hirevion-secret": MSG91_SECRET}
