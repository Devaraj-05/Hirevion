"""`hv alert-test` (ADR-0139) against a pretend collector and mailbox, and its own webhook."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from hirevion_devcli.alert_test import METRIC, Inbox, Outcome, fire, listen, metric


class World:
    """A collector and a Mailpit in which the email arrives after a number of looks."""

    def __init__(self, looks: int | None) -> None:
        self.looks = looks
        self.values: list[int] = []
        self.now = 0.0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/metrics":
            points = json.loads(request.content)["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]
            self.values.append(int(points[0]["gauge"]["dataPoints"][0]["asInt"]))
            return httpx.Response(200)
        assert request.url.path == "/api/v1/search" and "Test 1234" in request.url.params["query"]
        if self.looks is None or self.looks > 0:
            self.looks = None if self.looks is None else self.looks - 1
            return httpx.Response(200, json={"messages": []})
        return httpx.Response(200, json={"messages": [{"Subject": "[info] A test alert"}]})

    def fire(self, **given: Any) -> Outcome:
        def sleep(seconds: float) -> None:
            self.now += seconds

        with httpx.Client(transport=httpx.MockTransport(self)) as client:
            return fire(client, run="1234", sleep=sleep, clock=lambda: self.now, **given)


def test_the_figure_carries_the_tests_number() -> None:
    sent = metric("1234", 1, 5)["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]
    assert sent["name"] == METRIC
    assert sent["gauge"]["dataPoints"][0]["attributes"][0]["value"] == {"stringValue": "1234"}


def test_it_waits_for_the_email_then_stops_the_alert() -> None:
    world = World(looks=3)
    outcome = world.fire()
    assert (outcome.subject, outcome.email_seconds) == ("[info] A test alert", 6.0)
    assert outcome.arrived(looked_in_mail=True, listened=False)
    assert world.values[0] == 1 and world.values[-1] == 0  # nothing is left firing
    assert "By email: arrived after 6 s." in outcome.lines(looked_in_mail=True, listened=False)


def test_an_alert_that_never_arrives_is_a_failure_and_is_stopped_too() -> None:
    world = World(looks=None)
    outcome = world.fire(wait=20)
    assert not outcome.arrived(looked_in_mail=True, listened=False)
    assert world.values[-1] == 0
    [line] = [x for x in outcome.lines(looked_in_mail=True, listened=False) if "email" in x]
    assert "didn't arrive" in line and "observability.md#alert-test" in line


def test_both_places_must_have_it_when_both_are_watched() -> None:
    inbox = Inbox()
    world = World(looks=0)
    missing = world.fire(inbox=inbox, wait=10)
    assert missing.email_seconds is not None and missing.webhook_seconds is None
    assert not missing.arrived(looked_in_mail=True, listened=True)
    inbox.take(json.dumps({"commonLabels": {"run": "1234"}}).encode())
    assert World(looks=0).fire(inbox=inbox).arrived(looked_in_mail=True, listened=True)


def test_the_webhook_server_tells_alerts_from_heartbeats() -> None:
    inbox = Inbox()
    server = listen(0, inbox)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        for labels in ({"purpose": "heartbeat"}, {"purpose": "test", "run": "1234"}):
            assert httpx.post(url, json={"commonLabels": labels}).status_code == 204
        assert httpx.post(url, content=b"not json").status_code == 204
    finally:
        server.shutdown()
        server.server_close()
    assert inbox.heartbeats == 1 and inbox.has("1234") and len(inbox.alerts) == 2


@pytest.mark.parametrize("looked", [True, False])
def test_a_test_that_nobody_watched_says_where_to_look(looked: bool) -> None:
    lines = Outcome("1234", email_seconds=3.0).lines(looked_in_mail=looked, listened=False)
    assert ("Look for this number" in " ".join(lines)) is not looked
