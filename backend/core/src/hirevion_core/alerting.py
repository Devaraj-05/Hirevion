"""Who hears about an alert, and who notices when nobody would (ADR-0139).

Grafana sends the alerts (infrastructure/local/grafana). One of its rules always fires and is
posted to this platform every couple of minutes: the heartbeat. `AlertingWatch`, in the workers,
tells the same people directly, by email and to the webhook, when that heartbeat stops, because
then no other alert would arrive either. The other way round, Grafana has a rule for silent
workers, so each watches the other. A heartbeat address outside both (`HV_ALERT_HEARTBEAT_URL`,
any "dead-man's switch" service) also covers both stopping at once.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from collections.abc import Callable
from html import escape
from typing import TYPE_CHECKING, Protocol

import httpx
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file

if TYPE_CHECKING:
    from redis.asyncio import Redis

    from hirevion_core.mail.render import RenderedMail
    from hirevion_core.telemetry import TelemetrySettings

log = logging.getLogger(__name__)

HEARTBEAT_KEY = "hv:alerting:heartbeat"
TOLD_KEY = "hv:alerting:silence-told"
LOOK_EVERY_SECONDS = 60.0
TELL_AGAIN_SECONDS = 4 * 3600
RUNBOOK = "docs/runbooks/observability.md#alerting-silent"


class AlertSettings(BaseSettings):
    """`HV_ALERT_*`: the same values the Grafana container gets (compose.yaml)."""

    model_config = SettingsConfigDict(
        env_prefix="HV_ALERT_", extra="ignore", hide_input_in_errors=True
    )

    # Addresses, separated by commas or semicolons (Grafana takes both).
    email_to: str = ""
    webhook_url: SecretStr = SecretStr("")
    webhook_token: SecretStr = SecretStr("")
    # Shared with Grafana's heartbeat contact point. Empty: no heartbeat is expected.
    heartbeat_token: SecretStr = SecretStr("")
    heartbeat_late_minutes: int = Field(default=15, ge=5)

    def people(self) -> list[str]:
        found = (a.strip() for a in self.email_to.replace(";", ",").split(","))
        return [address for address in found if address]


def load_alert_settings() -> AlertSettings:
    return AlertSettings(_env_file=repo_env_file())  # type: ignore[call-arg]


def heartbeat_allowed(settings: AlertSettings, authorization: str) -> bool:
    """Whether a heartbeat's `Authorization: Bearer ...` carries the shared token."""
    expected = settings.heartbeat_token.get_secret_value()
    scheme, _, token = authorization.partition(" ")
    return (
        bool(expected)
        and scheme.lower() == "bearer"
        and hmac.compare_digest(token.strip().encode(), expected.encode())
    )


def heartbeat_expected(settings: AlertSettings, telemetry: TelemetrySettings) -> bool:
    """Only where figures are sent at all: a PC without Grafana running misses no heartbeat."""
    return bool(settings.heartbeat_token.get_secret_value()) and not telemetry.otel_sdk_disabled


async def note_heartbeat(redis: Redis, now: float | None = None) -> None:
    await redis.set(HEARTBEAT_KEY, str(now if now is not None else time.time()))


async def last_heartbeat(redis: Redis) -> float | None:
    found = await redis.get(HEARTBEAT_KEY)
    return None if found is None else float(found)


class Sender(Protocol):
    async def send(self, to: str, mail: RenderedMail) -> str | None: ...


class AlertingWatch:
    """Looks every minute whether the alerting's heartbeat still comes."""

    def __init__(
        self,
        redis: Redis,
        settings: AlertSettings,
        sender: Sender,
        *,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis, self._settings, self._sender = redis, settings, sender
        self._http, self._clock = http, clock
        # Without any heartbeat yet, the wait counts from here: the services start in any order.
        self._since = clock()

    async def look(self) -> bool:
        """Tells people when the heartbeat is late; True when it did."""
        now = self._clock()
        last = await last_heartbeat(self._redis)
        # After a pause of this program itself, the alerting gets the full wait again.
        silent = now - max(last or 0.0, self._since)
        if silent < self._settings.heartbeat_late_minutes * 60:
            if last is not None and last > self._since:
                await self._redis.delete(TOLD_KEY)
            return False
        # One worker tells, and not again for some hours.
        if not await self._redis.set(TOLD_KEY, "1", nx=True, ex=TELL_AGAIN_SECONDS):
            return False
        minutes = round((now - last) / 60) if last is not None else round(silent / 60)
        log.error("The alerting has been silent for %s minutes", minutes)
        if not await self._tell(minutes):
            await self._redis.delete(TOLD_KEY)  # nobody heard: tried again in a minute
            return False
        return True

    async def _tell(self, minutes: int) -> bool:
        from hirevion_core.mail.render import RenderedMail

        text = (
            f"The alerting of Hirevion has sent no heartbeat for {minutes} minutes.\n\n"
            "While it is silent, no other alert will reach you.\n"
            f"What to do: {RUNBOOK}\n"
        )
        mail = RenderedMail(
            subject="[critical] The alerting itself has stopped",
            text=text,
            html="".join(f"<p>{escape(line)}</p>" for line in text.splitlines() if line),
        )
        told = False
        for address in self._settings.people():
            try:
                await self._sender.send(address, mail)
                told = True
            except Exception as error:  # the webhook, or the next address, may still work
                log.warning("The alerting's silence wasn't emailed: %s", type(error).__name__)
        url = self._settings.webhook_url.get_secret_value()
        if url:
            told = await self._post(url, text) or told
        return told

    async def _post(self, url: str, text: str) -> bool:
        token = self._settings.webhook_token.get_secret_value()
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        body = {
            "status": "firing",
            "title": "The alerting itself has stopped",
            "message": text,
            "commonLabels": {"alertname": "Alerting silent", "severity": "critical"},
        }
        client = self._http or httpx.AsyncClient(timeout=10)
        try:
            answer = await client.post(url, json=body, headers=headers)
            answer.raise_for_status()
        except httpx.HTTPError as error:
            log.warning("The alerting's silence didn't reach the webhook: %s", type(error).__name__)
            return False
        finally:
            if self._http is None:
                await client.aclose()
        return True

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.look()
            except Exception:
                log.exception("The alerting's heartbeat couldn't be checked")
            try:
                await asyncio.wait_for(stop.wait(), timeout=LOOK_EVERY_SECONDS)
            except TimeoutError:
                continue
