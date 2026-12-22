"""Signing in with an organisation's identity provider (D4-2, ADR-0087), end to end against an
in-process provider: discovery by domain, the single-use and browser-bound state, matching and
provisioning accounts, every refusal, and step-up."""

import base64
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.db.session import Database
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.scim import users as scim_users
from hirevion_core.identity.scim.context import ScimContext
from hirevion_core.identity.sessions import SessionContext, resolve_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso import (
    SsoOutcome,
    SsoRefused,
    SsoService,
    SsoSignedIn,
    SsoSteppedUp,
    callback_uri,
    safe_next,
)
from hirevion_core.identity.sso_config import (
    ConnectionInput,
    claim_domain,
    save_connection,
    verify_domain,
)
from hirevion_core.ids import uuid7
from hirevion_core.models import Role, SsoIdentity, User, UserRole

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(
    web_origin="https://app.hirevion.localhost",
    sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()),
    sso_extra_origins="http://app.hirevion.localhost:3100",
)
WHERE = {"ip": "203.0.113.7", "user_agent": "Test browser"}


@dataclass
class Sso:
    organization_id: UUID
    domain: str
    idp: FakeIdp
    service: SsoService
    roles: dict[str, UUID]

    def email(self, name: str) -> str:
        return f"{name}@{self.domain}"


async def _role_ids(db: Database, organization_id: UUID) -> dict[str, UUID]:
    async with db.tenant(organization_id) as session:
        rows = await session.execute(select(Role.key, Role.id).where(Role.key.is_not(None)))
        return {key: role_id for key, role_id in rows}


@pytest.fixture
def make_sso(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_user
) -> Callable[..., Awaitable[Sso]]:
    async def make(*, jit: bool = True, name: str = "Acme", idp: FakeIdp | None = None) -> Sso:
        organization_id = await make_organization(name)
        actor = Actor(
            await make_user(organization_id, roles=["org_admin"]),
            organization_id,
            frozenset(permissions_for(["org_admin"])),
        )
        domain = f"sso-{uuid7().hex[-10:]}.example.test"
        idp = idp or FakeIdp()
        oidc = OidcClient(allow_private=False, transport=idp.transport())
        roles = await _role_ids(app_db, organization_id)
        async with app_db.tenant(organization_id) as session:
            await save_connection(
                session,
                actor,
                ConnectionInput(
                    provider="oidc",
                    name="Acme sign-in",
                    client_id=idp.client_id,
                    client_secret=idp.client_secret,
                    issuer=idp.issuer,
                    jit_enabled=jit,
                    role_claim="groups",
                    role_mapping={"hv-admins": roles["org_admin"]},
                ),
                settings=SETTINGS,
                oidc=oidc,
            )
            claimed = await claim_domain(session, actor, domain)

            async def resolver(name: str) -> list[str]:
                return [claimed.txt_value] if name == claimed.txt_name else []

            await verify_domain(session, actor, claimed.id, resolver=resolver)
        service = SsoService(app_db, valkey, settings=SETTINGS, oidc=oidc)
        return Sso(organization_id, domain, idp, service, roles)

    return make


async def sign_in(
    sso: Sso,
    email: str | None,
    *,
    binding: str | None = None,
    error: str | None = None,
    issuer: str | None = None,
    **claims: Any,
) -> SsoOutcome:
    started = await sso.service.start(
        email or sso.email("someone"), origin="https://app.hirevion.localhost", next_path="/jobs"
    )
    assert started is not None
    code, state = sso.idp.authorize(started.redirect_url, sso.idp.claims(email=email, **claims))
    return await sso.service.finish(
        state=state,
        code=None if error else code,
        error=error,
        issuer=issuer,
        binding=started.binding if binding is None else binding,
        current=None,
        **WHERE,
    )


async def account(db: Database, organization_id: UUID, email: str) -> tuple[User, list[str]]:
    async with db.tenant(organization_id) as session:
        user = (await session.scalars(select(User).where(User.email == email))).one()
        keys = (
            await session.scalars(
                select(Role.key)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
            )
        ).all()
        return user, sorted(key for key in keys if key)


async def actions(engine: AsyncEngine, organization_id: UUID) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT action FROM audit_logs WHERE organization_id = :org ORDER BY seq"),
            {"org": organization_id},
        )
        return [row.action for row in rows]


async def test_someone_hired_again_signs_in_with_their_new_provider_account(
    app_db: Database, make_sso: Callable[..., Awaitable[Sso]]
) -> None:
    sso = await make_sso()
    email = sso.email("back.again")
    assert isinstance(await sign_in(sso, email, sub="first-account"), SsoSignedIn)
    first, _ = await account(app_db, sso.organization_id, email)

    # They leave: the provider deletes them. Later it creates them anew, with another `sub`.
    scim = ScimContext(sso.organization_id, uuid7(), "https://app.example.test/scim")
    async with app_db.tenant(sso.organization_id) as session:
        await scim_users.delete_user(session, scim, str(first.id))
    refused = await sign_in(sso, email, sub="first-account")
    assert isinstance(refused, SsoRefused) and refused.reason == "disabled"
    async with app_db.tenant(sso.organization_id) as session:
        await scim_users.create_user(session, scim, {"userName": email})

    assert isinstance(await sign_in(sso, email, sub="second-account"), SsoSignedIn)
    again, _ = await account(app_db, sso.organization_id, email)
    assert (again.id, again.status) == (first.id, "active")
    # The old provider account is no way in any more.
    refused = await sign_in(sso, email, sub="first-account")
    assert isinstance(refused, SsoRefused) and refused.reason == "failed"


def test_next_paths_stay_on_this_site() -> None:
    assert safe_next("/jobs/1?tab=ranking") == "/jobs/1?tab=ranking"
    for unsafe in (
        None,
        "",
        "jobs",
        "//evil.example",
        "/\\evil.example",
        "https://evil.example",
        "/jobs\n",
        "/" + "a" * 600,
    ):
        assert safe_next(unsafe) == "/"


def test_the_callback_uses_a_known_origin_only() -> None:
    assert callback_uri(SETTINGS, "http://app.hirevion.localhost:3100") == (
        "http://app.hirevion.localhost:3100/api/v1/auth/sso/callback"
    )
    for other in (None, "https://evil.example", "https://app.hirevion.localhost.evil.example"):
        assert callback_uri(SETTINGS, other) == (
            "https://app.hirevion.localhost/api/v1/auth/sso/callback"
        )


async def test_discovery_needs_a_verified_domain_with_a_connection(make_sso) -> None:
    sso = await make_sso()
    for email in ("someone@unknown.example.test", "not-an-email", "a@b@" + sso.domain, ""):
        assert await sso.service.start(email, origin=None, next_path=None) is None
    started = await sso.service.start(sso.email("ada").upper(), origin=None, next_path="/jobs")
    assert started is not None
    query = parse_qs(urlsplit(started.redirect_url).query)
    assert query["redirect_uri"] == ["https://app.hirevion.localhost/api/v1/auth/sso/callback"]
    assert query["login_hint"] == [sso.email("ada").upper()]


async def test_a_new_person_is_provisioned_with_mapped_roles(
    make_sso, app_db: Database, admin_engine: AsyncEngine
) -> None:
    sso = await make_sso()
    admin_email = sso.email("grace")
    outcome = await sign_in(sso, admin_email, sub="admin-sub", groups=["hv-admins", "other"])
    assert isinstance(outcome, SsoSignedIn)
    assert outcome.next == "/jobs"
    user, keys = await account(app_db, sso.organization_id, admin_email)
    assert (user.status, user.access_scope, keys) == ("active", "organization", ["org_admin"])
    assert user.name == "Ada Lovelace" and user.password_hash is None

    # No mapped group: the default (Recruiter), who sees only their own jobs.
    recruiter_email = sso.email("linus")
    outcome = await sign_in(
        sso,
        recruiter_email,
        sub="recruiter-sub",
        groups="nobody",
        name=None,
        given_name="Linus",
        family_name="Pauling",
    )
    assert isinstance(outcome, SsoSignedIn)
    user, keys = await account(app_db, sso.organization_id, recruiter_email)
    assert (user.access_scope, keys, user.name) == ("own", ["recruiter"], "Linus Pauling")

    context = await resolve_session(
        app_db, outcome.login.session_token, settings=SETTINGS, now=datetime.now(UTC)
    )
    assert context is not None and context.user_id == user.id
    done = await actions(admin_engine, sso.organization_id)
    assert done.count("user.provisioned") == 2
    assert done.count("auth.login.succeeded") == 2


async def test_a_returning_person_is_found_by_their_provider_account(
    make_sso, app_db: Database
) -> None:
    sso = await make_sso()
    first = await sign_in(sso, sso.email("ada"), sub="ada-sub")
    # Their email changed at the provider: the link, not the email, finds them.
    again = await sign_in(sso, sso.email("ada.lovelace"), sub="ada-sub")
    assert isinstance(first, SsoSignedIn) and isinstance(again, SsoSignedIn)
    assert first.login.context.user_id == again.login.context.user_id
    async with app_db.tenant(sso.organization_id) as session:
        links = (await session.scalars(select(SsoIdentity))).all()
    assert len(links) == 1 and links[0].last_signed_in_at is not None


async def test_an_invited_account_is_activated_and_linked(
    make_sso, make_user, app_db: Database
) -> None:
    sso = await make_sso(jit=False)
    email = sso.email("invited")
    user_id = await make_user(
        sso.organization_id, email=email, status="invited", roles=["recruiter"]
    )
    outcome = await sign_in(sso, email, sub="invited-sub")
    assert isinstance(outcome, SsoSignedIn) and outcome.login.context.user_id == user_id
    user, _ = await account(app_db, sso.organization_id, email)
    assert user.status == "active" and user.email_verified_at is not None


async def test_refusals(
    make_sso, make_user, make_organization: MakeOrganization, admin_engine: AsyncEngine
) -> None:
    sso = await make_sso()
    disabled = sso.email("left")
    await make_user(sso.organization_id, email=disabled, status="disabled")
    elsewhere = sso.email("moved")
    await make_user(await make_organization("Globex"), email=elsewhere)

    cases: list[tuple[str, dict[str, Any], str]] = [
        (disabled, {"sub": "s1"}, "disabled"),
        (elsewhere, {"sub": "s2"}, "no-account"),
        ("someone@unverified.example.test", {"sub": "s3"}, "domain"),
        (sso.email("unverified"), {"sub": "s4", "email_verified": False}, "failed"),
        (sso.email("noemail"), {"sub": "s5", "email": None}, "failed"),
    ]
    for email, claims, reason in cases:
        started = await sso.service.start(sso.email("x"), origin=None, next_path="/jobs")
        assert started is not None
        code, state = sso.idp.authorize(
            started.redirect_url, sso.idp.claims(**{"email": email, **claims})
        )
        outcome = await sso.service.finish(
            state=state, code=code, error=None, binding=started.binding, current=None, **WHERE
        )
        assert outcome == SsoRefused(reason, "/jobs"), email

    no_jit = await make_sso(jit=False, name="Initech")
    assert await sign_in(no_jit, no_jit.email("new"), sub="s6") == SsoRefused("no-account", "/jobs")
    assert (await actions(admin_engine, sso.organization_id)).count("auth.sso.failed") == 5


async def test_the_state_is_single_use_and_bound_to_the_browser(make_sso) -> None:
    sso = await make_sso()
    assert await sign_in(sso, sso.email("ada"), binding="another browser") == SsoRefused(
        "failed", "/jobs"
    )
    assert await sign_in(sso, sso.email("ada"), error="access_denied") == SsoRefused(
        "cancelled", "/jobs"
    )

    started = await sso.service.start(sso.email("ada"), origin=None, next_path="/jobs")
    assert started is not None
    code, state = sso.idp.authorize(started.redirect_url, sso.idp.claims(email=sso.email("ada")))
    first = await sso.service.finish(
        state=state, code=code, error=None, binding=started.binding, current=None, **WHERE
    )
    assert isinstance(first, SsoSignedIn)
    replay = await sso.service.finish(
        state=state, code=code, error=None, binding=started.binding, current=None, **WHERE
    )
    assert replay == SsoRefused("expired", "/")
    unknown = await sso.service.finish(
        state="made-up", code=code, error=None, binding=started.binding, current=None, **WHERE
    )
    assert unknown == SsoRefused("expired", "/")


async def test_a_second_provider_account_cant_take_a_linked_account(make_sso) -> None:
    sso = await make_sso()
    email = sso.email("ada")
    assert isinstance(await sign_in(sso, email, sub="real-ada"), SsoSignedIn)
    assert await sign_in(sso, email, sub="impostor") == SsoRefused("failed", "/jobs")


async def test_a_provider_that_keeps_the_email_and_groups_for_userinfo(
    make_sso, app_db: Database
) -> None:
    """Okta's ID token leaves out what its UserInfo endpoint has (OIDC Core 5.4)."""
    idp = FakeIdp(userinfo={"email": "", "email_verified": True, "groups": ["hv-admins"]})
    sso = await make_sso(idp=idp)
    assert idp.userinfo is not None
    email = idp.userinfo["email"] = sso.email("thin")
    thin = {"email_verified": None, "name": "Thin Token", "sub": "thin-sub"}
    outcome = await sign_in(sso, None, **thin)
    assert isinstance(outcome, SsoSignedIn)
    user, keys = await account(app_db, sso.organization_id, email)
    assert (user.name, keys) == ("Thin Token", ["org_admin"])

    # An address UserInfo doesn't call verified makes no account.
    idp.userinfo = {"email": sso.email("unsure"), "email_verified": False}
    assert await sign_in(sso, None, **{**thin, "sub": "unsure-sub"}) == SsoRefused(
        "failed", "/jobs"
    )
    # Someone already linked needs nothing from it, so its failing doesn't keep them out.
    idp.userinfo = {"sub": "someone-else", "email": sso.email("eve"), "email_verified": True}
    again = await sign_in(sso, None, **thin)
    assert isinstance(again, SsoSignedIn) and again.login.context.user_id == user.id
    # An answer about someone else makes no account either.
    assert await sign_in(sso, None, **{**thin, "sub": "new-sub"}) == SsoRefused("failed", "/jobs")


async def test_an_id_token_with_every_claim_needs_no_userinfo(make_sso) -> None:
    idp = FakeIdp(userinfo={})
    sso = await make_sso(idp=idp)
    assert isinstance(await sign_in(sso, sso.email("ada"), groups=["x"]), SsoSignedIn)
    assert idp.userinfo_requests == []


async def test_an_answer_from_another_provider_is_refused(
    make_sso, admin_engine: AsyncEngine
) -> None:
    """The mix-up attack: each organisation brings its provider, and one of them could pass on
    another's answer. RFC 9207 has the provider name itself beside the code."""
    sso = await make_sso()
    email = sso.email("ada")
    assert await sign_in(sso, email, issuer="https://elsewhere.example.test") == SsoRefused(
        "failed", "/jobs"
    )
    assert sso.idp.token_requests == []  # the code never left Hirevion
    assert isinstance(await sign_in(sso, email, issuer=sso.idp.issuer), SsoSignedIn)
    assert isinstance(await sign_in(sso, email), SsoSignedIn)

    # A provider that says it always names itself has to.
    named = await make_sso(
        name="Named",
        idp=FakeIdp(announces={"authorization_response_iss_parameter_supported": True}),
    )
    assert await sign_in(named, named.email("ada")) == SsoRefused("failed", "/jobs")
    assert isinstance(
        await sign_in(named, named.email("ada"), issuer=named.idp.issuer), SsoSignedIn
    )
    # An error is an answer too.
    assert await sign_in(
        named, named.email("ada"), error="access_denied", issuer=named.idp.issuer
    ) == SsoRefused("cancelled", "/jobs")


async def test_step_up_signs_the_person_in_again(make_sso, make_user, app_db: Database) -> None:
    sso = await make_sso()
    signed_in = await sign_in(sso, sso.email("ada"), sub="ada-sub")
    assert isinstance(signed_in, SsoSignedIn)
    context = signed_in.login.context

    async def step_up(current: SessionContext, **claims: Any) -> SsoOutcome:
        started = await sso.service.start_step_up(
            context, origin=None, next_path="/recruiters?invite=1"
        )
        assert started is not None
        query = parse_qs(urlsplit(started.redirect_url).query)
        assert (query["prompt"], query["max_age"]) == (["login"], ["0"])
        code, state = sso.idp.authorize(
            started.redirect_url, sso.idp.claims(**{"sub": "ada-sub", **claims})
        )
        return await sso.service.finish(
            state=state, code=code, error=None, binding=started.binding, current=current, **WHERE
        )

    stale = int(time.time()) - 900
    assert await step_up(context, auth_time=stale) == SsoRefused(
        "failed", "/recruiters?invite=1", step_up=True
    )
    assert isinstance(await step_up(context, sub="someone-else"), SsoRefused)
    other_session = SessionContext(uuid7(), context.user_id, context.organization_id, b"")
    assert isinstance(await step_up(other_session), SsoRefused)

    assert await step_up(context) == SsoSteppedUp("/recruiters?invite=1")
    resolved = await resolve_session(
        app_db, signed_in.login.session_token, settings=SETTINGS, now=datetime.now(UTC)
    )
    assert resolved is not None and resolved.stepped_up_at is not None
    assert await sso.service.has_sso(context)

    # Someone who signs in with a password only has nothing to step up with.
    password_user = await make_user(sso.organization_id)
    plain = SessionContext(uuid7(), password_user, sso.organization_id, b"")
    assert await sso.service.start_step_up(plain, origin=None, next_path="/") is None
    assert not await sso.service.has_sso(plain)
