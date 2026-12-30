"""Texts to candidates over HTTP (Q113; ADR-0153): the settings never show a key, a candidate
agrees in the portal with the code that came, and a provider is believed for its signature."""

from __future__ import annotations

import base64
import os
import re
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, get_args
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE, PORTAL_SESSION_COOKIE
from hirevion_api.text_messages import TextKey, TextPurpose
from hirevion_core.candidate_access.accounts import ensure_account
from hirevion_core.candidate_portal.sessions import create_portal_session
from hirevion_core.db.session import Database
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.models import Candidate, TextConsent
from hirevion_core.texts.service import text_candidate
from hirevion_core.texts.settings import SECRETS
from hirevion_core.texts.wording import PURPOSES
from hirevion_core.texts.worker import TextWorker

from ...core.tests.fake_texts import (
    ACCOUNT,
    KEYS,
    MSG91_SECRET,
    PHONE_ID,
    VERIFY,
    FakeTexts,
    meta_report,
    twilio_report,
)

SETTINGS = "/api/v1/organization/text-messages"
PORTAL_ROOT = "/api/v1/portal/text-messages"
PORTAL = "https://candidate.hirevion.localhost"


def test_the_contract_names_every_text_and_key() -> None:
    assert get_args(TextPurpose) == PURPOSES
    assert get_args(TextKey) == SECRETS


@pytest.fixture
def sealing(api: FastAPI) -> IntegrationSettings:
    key = base64.b64encode(os.urandom(32)).decode()
    made = IntegrationSettings.model_validate({"integrations_key": key})
    api.state.integrations = made
    return made


def body(**changes: Any) -> dict[str, Any]:
    return {
        "enabled": True,
        "sms_provider": "twilio",
        "whatsapp_provider": "meta",
        "config": {
            "twilio_account_sid": ACCOUNT,
            "twilio_sms_from": "+15005550006",
            "meta_phone_number_id": PHONE_ID,
            "dlt_entity_id": "1" * 19,
            "dlt_header": "HRVION",
            "currency": "INR",
            "sms_price": "0.25",
        },
        "templates": {
            "sms": {purpose: {"dlt_id": "2" * 19} for purpose in PURPOSES},
            "whatsapp": {"invitation": {"id": "interview_invitation"}},
        },
        "keys": KEYS,
        "per_day": 500,
        **changes,
    }


@pytest.fixture
async def portal(api: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=api, raise_app_exceptions=False),
        base_url=PORTAL,
        headers={"Origin": PORTAL},
    ) as client:
        yield client


async def enter(portal: AsyncClient, db: Database, org: UUID, candidate_id: UUID) -> None:
    async with db.tenant(org) as session:
        candidate = await session.get_one(Candidate, candidate_id)
        account = await ensure_account(session, candidate, locale="en-IN")
        account.status = "active"
        token, csrf, _ = await create_portal_session(
            session,
            organization_id=org,
            account_id=account.id,
            ip=None,
            user_agent="Test browser",
            settings=IdentitySettings(hibp_enabled=False),
            now=datetime.now(UTC),
        )
    portal.cookies.set(PORTAL_SESSION_COOKIE, token)
    portal.cookies.set(PORTAL_CSRF_COOKIE, csrf)
    portal.headers["X-CSRF-Token"] = csrf


@pytest.mark.db
async def test_the_settings_say_what_is_missing_and_never_a_key(
    signed_in, make_organization, make_user, sealing: IntegrationSettings
) -> None:
    org = await make_organization("Acme")
    admin = await make_user(org, roles=["org_admin"])
    client = await signed_in(org, admin)
    empty = (await client.get(SETTINGS)).json()
    assert (empty["enabled"], empty["keys_present"], empty["company"]) == (False, [], "Acme")
    assert [one["purpose"] for one in empty["texts"]] == list(PURPOSES)
    assert "{#var#}" in empty["texts"][1]["dlt"] and empty["texts"][1]["goes_to"] == []

    refused = await client.put(SETTINGS, json=body(keys={}))
    assert refused.status_code == 422
    assert refused.json()["code"] == "texts-incomplete"
    assert refused.json()["errors"][0]["pointer"] == "#/twilio_auth_token"
    assert (await client.get(SETTINGS)).json()["sms_provider"] is None  # nothing half-saved
    draft = await client.put(SETTINGS, json=body(keys={}, enabled=False))
    assert draft.json()["missing"]["sms"] == ["twilio_auth_token"]

    saved = await client.put(SETTINGS, json=body())
    assert saved.status_code == 200, saved.text
    read = await client.get(SETTINGS)
    for answer in (saved, read):
        assert not any(value in answer.text for value in KEYS.values())
    found = read.json()
    assert found["enabled"] and found["keys_present"] == list(SECRETS)
    goes_to = {one["purpose"]: one["goes_to"] for one in found["texts"]}
    assert goes_to["invitation"] == ["india", "elsewhere", "whatsapp"]
    assert goes_to["reminder"] == ["india", "elsewhere"]
    assert found["report_addresses"]["twilio"].endswith(f"/api/v1/texts/events/twilio/{org}")
    # Without its key named, it stays; a wrong value is refused at its own field.
    assert (await client.put(SETTINGS, json=body(keys={}))).json()["enabled"]
    wrong = await client.put(SETTINGS, json=body(config={"dlt_entity_id": "12"}))
    assert wrong.json()["errors"][0]["pointer"] == "#/dlt_entity_id"
    assert (await client.put(SETTINGS, json=body(keys={"nonsense": "x"}))).status_code == 422

    recent = await signed_in(org, admin, stepped_up=False)
    assert (await recent.put(SETTINGS, json=body())).json()["code"] == "step-up-required"
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    assert (await recruiter.get(SETTINGS)).status_code == 403


@pytest.mark.db
async def test_from_agreeing_to_stop(
    signed_in,
    app_db: Database,
    api: FastAPI,
    portal: AsyncClient,
    make_organization,
    make_user,
    make_hiring,
    sealing: IntegrationSettings,
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org = hiring.organization_id
    await enter(portal, app_db, org, hiring.candidate_id)
    assert (await portal.get(PORTAL_ROOT)).json() == []  # not offered yet
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    address = (await admin.put(SETTINGS, json=body())).json()["report_addresses"]["twilio"]
    path = address[address.index("/api/") :]

    # WhatsApp has no approved text for the code, so no number could be proved there.
    [sms] = (await portal.get(PORTAL_ROOT)).json()
    assert (sms["channel"], sms["agreed"], sms["number"]) == ("sms", False, None)
    number = f"98{secrets.randbelow(10**8):08d}"
    shown = f"+91 •••• {number[-4:]}"
    unticked = await portal.post(f"{PORTAL_ROOT}/sms", json={"number": number, "agreed": False})
    assert unticked.status_code == 422
    bad = await portal.post(f"{PORTAL_ROOT}/sms", json={"number": "12345", "agreed": True})
    assert bad.json()["code"] == "invalid-number"
    asked = await portal.post(f"{PORTAL_ROOT}/sms", json={"number": number, "agreed": True})
    assert (asked.json()[0]["agreed"], asked.json()[0]["code_sent_to"]) == (False, shown)

    fake = FakeTexts()
    worker = TextWorker(app_db, api.state.mail, sealing, transport=fake.transport)
    await worker.run_once()
    code = re.search(r"\d{6}", fake.sent[-1]["Body"])
    assert code and fake.sent[-1]["StatusCallback"] == address
    wrong = "000000" if code.group() != "000000" else "111111"
    for _ in range(2):
        refused = await portal.post(f"{PORTAL_ROOT}/sms/confirm", json={"code": wrong})
        assert (refused.status_code, refused.json()["code"]) == (422, "wrong-code")
    async with app_db.tenant(org) as session:
        [row] = await session.scalars(select(TextConsent))
        assert row.code_attempts == 2  # a refusal doesn't undo the count
    agreed = (await portal.post(f"{PORTAL_ROOT}/sms/confirm", json={"code": code.group()})).json()
    assert (agreed[0]["agreed"], agreed[0]["number"]) == (True, shown)
    assert agreed[0]["agreed_wording"] == sms["wording"]

    async with app_db.tenant(org) as session:
        assert await text_candidate(
            session,
            org,
            hiring.candidate_id,
            "help_answered",
            {},
            locale="en-IN",
            application_id=hiring.application_id,
        )
    await worker.run_once()
    report, headers = twilio_report(
        address, MessageSid=fake.sent[-1]["id"], MessageStatus="delivered"
    )
    kind = {"content-type": "application/x-www-form-urlencoded"}
    assert (await portal.post(path, content=report, headers=headers | kind)).status_code == 204
    recruiter = await signed_in(org, hiring.recruiter_id)
    listed = f"/api/v1/applications/{hiring.application_id}/texts"
    texts = (await recruiter.get(listed)).json()
    assert texts["agreed"] == ["sms"]
    [text] = texts["items"]  # the code isn't theirs to see
    assert (text["status"], text["number"]) == ("delivered", shown)
    assert number not in str(texts)

    stop, headers = twilio_report(
        address, MessageSid="SM9", SmsStatus="received", From=f"+91{number}", Body="STOP"
    )
    forged = {"x-twilio-signature": "bm90IGl0"}
    assert (await portal.post(path, content=stop, headers=forged | kind)).status_code == 401
    assert (await recruiter.get(listed)).json()["agreed"] == ["sms"]
    assert (await portal.post(path, content=stop, headers=headers | kind)).status_code == 204
    assert (await recruiter.get(listed)).json()["agreed"] == []
    assert (await portal.get(PORTAL_ROOT)).json()[0]["stopped_at"]
    # Stopping what is stopped changes nothing, and is no error.
    assert (await portal.delete(f"{PORTAL_ROOT}/sms")).json()[0]["agreed"] is False

    elsewhere = await make_hiring(await make_organization("Globex"))
    stranger = await signed_in(elsewhere.organization_id, elsewhere.recruiter_id)
    assert (await stranger.get(listed)).status_code == 404


@pytest.mark.db
async def test_a_report_only_counts_for_the_organisation_that_shares_the_key(
    signed_in, portal: AsyncClient, make_organization, make_user, sealing: IntegrationSettings
) -> None:
    org, other = await make_organization("Acme"), await make_organization("Globex")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    await admin.put(SETTINGS, json=body())
    meta = f"/api/v1/texts/events/meta/{org}"
    asked = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"}
    answer = await portal.get(meta, params=asked)
    assert (answer.status_code, answer.text) == (200, "1158201444")
    assert (await portal.get(meta, params={**asked, "hub.verify_token": "no"})).status_code == 401
    report, headers = meta_report({"statuses": [{"id": "wamid.x", "status": "read"}]})
    assert (await portal.post(meta, content=report, headers=headers)).status_code == 204
    assert (await portal.post(meta, content=report)).status_code == 401
    # No settings there, or another provider: there is nothing at that address.
    for address in (
        f"/api/v1/texts/events/meta/{other}",
        f"/api/v1/texts/events/msg91/{org}",
    ):
        sent = await portal.post(
            address, content=report, headers=headers | {"x-hirevion-secret": MSG91_SECRET}
        )
        assert sent.status_code == 404
    huge = await portal.post(meta, content=b"x" * (256 * 1024 + 1), headers=headers)
    assert huge.status_code == 413
