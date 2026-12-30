"""An organisation's text messages: who sends them, with which sender, keys and approved texts.

**Off until everything is there.** `ready` says for each channel, text and number whether it could
be sent, so an unfinished set-up sends nothing instead of failing.

**India (TRAI's TCCCPR 2018):** an SMS to an Indian number needs the sending company, the sender's
name and the text itself registered on the operators' DLT platform. Their three numbers are
settings, and without them no SMS goes to a +91 number
(https://docs.aws.amazon.com/sms-voice/latest/userguide/registrations-sms-senderid-india-register.html).

**WhatsApp** only takes approved templates, except in the 24 hours after somebody wrote to us
(https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.branding import brand
from hirevion_core.integrations.crypto import IntegrationSettings, open_sealed, seal
from hirevion_core.models import TextSettings
from hirevion_core.texts.numbers import is_indian
from hirevion_core.texts.providers import Meta, Msg91, Provider, Twilio
from hirevion_core.texts.wording import CHANNELS, PURPOSES, Channel, Purpose

FREE_WORDS = timedelta(hours=24)

_PLAIN: dict[str, tuple[re.Pattern[str], str]] = {
    "twilio_account_sid": (re.compile(r"AC[0-9a-fA-F]{32}"), "AC and 32 letters and digits"),
    "twilio_sms_from": (
        re.compile(r"\+[1-9]\d{7,14}|MG[0-9a-fA-F]{32}|[A-Za-z0-9 ]{1,11}"),
        "a number with its country code, a Messaging Service SID or a sender's name",
    ),
    "twilio_whatsapp_from": (re.compile(r"\+[1-9]\d{7,14}"), "a number with its country code"),
    "msg91_sender": (re.compile(r"[A-Za-z0-9]{3,6}"), "the six letters registered as the header"),
    "meta_phone_number_id": (re.compile(r"\d{5,20}"), "the number's id, only digits"),
    "dlt_entity_id": (re.compile(r"\d{19}"), "19 digits"),
    "dlt_header": (re.compile(r"[A-Za-z0-9]{3,6}"), "the six letters registered as the header"),
    "company": (re.compile(r"\S(.{0,58}\S)?"), "the name in the registered texts"),
    "currency": (re.compile(r"[A-Z]{3}"), "three capital letters, such as INR"),
    "sms_price": (re.compile(r"\d{1,4}(\.\d{1,6})?"), "a price such as 0.25"),
    "whatsapp_price": (re.compile(r"\d{1,4}(\.\d{1,6})?"), "a price such as 0.25"),
}
SECRETS = (
    "twilio_auth_token",
    "msg91_auth_key",
    "msg91_report_secret",
    "meta_access_token",
    "meta_app_secret",
    "meta_verify_token",
)
"""Written, never read back: the page is only told which are there."""
_NEEDS: dict[tuple[Channel, str], tuple[str, ...]] = {
    ("sms", "twilio"): ("twilio_account_sid", "twilio_sms_from", "twilio_auth_token"),
    ("sms", "msg91"): ("msg91_sender", "msg91_auth_key"),
    ("whatsapp", "twilio"): ("twilio_account_sid", "twilio_whatsapp_from", "twilio_auth_token"),
    ("whatsapp", "meta"): (
        "meta_phone_number_id",
        "meta_access_token",
        "meta_app_secret",
        "meta_verify_token",
    ),
}
_TEMPLATE_ID = re.compile(r"[A-Za-z0-9_\-]{1,200}")
_LANGUAGE = re.compile(r"[a-z]{2,3}(_[A-Z]{2})?")


def provider_for(row: TextSettings, channel: Channel) -> str | None:
    return row.sms_provider if channel == "sms" else row.whatsapp_provider


async def load(session: AsyncSession, organization_id: UUID) -> TextSettings | None:
    return await session.get(TextSettings, organization_id)


def keys(row: TextSettings, sealing: IntegrationSettings) -> dict[str, str]:
    return {
        name: str(value)
        for name, value in open_sealed(sealing, row.organization_id, row.sealed).items()
    }


def missing(row: TextSettings, channel: Channel, known: set[str]) -> list[str]:
    """What the channel's provider still needs. `known` are the keys there are."""
    provider = provider_for(row, channel)
    if provider is None:
        return ["provider"]
    return [
        name for name in _NEEDS[channel, provider] if not row.config.get(name) and name not in known
    ]


def template(row: TextSettings, channel: Channel, purpose: Purpose) -> dict[str, str]:
    found = row.templates.get(channel, {}).get(purpose, {})
    return found if isinstance(found, dict) else {}


def lacks(
    row: TextSettings,
    channel: Channel,
    purpose: Purpose,
    *,
    number: str | None = None,
    heard_at: datetime | None = None,
    now: datetime | None = None,
) -> str | None:
    """Why this text can't go to this number (`not_set_up`, `template_missing`), or None. The keys
    are the worker's to check: reading them takes the server's own key."""
    if not row.enabled or provider_for(row, channel) is None:
        return "not_set_up"
    recent = heard_at is not None and (now or datetime.now(UTC)) - heard_at < FREE_WORDS
    if channel == "whatsapp" and recent:
        return None
    indian = number is None or is_indian(number)
    return None if approved(row, channel, purpose, indian=indian) else "template_missing"


def approved(row: TextSettings, channel: Channel, purpose: Purpose, *, indian: bool) -> bool:
    """Whether the approvals this text needs are entered. For WhatsApp, a template; for an SMS to
    India, the DLT numbers; for MSG91, its own template."""
    ids = template(row, channel, purpose)
    if channel == "whatsapp":
        return bool(ids.get("id"))
    registered = (row.config.get("dlt_entity_id"), row.config.get("dlt_header"), ids.get("dlt_id"))
    if indian and not all(registered):
        return False
    return row.sms_provider != "msg91" or bool(ids.get("id"))


def build(row: TextSettings, channel: Channel, secrets: Mapping[str, str]) -> Provider | None:
    """The provider, or None when something it needs isn't there."""
    if missing(row, channel, {name for name, value in secrets.items() if value}):
        return None
    config = {name: str(value) for name, value in row.config.items()}
    match provider_for(row, channel):
        case "twilio":
            return Twilio(
                config["twilio_account_sid"],
                secrets["twilio_auth_token"],
                config.get("twilio_sms_from", ""),
                config.get("twilio_whatsapp_from", ""),
            )
        case "msg91":
            return Msg91(
                secrets["msg91_auth_key"],
                config["msg91_sender"],
                secrets.get("msg91_report_secret", ""),
            )
        case "meta":
            return Meta(
                config["meta_phone_number_id"],
                secrets["meta_access_token"],
                secrets["meta_app_secret"],
                secrets["meta_verify_token"],
            )
    return None


def by_name(row: TextSettings, provider: str, secrets: Mapping[str, str]) -> Provider | None:
    """The provider of a report. The channel doesn't matter: Twilio has one address for both."""
    for channel in CHANNELS:
        if provider_for(row, channel) == provider and (found := build(row, channel, secrets)):
            return found
    return None


def price(row: TextSettings, channel: Channel) -> tuple[Decimal, str] | None:
    """What one costs, as the administrator entered it: providers report it late or never."""
    try:
        return Decimal(str(row.config[f"{channel}_price"])), str(row.config["currency"])
    except (KeyError, InvalidOperation):
        return None


async def company_name(session: AsyncSession, organization_id: UUID, row: TextSettings) -> str:
    """The name in the texts: the one they were registered with, or the organisation's own."""
    chosen = str(row.config.get("company") or "")
    return chosen or (await brand(session, organization_id)).name


def callback(web_origin: str, provider: str, organization_id: UUID) -> str:
    """Where the provider reports to. Its signature covers this very address."""
    return f"{web_origin.rstrip('/')}/api/v1/texts/events/{provider}/{organization_id}"


def _config(given: Mapping[str, str | None], before: Mapping[str, Any]) -> dict[str, Any]:
    found = dict(before)
    for name, value in given.items():
        if name not in _PLAIN:
            raise Invalid("unknown-setting", f"Unknown setting: {name}", field=name)
        written = (value or "").strip()
        if not written:
            found.pop(name, None)
            continue
        form, says = _PLAIN[name]
        if not form.fullmatch(written):
            raise Invalid("invalid-setting", f"This should be {says}", field=name)
        found[name] = written
    return found


def _templates(given: Mapping[str, Mapping[str, Mapping[str, str]]]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for channel, texts in given.items():
        for purpose, ids in texts.items():
            if channel not in CHANNELS or purpose not in PURPOSES:
                raise Invalid("unknown-template", "Unknown text", field="templates")
            kept = {}
            for name, value in ids.items():
                written = value.strip()
                if not written:
                    continue
                form = {
                    "id": _TEMPLATE_ID,
                    "dlt_id": _PLAIN["dlt_entity_id"][0],
                    "language": _LANGUAGE,
                }.get(name)
                if form is None or not form.fullmatch(written):
                    raise Invalid(
                        "invalid-template",
                        "This isn't a template's id",
                        field=f"templates.{channel}.{purpose}.{name}",
                    )
                kept[name] = written
            if kept:
                found.setdefault(channel, {})[purpose] = kept
    return found


async def save(
    session: AsyncSession,
    actor: Actor,
    sealing: IntegrationSettings,
    *,
    enabled: bool,
    sms_provider: str | None,
    whatsapp_provider: str | None,
    config: Mapping[str, str | None],
    templates: Mapping[str, Mapping[str, Mapping[str, str]]],
    secrets: Mapping[str, str | None],
    per_day: int,
) -> TextSettings:
    """Everything the page shows. A key left out keeps what it was; an empty one is removed."""
    unknown = sorted(set(secrets) - set(SECRETS))
    if unknown:
        raise Invalid("unknown-setting", f"Unknown setting: {unknown[0]}", field=unknown[0])
    row = await load(session, actor.organization_id)
    if row is None:
        row = TextSettings(organization_id=actor.organization_id, config={}, templates={})
        session.add(row)
    changed = {name: value.strip() for name, value in secrets.items() if value is not None}
    row.config = _config(config, row.config)
    row.templates = _templates(templates)
    row.sms_provider, row.whatsapp_provider = sms_provider, whatsapp_provider
    row.per_day = per_day
    kept = keys(row, sealing) if row.sealed else {}
    if changed:
        kept = {name: value for name, value in {**kept, **changed}.items() if value}
        row.sealed = seal(sealing, actor.organization_id, kept) if kept else None
    if enabled:
        incomplete = [c for c in CHANNELS if provider_for(row, c) and missing(row, c, set(kept))]
        if incomplete or not (sms_provider or whatsapp_provider):
            what = missing(row, incomplete[0], set(kept))[0] if incomplete else "provider"
            raise Invalid(
                "texts-incomplete", "Fill in what is missing before turning it on", field=what
            )
    row.enabled = enabled
    row.updated_by, row.updated_at = actor.user_id, datetime.now(UTC)
    await session.flush()
    await record(
        session,
        actor,
        "texts.settings_changed",
        "organization",
        actor.organization_id,
        details={
            "enabled": enabled,
            "sms": sms_provider,
            "whatsapp": whatsapp_provider,
            "keys_changed": sorted(changed),
        },
    )
    return row
