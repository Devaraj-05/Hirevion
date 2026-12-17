"""Two-step sign-in over HTTP (D4-1 SP-19, ADR-0086): the second step, set-up at sign-in and in
Account, recovery codes, who must use it, and the organisation's setting."""

import base64
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.auth.cookies import CSRF_COOKIE, SESSION_COOKIE
from hirevion_api.settings import ApiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.mfa import seal_secret
from hirevion_core.identity.passwords import hash_password
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.totp import code_at, generate_secret, step_at
from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
ORIGIN = "https://app.hirevion.localhost"
PASSWORD = "correct horse battery staple"  # noqa: S105 (a test input)
IDENTITY = IdentitySettings(
    hibp_enabled=False,
    web_origin=ORIGIN,
    mfa_key=SecretStr(base64.b64encode(b"a test key, thirty-two bytes!!!!").decode()),
)


@pytest.fixture
def app(app_db: Database, valkey: Redis) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
    )


@pytest.fixture
async def browser(app: FastAPI) -> Callable[[], Awaitable[AsyncClient]]:
    clients: list[AsyncClient] = []

    async def make() -> AsyncClient:
        client = AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        )
        clients.append(client)
        return client

    yield make  # type: ignore[misc]
    for client in clients:
        await client.aclose()


def email() -> str:
    return f"user-{uuid7().hex[-12:]}@acme.example.test"


def code(secret: bytes, offset: int = 0) -> str:
    return code_at(secret, step_at(datetime.now(UTC)) + offset)


def decode(secret: str) -> bytes:
    return base64.b32decode(secret + "=" * (-len(secret) % 8))


def csrf(client: AsyncClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


async def sign_in(client: AsyncClient, address: str) -> Response:
    return await client.post("/api/v1/auth/login", json={"email": address, "password": PASSWORD})


async def challenge(client: AsyncClient, address: str, expected: str = "mfa-required") -> str:
    answer = await sign_in(client, address)
    assert answer.status_code == 401, answer.text
    body = answer.json()
    assert body["code"] == expected
    assert SESSION_COOKIE not in client.cookies
    return str(body["challenge"])


async def second_step(client: AsyncClient, token: str, **given: str) -> Response:
    return await client.post("/api/v1/auth/login/mfa", json={"challenge": token, **given})


async def person(
    make_user, organization: UUID, roles: list[str], address: str | None = None
) -> tuple[UUID, str]:
    address = address or email()
    user = await make_user(
        organization, email=address, password_hash=hash_password(PASSWORD), roles=roles
    )
    return user, address


async def enrol(admin_engine: AsyncEngine, user: UUID) -> bytes:
    """Turns two-step sign-in on for `user`, as if they had set it up, and returns the secret."""
    secret = generate_secret()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET totp_secret = :sealed, totp_enabled_at = now() WHERE id = :id"),
            {"sealed": seal_secret(IDENTITY, user, secret), "id": user},
        )
    return secret


async def set_policy(admin_engine: AsyncEngine, organization: UUID, policy: str) -> None:
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO organization_settings (organization_id, security) "
                "VALUES (:org, jsonb_build_object('mfa', CAST(:policy AS text))) "
                "ON CONFLICT (organization_id) DO UPDATE SET security = EXCLUDED.security"
            ),
            {"org": organization, "policy": policy},
        )


async def signed_in_admin(
    browser, admin_engine: AsyncEngine, make_user, organization: UUID
) -> tuple[AsyncClient, UUID, bytes]:
    user, address = await person(make_user, organization, ["org_admin"])
    secret = await enrol(admin_engine, user)
    client = await browser()
    answer = await second_step(client, await challenge(client, address), code=code(secret))
    assert answer.status_code == 204, answer.text
    return client, user, secret


async def step_up(client: AsyncClient) -> None:
    answer = await client.post(
        "/api/v1/auth/step-up", json={"password": PASSWORD}, headers=csrf(client)
    )
    assert answer.status_code == 204, answer.text


async def audit(admin_engine: AsyncEngine, organization: UUID) -> list[dict[str, Any]]:
    async with admin_engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, details FROM audit_logs WHERE organization_id = :org ORDER BY seq"
            ),
            {"org": organization},
        )
        return [{"action": row.action, "details": row.details} for row in rows]


async def test_a_user_with_two_step_sign_in_gets_a_session_only_after_the_code(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    user, address = await person(make_user, acme, ["recruiter"])
    secret = await enrol(admin_engine, user)
    client = await browser()

    token = await challenge(client, address)
    assert (await client.get("/api/v1/auth/session")).status_code == 401
    wrong = await second_step(
        client, token, code="000000" if code(secret) != "000000" else "111111"
    )
    assert wrong.status_code == 401 and wrong.json()["code"] == "invalid-code"

    answer = await second_step(client, token, code=code(secret))
    assert answer.status_code == 204, answer.text
    assert SESSION_COOKIE in client.cookies and CSRF_COOKIE in client.cookies
    assert (await client.get("/api/v1/auth/session")).json()["user"]["email"] == address

    # The challenge is spent, and the code can't be used again.
    again = await browser()
    used = await second_step(again, token, code=code(secret, 1))
    assert used.status_code == 401 and used.json()["code"] == "mfa-challenge-invalid"
    replay = await second_step(again, await challenge(again, address), code=code(secret))
    assert replay.status_code == 401 and replay.json()["code"] == "invalid-code"

    actions = [entry["action"] for entry in await audit(admin_engine, acme)]
    assert "auth.mfa.failed" in actions
    succeeded = [
        e for e in await audit(admin_engine, acme) if e["action"] == "auth.login.succeeded"
    ]
    assert succeeded[-1]["details"] == {"mfa": "totp"}


async def test_wrong_codes_count_towards_the_lockout(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    user, address = await person(make_user, acme, ["recruiter"])
    secret = await enrol(admin_engine, user)
    client = await browser()
    token = await challenge(client, address)
    right = code(secret)
    wrong = next(c for c in ("123456", "654321", "000000") if c not in {right, code(secret, 1)})
    statuses = [(await second_step(client, token, code=wrong)).status_code for _ in range(5)]
    assert statuses == [401, 401, 401, 401, 429]
    locked = await second_step(client, token, code=code(secret))
    assert locked.status_code == 429 and locked.json()["code"] == "rate-limited"


async def test_an_expired_challenge_is_refused(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    user, address = await person(make_user, acme, ["recruiter"])
    secret = await enrol(admin_engine, user)
    client = await browser()
    token = await challenge(client, address)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE auth_tokens SET expires_at = now() - interval '1 second' "
                "WHERE user_id = :id AND purpose = 'mfa_challenge'"
            ),
            {"id": user},
        )
    answer = await second_step(client, token, code=code(secret))
    assert answer.status_code == 401 and answer.json()["code"] == "mfa-challenge-invalid"
    both = await second_step(client, token, code=code(secret), recovery_code="abcde-fghjk")
    assert both.status_code == 422


async def test_an_admin_without_it_sets_it_up_at_sign_in_and_recovery_codes_work_once(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    _, address = await person(make_user, acme, ["org_admin"])
    client = await browser()
    token = await challenge(client, address, "mfa-enrolment-required")
    # The second step can't be skipped by sending a code before set-up.
    early = await second_step(client, token, code="123456")
    assert early.status_code == 409 and early.json()["code"] == "mfa-enrolment-required"

    setup = await client.post("/api/v1/auth/login/mfa/enrolment", json={"challenge": token})
    assert setup.status_code == 200, setup.text
    body = setup.json()
    assert body["otpauth_uri"].startswith("otpauth://totp/Hirevion:")
    assert body["qr_svg"].startswith("<svg")
    secret = decode(body["secret"])
    # Starting again (a retried request, a second tab) shows the same secret.
    again = await client.post("/api/v1/auth/login/mfa/enrolment", json={"challenge": token})
    assert again.json()["secret"] == body["secret"]

    confirm = "/api/v1/auth/login/mfa/enrolment/confirm"
    bad = await client.post(confirm, json={"challenge": token, "code": "12345"})
    assert bad.status_code == 422
    done = await client.post(confirm, json={"challenge": token, "code": code(secret)})
    assert done.status_code == 200, done.text
    codes = done.json()["recovery_codes"]
    assert len(codes) == 10 and len(set(codes)) == 10
    assert (await client.get("/api/v1/auth/session")).json()["roles"] == ["org_admin"]

    # A recovery code signs in once, and only once.
    other = await browser()
    used = await second_step(other, await challenge(other, address), recovery_code=codes[0].upper())
    assert used.status_code == 204, used.text
    third = await browser()
    again = await second_step(third, await challenge(third, address), recovery_code=codes[0])
    assert again.status_code == 401 and again.json()["code"] == "invalid-code"

    status = (await other.get("/api/v1/auth/mfa")).json()
    assert status == {
        "enabled": True,
        "enabled_at": status["enabled_at"],
        "required": True,
        "recovery_codes_left": 9,
    }
    actions = [entry["action"] for entry in await audit(admin_engine, acme)]
    assert "auth.mfa.enabled" in actions and "auth.mfa.recovery_code_used" in actions


async def test_who_must_use_it_follows_the_organisation_and_the_platform(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    _, address = await person(make_user, acme, ["recruiter"])
    client = await browser()
    assert (await sign_in(client, address)).status_code == 204

    await set_policy(admin_engine, acme, "everyone")
    later = await browser()
    await challenge(later, address, "mfa-enrolment-required")

    _, owner = await person(make_user, PLATFORM_ORGANIZATION_ID, ["super_admin"])
    platform = await browser()
    await challenge(platform, owner, "mfa-enrolment-required")

    await set_policy(admin_engine, acme, "optional")
    _, admin = await person(make_user, acme, ["org_admin"])
    relaxed = await browser()
    assert (await sign_in(relaxed, admin)).status_code == 204


async def test_setting_it_up_in_account_steps_up_and_rotates_the_session(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    _, address = await person(make_user, acme, ["recruiter"])
    client = await browser()
    assert (await sign_in(client, address)).status_code == 204
    status = (await client.get("/api/v1/auth/mfa")).json()
    assert status["enabled"] is False and status["required"] is False

    refused = await client.post("/api/v1/auth/mfa/totp", headers=csrf(client))
    assert refused.status_code == 403 and refused.json()["code"] == "step-up-required"
    await step_up(client)
    setup = await client.post("/api/v1/auth/mfa/totp", headers=csrf(client))
    assert setup.status_code == 200, setup.text
    secret = decode(setup.json()["secret"])

    old_session = client.cookies[SESSION_COOKIE]
    wrong = await client.post(
        "/api/v1/auth/mfa/totp/confirm", json={"code": "12345"}, headers=csrf(client)
    )
    assert wrong.status_code == 422
    done = await client.post(
        "/api/v1/auth/mfa/totp/confirm", json={"code": code(secret)}, headers=csrf(client)
    )
    assert done.status_code == 200, done.text
    first_codes = done.json()["recovery_codes"]
    assert client.cookies[SESSION_COOKIE] != old_session
    stale = await browser()
    stale.cookies.set(SESSION_COOKIE, old_session)
    assert (await stale.get("/api/v1/auth/session")).status_code == 401
    assert (await client.get("/api/v1/auth/mfa")).json()["enabled"] is True

    # Set up twice? No: turn it off first.
    await step_up(client)
    twice = await client.post("/api/v1/auth/mfa/totp", headers=csrf(client))
    assert twice.status_code == 409 and twice.json()["code"] == "mfa-already-enabled"

    # New recovery codes replace the old.
    renewed = await client.post("/api/v1/auth/mfa/recovery-codes", headers=csrf(client))
    assert renewed.status_code == 200, renewed.text
    assert set(renewed.json()["recovery_codes"]).isdisjoint(first_codes)
    other = await browser()
    old_code = await second_step(
        other, await challenge(other, address), recovery_code=first_codes[0]
    )
    assert old_code.status_code == 401

    # A recruiter in an `admins` organisation may turn it off.
    off = await client.delete("/api/v1/auth/mfa/totp", headers=csrf(client))
    assert off.status_code == 204, off.text
    assert (await client.get("/api/v1/auth/mfa")).json()["recovery_codes_left"] == 0
    assert (await sign_in(await browser(), address)).status_code == 204

    actions = [entry["action"] for entry in await audit(admin_engine, acme)]
    for action in ("auth.mfa.enabled", "auth.mfa.recovery_codes_regenerated", "auth.mfa.disabled"):
        assert action in actions


async def test_an_admin_cant_turn_it_off_while_it_is_required(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    client, _, _ = await signed_in_admin(browser, admin_engine, make_user, acme)
    await step_up(client)
    refused = await client.delete("/api/v1/auth/mfa/totp", headers=csrf(client))
    assert refused.status_code == 409 and refused.json()["code"] == "mfa-required"


async def test_the_organisations_setting_is_for_admins_steps_up_and_is_audited(
    browser, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_user
) -> None:
    acme = await make_organization("Acme")
    _, address = await person(make_user, acme, ["recruiter"])
    recruiter = await browser()
    assert (await sign_in(recruiter, address)).status_code == 204
    forbidden = await recruiter.get("/api/v1/organization/security")
    assert forbidden.status_code == 403

    admin, _, _ = await signed_in_admin(browser, admin_engine, make_user, acme)
    assert (await admin.get("/api/v1/organization/security")).json() == {
        "mfa": "admins",
        "sso_only": False,
    }
    stepless = await admin.put(
        "/api/v1/organization/security", json={"mfa": "everyone"}, headers=csrf(admin)
    )
    assert stepless.status_code == 403 and stepless.json()["code"] == "step-up-required"
    await step_up(admin)
    nonsense = await admin.put(
        "/api/v1/organization/security", json={"mfa": "sometimes"}, headers=csrf(admin)
    )
    assert nonsense.status_code == 422
    saved = await admin.put(
        "/api/v1/organization/security", json={"mfa": "everyone"}, headers=csrf(admin)
    )
    assert saved.status_code == 200 and saved.json() == {"mfa": "everyone", "sso_only": False}
    assert (await recruiter.get("/api/v1/auth/mfa")).json()["required"] is True

    changes = [
        e for e in await audit(admin_engine, acme) if e["action"] == "organization.security.updated"
    ]
    assert len(changes) == 1
    assert changes[0]["details"] == {
        "before": {"mfa": "admins", "sso_only": False},
        "after": {"mfa": "everyone", "sso_only": False},
    }
