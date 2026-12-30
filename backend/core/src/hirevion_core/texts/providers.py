"""Sending through Twilio (SMS and WhatsApp), MSG91 (SMS in India) and Meta's WhatsApp Cloud API,
and reading what they report. Each is a few HTTPS requests; their documentation, read on
2026-12-23:

- Twilio: https://www.twilio.com/docs/messaging/api/message-resource and, for the signature,
  https://www.twilio.com/docs/usage/webhooks/webhooks-security
- MSG91: https://control.msg91.com/apidoc/textsms/send-sms-flow.php and, for its reports,
  https://msg91.com/help/webhook-new/how-to-receive-sms-delivery-reports-via-webhook-new
- Meta: https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages
  and .../webhooks/create-webhook-endpoint

No text is sent twice: only a request that surely wasn't accepted is tried again."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol
from urllib.parse import parse_qsl

import httpx

from hirevion_core.texts.wording import Channel

SECONDS = 15.0
META_VERSION = "v27.0"
Outcome = Literal["sent", "delivered", "read", "failed"]


class Refused(Exception):
    """The provider said no, and will say it again."""

    def __init__(self, reason: str, detail: str = "", *, opted_out: bool = False) -> None:
        super().__init__(reason)
        self.reason, self.detail, self.opted_out = reason, detail[:300], opted_out


class TryLater(Exception):
    """It surely wasn't accepted: too many at once, or the provider can't be reached."""


class Uncertain(Exception):
    """It may have been accepted. It isn't sent again: a second text is worse than none."""


class Unverified(Exception):
    """A report that doesn't prove who sent it."""


@dataclass(frozen=True, slots=True)
class Outgoing:
    channel: Channel
    number: str
    body: str
    values: tuple[str, ...]
    """What goes into the approved template, in its order."""
    template: str | None
    """MSG91's template id, Twilio's ContentSid or Meta's template name; None: free words."""
    language: str
    callback: str
    is_code: bool = False


@dataclass(frozen=True, slots=True)
class Accepted:
    provider_id: str
    segments: int | None = None
    cost: Decimal | None = None
    currency: str | None = None


@dataclass(frozen=True, slots=True)
class Report:
    """What became of a text."""

    provider_id: str
    outcome: Outcome
    detail: str | None = None
    opted_out: bool = False


@dataclass(frozen=True, slots=True)
class Heard:
    """Something a candidate wrote back. Only "stop" is acted on, and nothing of it is kept."""

    channel: Channel
    number: str
    words: str


class Provider(Protocol):
    async def send(self, client: httpx.AsyncClient, text: Outgoing) -> Accepted: ...

    def read(self, url: str, body: bytes, headers: Mapping[str, str]) -> list[Report | Heard]:
        """Checks who sent it (`Unverified`), then what it says."""
        ...


async def _post(client: httpx.AsyncClient, url: str, **more: Any) -> httpx.Response:
    try:
        response = await client.post(url, **more)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
        raise TryLater(type(error).__name__) from error
    except httpx.HTTPError as error:
        raise Uncertain(type(error).__name__) from error
    if response.status_code in (429, 503):
        raise TryLater(str(response.status_code))
    if response.status_code >= 500:
        raise Uncertain(str(response.status_code))
    return response


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        found = response.json()
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _decimal(value: object) -> Decimal | None:
    try:
        return abs(Decimal(str(value))) if value not in (None, "") else None
    except InvalidOperation:
        return None


def _objects(value: object) -> list[dict[str, Any]]:
    return [one for one in value if isinstance(one, dict)] if isinstance(value, list) else []


# Twilio

_TWILIO: dict[str, Outcome] = {
    "sent": "sent",
    "delivered": "delivered",
    "read": "read",
    "failed": "failed",
    "undelivered": "failed",
    "canceled": "failed",
}
_TWILIO_OPTED_OUT = "21610"


@dataclass(frozen=True, slots=True)
class Twilio:
    account_sid: str
    auth_token: str
    sms_from: str
    whatsapp_from: str

    async def send(self, client: httpx.AsyncClient, text: Outgoing) -> Accepted:
        whatsapp = text.channel == "whatsapp"
        form = {
            "To": f"whatsapp:{text.number}" if whatsapp else text.number,
            "StatusCallback": text.callback,
        }
        sender = f"whatsapp:{self.whatsapp_from}" if whatsapp else self.sms_from
        form["MessagingServiceSid" if sender.startswith("MG") else "From"] = sender
        if whatsapp and text.template:
            form["ContentSid"] = text.template
            form["ContentVariables"] = json.dumps(
                {str(place): value for place, value in enumerate(text.values, 1)}
            )
        else:
            form["Body"] = text.body
        response = await _post(
            client,
            f"https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/Messages.json",
            data=form,
            auth=(self.account_sid, self.auth_token),
        )
        said = _json(response)
        if response.status_code >= 400:
            code = str(said.get("code", response.status_code))
            raise Refused(
                "credentials" if response.status_code in (401, 403) else "refused",
                f"{code}: {said.get('message', '')}",
                opted_out=code == _TWILIO_OPTED_OUT,
            )
        if not said.get("sid"):
            raise Uncertain("no sid")
        segments = str(said.get("num_segments") or "")
        return Accepted(
            str(said["sid"]),
            int(segments) if segments.isdigit() and int(segments) > 0 else None,
            _decimal(said.get("price")),
            said.get("price_unit") if said.get("price") else None,
        )

    def read(self, url: str, body: bytes, headers: Mapping[str, str]) -> list[Report | Heard]:
        fields = parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)
        signed = url + "".join(name + value for name, value in sorted(set(fields)))
        expected = base64.b64encode(
            hmac.digest(self.auth_token.encode(), signed.encode(), hashlib.sha1)
        )
        given = headers.get("x-twilio-signature", "").encode("latin-1", "replace")
        if not hmac.compare_digest(expected, given):
            raise Unverified("the signature doesn't match")
        said = dict(fields)
        status = said.get("MessageStatus") or said.get("SmsStatus") or ""
        if "Body" in said and status in ("received", "receiving", ""):
            sender = said.get("From", "")
            words = "STOP" if said.get("OptOutType") == "STOP" else said["Body"]
            if sender.startswith("whatsapp:"):
                return [Heard("whatsapp", sender.removeprefix("whatsapp:"), words)]
            return [Heard("sms", sender, words)]
        outcome = _TWILIO.get(status)
        if outcome is None or not said.get("MessageSid"):
            return []
        code = said.get("ErrorCode") or None
        return [
            Report(
                said["MessageSid"],
                outcome,
                f"Twilio {code}" if code and outcome == "failed" else None,
                code == _TWILIO_OPTED_OUT,
            )
        ]


# MSG91

MSG91_HEADER = "x-hirevion-secret"
"""MSG91 signs nothing, but sends a header of our choice along."""
_MSG91: dict[str, tuple[Outcome, str | None]] = {
    "0": ("sent", None),
    "1": ("delivered", None),
    "2": ("failed", None),
    "9": ("failed", "the number is on the do-not-disturb list"),
    "16": ("failed", "rejected"),
    "25": ("failed", "rejected"),
    "17": ("failed", "the number is blocked"),
    "20": ("failed", "the country is blocked"),
}


@dataclass(frozen=True, slots=True)
class Msg91:
    auth_key: str
    sender: str
    report_secret: str

    async def send(self, client: httpx.AsyncClient, text: Outgoing) -> Accepted:
        if text.channel != "sms" or not text.template:
            raise Refused("template_missing")
        response = await _post(
            client,
            "https://control.msg91.com/api/v5/flow/",
            headers={"authkey": self.auth_key},
            json={
                "flow_id": text.template,
                "sender": self.sender,
                "recipients": [
                    {
                        "mobiles": text.number.removeprefix("+"),
                        **{f"VAR{place}": value for place, value in enumerate(text.values, 1)},
                    }
                ],
            },
        )
        said = _json(response)
        if response.status_code >= 400 or said.get("type") != "success":
            wrong_key = response.status_code in (401, 403)
            raise Refused("credentials" if wrong_key else "refused", str(said.get("message", "")))
        if not said.get("message"):
            raise Uncertain("no request id")
        return Accepted(str(said["message"]))

    def read(self, url: str, body: bytes, headers: Mapping[str, str]) -> list[Report | Heard]:
        given = headers.get(MSG91_HEADER, "")
        if not self.report_secret or not hmac.compare_digest(
            self.report_secret.encode(), given.encode("utf-8", "replace")
        ):
            raise Unverified("the secret doesn't match")
        said = _loaded(body)
        found: list[Report | Heard] = []
        for one in _objects(said if isinstance(said, list) else [said]):
            outcome, why = _MSG91.get(str(one.get("status", "")), (None, None))
            if outcome is None or not one.get("requestId"):
                continue
            detail = str(one.get("failureReason") or why or "") or None
            found.append(
                Report(str(one["requestId"]), outcome, detail if outcome == "failed" else None)
            )
        return found


def _loaded(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError as error:
        raise Unverified("not JSON") from error


# Meta

_META: dict[str, Outcome] = {
    "sent": "sent",
    "delivered": "delivered",
    "read": "read",
    "played": "read",
    "failed": "failed",
}


@dataclass(frozen=True, slots=True)
class Meta:
    phone_number_id: str
    access_token: str
    app_secret: str
    verify_token: str

    async def send(self, client: httpx.AsyncClient, text: Outgoing) -> Accepted:
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": text.number,
        }
        if text.template:
            places = [{"type": "text", "text": value} for value in text.values]
            components: list[dict[str, Any]] = (
                [{"type": "body", "parameters": places}] if places else []
            )
            if text.is_code:
                # An authentication template has a button that copies the code.
                components.append(
                    {"type": "button", "sub_type": "url", "index": "0", "parameters": places}
                )
            template: dict[str, Any] = {
                "name": text.template,
                "language": {"code": text.language},
            }
            if components:
                template["components"] = components
            body |= {"type": "template", "template": template}
        else:
            body |= {"type": "text", "text": {"body": text.body}}
        response = await _post(
            client,
            f"https://graph.facebook.com/{META_VERSION}/{self.phone_number_id}/messages",
            headers={"Authorization": f"Bearer {self.access_token}"},
            json=body,
        )
        said = _json(response)
        if response.status_code >= 400:
            error = said.get("error")
            error = error if isinstance(error, dict) else {}
            raise Refused(
                "credentials" if response.status_code in (401, 403) else "refused",
                f"{error.get('code', response.status_code)}: {error.get('message', '')}",
            )
        messages = _objects(said.get("messages"))
        if not messages or not messages[0].get("id"):
            raise Uncertain("no id")
        return Accepted(str(messages[0]["id"]))

    def challenge(self, query: Mapping[str, str]) -> str:
        """Meta's question when the address is entered there."""
        token = query.get("hub.verify_token", "")
        if (
            query.get("hub.mode") != "subscribe"
            or not self.verify_token
            or not hmac.compare_digest(self.verify_token.encode(), token.encode())
        ):
            raise Unverified("the token doesn't match")
        return query.get("hub.challenge", "")

    def read(self, url: str, body: bytes, headers: Mapping[str, str]) -> list[Report | Heard]:
        expected = "sha256=" + hmac.new(self.app_secret.encode(), body, hashlib.sha256).hexdigest()
        given = headers.get("x-hub-signature-256", "")
        if not self.app_secret or not hmac.compare_digest(
            expected.encode(), given.encode("utf-8", "replace")
        ):
            raise Unverified("the signature doesn't match")
        said = _loaded(body)
        found: list[Report | Heard] = []
        entries = _objects(said.get("entry")) if isinstance(said, dict) else []
        for change in (one for entry in entries for one in _objects(entry.get("changes"))):
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            for status in _objects(value.get("statuses")):
                outcome = _META.get(str(status.get("status")))
                if outcome is not None and status.get("id"):
                    errors = _objects(status.get("errors"))
                    why = f"{errors[0].get('code')}: {errors[0].get('title')}" if errors else None
                    found.append(Report(str(status["id"]), outcome, why))
            for message in _objects(value.get("messages")):
                words = message.get("text")
                found.append(
                    Heard(
                        "whatsapp",
                        f"+{str(message.get('from', '')).removeprefix('+')}",
                        str(words.get("body", "")) if isinstance(words, dict) else "",
                    )
                )
        return found


_STOP = frozenset(
    (
        *("stop", "stopall", "stop all", "unsubscribe", "cancel", "end", "quit", "optout"),
        *("opt out", "revoke", "no more", "रोकें", "रुकें", "बंद", "बंद करें"),
    )
)


def means_stop(words: str) -> bool:
    """STOP and the words that mean it (Twilio's own list, and Hindi's), whatever the case and
    the punctuation. A longer sentence isn't one: nobody is stopped by "I'll stop by"."""
    said: Sequence[str] = re.sub(r"[.!,;:\"'*_]+", " ", words.casefold()).split()
    return " ".join(said) in _STOP
