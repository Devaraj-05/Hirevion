"""Passkeys and the SSO-only mode over HTTP (D4-5 SP-19, ADR-0102): registering on Account,
signing in without a username, confirming a change, and what an SSO-only organisation refuses."""

from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_core.identity.fake_authenticator import FakeAuthenticator
from hirevion_core.identity.fake_saml_idp import FakeSamlIdp
from hirevion_core.identity.passwords import hash_password

pytestmark = pytest.mark.db

ORIGIN = "https://app.hirevion.localhost"
PASSPHRASE = "a long synthetic passphrase 42"  # noqa: S105 (a test input)


@pytest.fixture
async def browser(api: FastAPI) -> AsyncIterator[AsyncClient]:
    """A browser that isn't signed in, on the recruiter app's origin."""
    client = AsyncClient(
        transport=ASGITransport(app=api, raise_app_exceptions=False),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    )
    yield client
    await client.aclose()


async def add_passkey(client: AsyncClient, key: FakeAuthenticator, name: str = "Laptop") -> dict:
    options = await client.post("/api/v1/auth/passkeys/registration/options")
    assert options.status_code == 200, options.text
    body = options.json()
    added = await client.post(
        "/api/v1/auth/passkeys",
        json={
            "ceremony": body["ceremony"],
            "credential": key.create(body["options"]),
            "name": name,
        },
    )
    assert added.status_code == 201, added.text
    return added.json()


async def passkey_sign_in(browser: AsyncClient, key: FakeAuthenticator) -> int:
    options = (await browser.post("/api/v1/auth/passkeys/login/options")).json()
    answer = await browser.post(
        "/api/v1/auth/passkeys/login",
        json={"ceremony": options["ceremony"], "credential": key.get(options["options"])},
    )
    if answer.status_code == 204:
        browser.headers["X-CSRF-Token"] = browser.cookies[CSRF_COOKIE]
    return answer.status_code


async def test_a_passkey_from_account_signs_in_and_confirms_changes(
    make_organization, make_user, signed_in, browser: AsyncClient
) -> None:
    org = await make_organization("Acme")
    user_id = await make_user(org, roles=["recruiter"], password_hash=hash_password(PASSPHRASE))
    account = await signed_in(org, user_id)
    key = FakeAuthenticator(origin=ORIGIN)
    added = await add_passkey(account, key)
    assert added["name"] == "Laptop" and added["synced"] is False
    listed = (await account.get("/api/v1/auth/passkeys")).json()
    assert [item["id"] for item in listed] == [added["id"]]
    assert (await account.get("/api/v1/auth/session")).json()["sign_in"]["passkey"] is True
    assert await passkey_sign_in(browser, key) == 204
    assert browser.cookies.get(SESSION_COOKIE)
    session = await browser.get("/api/v1/auth/session")
    assert session.json()["user"]["id"] == str(user_id)
    refused = await browser.delete(f"/api/v1/auth/passkeys/{added['id']}")
    assert refused.json()["code"] == "step-up-required"
    options = (await browser.post("/api/v1/auth/step-up/passkey/options")).json()
    confirmed = await browser.post(
        "/api/v1/auth/step-up/passkey",
        json={"ceremony": options["ceremony"], "credential": key.get(options["options"])},
    )
    assert confirmed.status_code == 204, confirmed.text
    renamed = await browser.patch(f"/api/v1/auth/passkeys/{added['id']}", json={"name": "Phone"})
    assert renamed.json()["name"] == "Phone"
    assert (await browser.delete(f"/api/v1/auth/passkeys/{added['id']}")).status_code == 204
    assert await passkey_sign_in(browser, key) == 401


async def test_refusals(
    make_organization, make_user, signed_in, browser: AsyncClient, api: FastAPI
) -> None:
    org = await make_organization("Acme")
    user_id = await make_user(org, roles=["recruiter"])
    not_confirmed = await signed_in(org, user_id, stepped_up=False)
    refused = await not_confirmed.post("/api/v1/auth/passkeys/registration/options")
    assert refused.json()["code"] == "step-up-required"
    assert await passkey_sign_in(browser, FakeAuthenticator(origin=ORIGIN)) == 401
    options = (await browser.post("/api/v1/auth/passkeys/login/options")).json()
    stale = await browser.post(
        "/api/v1/auth/passkeys/login",
        json={
            "ceremony": "made-up",
            "credential": FakeAuthenticator(origin=ORIGIN).get(options["options"]),
        },
    )
    assert (stale.status_code, stale.json()["code"]) == (400, "passkey-ceremony-expired")
    elsewhere = AsyncClient(
        transport=ASGITransport(app=api, raise_app_exceptions=False),
        base_url=ORIGIN,
        headers={"Origin": "https://evil.example"},
    )
    assert (await elsewhere.post("/api/v1/auth/passkeys/login/options")).status_code == 403
    await elsewhere.aclose()
    no_passkey = await (await signed_in(org, user_id)).post("/api/v1/auth/step-up/passkey/options")
    assert no_passkey.json()["code"] == "no-passkey"


async def test_sso_only_turns_members_passwords_and_passkeys_off(
    make_organization, make_user, signed_in, browser: AsyncClient
) -> None:
    org = await make_organization("Acme")
    admin = await signed_in(
        org, await make_user(org, roles=["org_admin"], password_hash=hash_password(PASSPHRASE))
    )
    member_email = f"member@{org.hex[-10:]}.example.com"
    member_id = await make_user(
        org, email=member_email, roles=["recruiter"], password_hash=hash_password(PASSPHRASE)
    )
    member = await signed_in(org, member_id)
    key = FakeAuthenticator(origin=ORIGIN)
    await add_passkey(member, key)
    early = await admin.put(
        "/api/v1/organization/security", json={"mfa": "optional", "sso_only": True}
    )
    assert (early.status_code, early.json()["code"]) == (409, "sso-not-configured")
    connected = await admin.put(
        "/api/v1/organization/sso/connection",
        json={"provider": "saml", "name": "Acme SAML", "metadata_xml": FakeSamlIdp().metadata()},
    )
    assert connected.status_code == 200, connected.text
    on = await admin.put(
        "/api/v1/organization/security", json={"mfa": "optional", "sso_only": True}
    )
    assert on.json() == {"mfa": "optional", "sso_only": True}
    kept = await admin.put("/api/v1/organization/security", json={"mfa": "admins"})
    assert kept.json() == {"mfa": "admins", "sso_only": True}, "left out means unchanged"
    login = await browser.post(
        "/api/v1/auth/login", json={"email": member_email, "password": PASSPHRASE}
    )
    assert (login.status_code, login.json()["code"]) == (403, "sso-required")
    assert await passkey_sign_in(browser, key) == 403
    sign_in = (await member.get("/api/v1/auth/session")).json()["sign_in"]
    assert sign_in == {"password": False, "sso": False, "passkey": False, "sso_only": True}
    step_up = await member.post("/api/v1/auth/step-up", json={"password": PASSPHRASE})
    assert step_up.json()["code"] == "sso-required"
    admin_view = (await admin.get("/api/v1/auth/session")).json()["sign_in"]
    assert admin_view["password"] is True and admin_view["sso_only"] is False
    assert UUID((await admin.get("/api/v1/auth/session")).json()["user"]["id"])
