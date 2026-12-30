"""`hv alert-test`: fires a test alert and waits until it arrives (ADR-0139).

It sends one figure, `hv.alert.test`, to the collector, as any service would. Grafana's test rule
sees it within seconds and sends the alert along the real way: the same contact point, address,
server and message as a fault's. The command then looks for its own test number:

- in the local Mailpit, over its API (an address outside this PC can't be read, so there the
  command says where to look);
- at a small webhook server of its own (`--listen PORT`), when `HV_ALERT_WEBHOOK_URL` points to it
  (`http://host.docker.internal:<PORT>/`). It also sees Grafana's heartbeat, when that is sent
  there.

Nothing is left firing: the figure goes back to 0 at the end.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx

METRIC = "hv.alert.test"
COLLECTOR = "http://127.0.0.1:4318"
MAILPIT = "http://127.0.0.1:8025"
WAIT_SECONDS = 120.0
_BODY_MAX = 1 << 20


def new_run() -> str:
    """This test's own number, so an earlier test's email is never taken for it."""
    return secrets.token_hex(4)


def metric(run: str, value: int, at_ns: int) -> dict[str, Any]:
    """The figure as an OTLP/HTTP JSON request."""
    point = {
        "asInt": str(value),
        "timeUnixNano": str(at_ns),
        "attributes": [{"key": "run", "value": {"stringValue": run}}],
    }
    return {
        "resourceMetrics": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "hirevion-alert-test"}}
                    ]
                },
                "scopeMetrics": [
                    {
                        "scope": {"name": "hirevion"},
                        "metrics": [{"name": METRIC, "gauge": {"dataPoints": [point]}}],
                    }
                ],
            }
        ]
    }


def push(client: httpx.Client, collector: str, run: str, value: int) -> None:
    client.post(
        f"{collector}/v1/metrics", json=metric(run, value, time.time_ns())
    ).raise_for_status()


def emailed(client: httpx.Client, mailpit: str, run: str) -> str | None:
    """The subject of this test's email in Mailpit, once it is there."""
    answer = client.get(f"{mailpit}/api/v1/search", params={"query": f'"Test {run}"', "limit": 5})
    answer.raise_for_status()
    messages = answer.json().get("messages") or []
    return str(messages[0]["Subject"]) if messages else None


@dataclass
class Inbox:
    """What the webhook server got: the alerts' texts, and how many heartbeats."""

    alerts: list[str] = field(default_factory=list)
    heartbeats: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, body: bytes) -> None:
        text = body.decode("utf-8", "replace")
        try:
            labels = json.loads(text).get("commonLabels") or {}
        except (ValueError, AttributeError):
            labels = {}
        with self.lock:
            if labels.get("purpose") == "heartbeat":
                self.heartbeats += 1
            else:
                self.alerts.append(text)

    def has(self, run: str) -> bool:
        with self.lock:
            return any(run in text for text in self.alerts)


def listen(port: int, inbox: Inbox) -> ThreadingHTTPServer:
    """A webhook receiver on this PC only, in a thread of its own. Close it with `shutdown`."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = min(int(self.headers.get("Content-Length") or 0), _BODY_MAX)
            inbox.take(self.rfile.read(length))
            self.send_response(204)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@dataclass(frozen=True, slots=True)
class Outcome:
    """Seconds until each arrival; None when it didn't arrive in time or wasn't looked for."""

    run: str
    subject: str | None = None
    email_seconds: float | None = None
    webhook_seconds: float | None = None
    heartbeats: int = 0

    def arrived(self, *, looked_in_mail: bool, listened: bool) -> bool:
        """Whether it came everywhere it was looked for, and it was looked for somewhere."""
        return (
            (looked_in_mail or listened)
            and (not looked_in_mail or self.email_seconds is not None)
            and (not listened or self.webhook_seconds is not None)
        )

    def lines(self, *, looked_in_mail: bool, listened: bool) -> list[str]:
        said = [f"Test {self.run}."]
        for looked, place, seconds in (
            (looked_in_mail, "email", self.email_seconds),
            (listened, "webhook", self.webhook_seconds),
        ):
            if looked:
                said.append(
                    f"By {place}: didn't arrive. See docs/runbooks/observability.md#alert-test"
                    if seconds is None
                    else f"By {place}: arrived after {seconds:.0f} s."
                )
        if self.subject:
            said.append(f"The email's subject: {self.subject}")
        if listened:
            said.append(f"Heartbeats seen while waiting: {self.heartbeats}")
        if not looked_in_mail and not listened:
            said.append("It was sent. Look for this number where your alerts arrive.")
        return said


def fire(
    client: httpx.Client,
    *,
    collector: str = COLLECTOR,
    mailpit: str | None = MAILPIT,
    inbox: Inbox | None = None,
    wait: float = WAIT_SECONDS,
    run: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Outcome:
    """Sends the test and waits for it at each place that can be watched."""
    number = run or new_run()
    started = clock()
    push(client, collector, number, 1)
    subject: str | None = None
    by_email = by_webhook = None
    try:
        while clock() - started < wait:
            if mailpit and by_email is None:
                subject = emailed(client, mailpit, number)
                by_email = clock() - started if subject else None
            if inbox is not None and by_webhook is None and inbox.has(number):
                by_webhook = clock() - started
            if (mailpit is None or by_email is not None) and (
                inbox is None or by_webhook is not None
            ):
                break
            sleep(2)
            push(client, collector, number, 1)
    finally:
        push(client, collector, number, 0)
    return Outcome(number, subject, by_email, by_webhook, inbox.heartbeats if inbox else 0)
