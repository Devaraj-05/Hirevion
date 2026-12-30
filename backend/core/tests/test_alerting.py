"""Alerts reach a person, and someone notices when they no longer would (audit Q158; ADR-0139):
the Grafana files, and the watch over the alerting's own heartbeat."""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any, cast

import httpx
import pytest
import yaml
from pydantic import SecretStr
from redis.asyncio import Redis

from hirevion_core.alerting import (
    HEARTBEAT_KEY,
    TOLD_KEY,
    AlertingWatch,
    AlertSettings,
    heartbeat_expected,
    note_heartbeat,
)
from hirevion_core.mail.render import RenderedMail
from hirevion_core.telemetry import TelemetrySettings

ROOT = pathlib.Path(__file__).resolve().parents[3]
GRAFANA = ROOT / "infrastructure/local/grafana"
ALERTING = GRAFANA / "provisioning/alerting"
RUNBOOK = ROOT / "docs/runbooks/observability.md"


def rules() -> list[dict[str, Any]]:
    return [
        rule
        for file in sorted(ALERTING.glob("*.json"))
        for group in json.loads(file.read_text(encoding="utf-8"))["groups"]
        for rule in group["rules"]
    ]


def test_every_alert_has_a_severity_and_its_own_place_in_the_runbook() -> None:
    runbook = RUNBOOK.read_text(encoding="utf-8")
    found = rules()
    assert len({rule["uid"] for rule in found}) == len(found) > 15
    for rule in found:
        assert rule["labels"]["severity"] in {"critical", "warning", "info", "none"}, rule["uid"]
        link = rule["annotations"]["runbook_url"]
        assert link == f"docs/runbooks/observability.md#{rule['uid']}"
        assert f'<a id="{rule["uid"]}"></a>' in runbook, rule["uid"]
        assert rule["annotations"]["summary"]


def test_a_broken_data_source_stops_the_heartbeat_and_raises_nothing_else() -> None:
    """Otherwise every start of Grafana, before its data source answers, would send false alerts."""
    for rule in rules():
        expected = "OK" if rule["labels"].get("purpose") else "KeepLast"
        assert rule["execErrState"] == expected, rule["uid"]


def test_routing_groups_repeats_and_sends_the_heartbeat_apart() -> None:
    routing = yaml.safe_load((ALERTING / "hirevion-routing.yaml").read_text(encoding="utf-8"))
    [policy] = routing["policies"]
    assert policy["receiver"] == "Hirevion" and "alertname" in policy["group_by"]
    assert policy["repeat_interval"] == "4h"
    heartbeat, _, critical = policy["routes"]
    assert heartbeat["receiver"] == "Hirevion heartbeat"
    assert heartbeat["object_matchers"] == [["purpose", "=", "heartbeat"]]
    assert critical["object_matchers"] == [["severity", "=", "critical"]]
    assert critical["repeat_interval"] == "1h"


@pytest.mark.parametrize(
    ("route", "kinds"),
    [("email", ["email"]), ("webhook", ["webhook"]), ("both", ["email", "webhook"])],
)
def test_the_contact_points_take_every_address_from_the_environment(
    route: str, kinds: list[str]
) -> None:
    text = (GRAFANA / f"contacts/{route}.yaml").read_text(encoding="utf-8")
    [point] = yaml.safe_load(text)["contactPoints"]
    assert point["name"] == "Hirevion"
    assert [receiver["type"] for receiver in point["receivers"]] == kinds
    for receiver in point["receivers"]:
        for name in ("addresses", "url", "authorization_credentials"):
            if name in receiver["settings"]:
                assert re.fullmatch(r"\$\{HV_ALERT_[A-Z_]+}", receiver["settings"][name])


def test_compose_gives_grafana_the_files_and_the_addresses() -> None:
    compose = (ROOT / "infrastructure/local/compose.yaml").read_text(encoding="utf-8")
    environment = yaml.safe_load(compose)["services"]["otel-lgtm"]["environment"]
    texts = [f.read_text(encoding="utf-8") for f in (GRAFANA / "contacts").glob("*.yaml")]
    texts.append((ALERTING / "hirevion-routing.yaml").read_text(encoding="utf-8"))
    used = {name for text in texts for name in re.findall(r"\$\{(HV_ALERT_[A-Z_]+)}", text)}
    assert used and used <= set(environment)
    assert "./grafana/contacts/${HV_ALERT_ROUTE:-email}.yaml:" in compose
    for file in ALERTING.iterdir():
        assert f"./grafana/provisioning/alerting/{file.name}:" in compose, file.name


class Valkey:
    """The three commands the watch uses."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(
        self, key: str, value: str, nx: bool = False, ex: int | None = None
    ) -> bool | None:
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    async def delete(self, key: str) -> None:
        self.values.pop(key, None)


class Post:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.down = False

    async def send(self, to: str, mail: RenderedMail) -> str | None:
        if self.down:
            raise OSError("no mail server")
        self.sent.append((to, mail.subject))
        return None


class Setting:
    def __init__(self, **changed: Any) -> None:
        self.now = 1_000_000.0
        self.valkey, self.post = Valkey(), Post()
        self.hooks: list[httpx.Request] = []
        self.answer = 204

        def hook(request: httpx.Request) -> httpx.Response:
            self.hooks.append(request)
            return httpx.Response(self.answer)

        values: dict[str, Any] = {
            "email_to": "a@x.example; b@x.example",
            "webhook_url": "",
            **changed,
        }
        self.redis = cast("Redis", self.valkey)
        self.watch = AlertingWatch(
            self.redis,
            AlertSettings(heartbeat_token=SecretStr("t"), **values),
            self.post,
            http=httpx.AsyncClient(transport=httpx.MockTransport(hook)),
            clock=lambda: self.now,
        )

    async def later(self, minutes: float, *, beat: bool = False) -> bool:
        self.now += minutes * 60
        if beat:
            await note_heartbeat(self.redis, self.now)
        return await self.watch.look()


async def test_a_silent_alerting_is_told_once_to_everybody_then_again_after_a_new_silence() -> None:
    it = Setting()
    assert not await it.later(14)  # the services start in any order
    assert not await it.later(1, beat=True)
    assert not await it.later(14)
    assert await it.later(2)
    assert [to for to, _ in it.post.sent] == ["a@x.example", "b@x.example"]
    assert "alerting itself" in it.post.sent[0][1]
    assert not await it.later(30)  # not every minute
    assert not await it.later(1, beat=True)  # it is back
    assert TOLD_KEY not in it.valkey.values
    assert await it.later(20)
    assert len(it.post.sent) == 4


async def test_an_alerting_that_never_started_is_told_too() -> None:
    it = Setting()
    assert HEARTBEAT_KEY not in it.valkey.values
    assert await it.later(16)


def test_a_heartbeat_is_expected_only_where_figures_are_sent() -> None:
    token = AlertSettings(heartbeat_token=SecretStr("t"))
    on, off = (TelemetrySettings(otel_sdk_disabled=value) for value in (False, True))
    assert heartbeat_expected(token, on)
    assert not heartbeat_expected(token, off)
    assert not heartbeat_expected(AlertSettings(heartbeat_token=SecretStr("")), on)


async def test_the_webhook_hears_it_with_its_token_and_a_failed_notice_is_tried_again() -> None:
    it = Setting(webhook_url="https://hooks.example/x", webhook_token="secret")
    it.post.down, it.answer = True, 500
    assert not await it.later(16)
    it.answer = 200
    assert await it.later(1)
    last = it.hooks[-1]
    assert last.headers["Authorization"] == "Bearer secret"
    assert json.loads(last.content)["commonLabels"]["severity"] == "critical"
