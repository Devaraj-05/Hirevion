"""Signing in with a SAML 2.0 provider (D4-3, ADR-0100), end to end against an in-process
provider: the AuthnRequest, the answer parked by the ACS and finished in the browser that started
it, provisioning with mapped groups, linking, refusals (wrapping included) and step-up."""

import base64
import copy
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from lxml import etree
from pydantic import SecretStr
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.db.session import Database
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.fake_saml_idp import (
    PERSISTENT,
    SAML,
    SAMLP,
    FakeSamlIdp,
    Request,
    decode,
    encode,
)
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.sessions import SessionContext
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso import (
    SsoOutcome,
    SsoRefused,
    SsoService,
    SsoSignedIn,
    SsoStart,
    SsoSteppedUp,
    acs_uri,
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
OIDC = OidcClient(allow_private=False, transport=FakeIdp().transport())


@dataclass
class Saml:
    organization_id: UUID
    domain: str
    idp: FakeSamlIdp
    service: SsoService
    roles: dict[str, UUID]
    actor: Actor

    def email(self, name: str) -> str:
        return f"{name}@{self.domain}"


@pytest.fixture
def make_saml(
    app_db: Database, valkey: Redis, make_organization: MakeOrganization, make_user
) -> Callable[..., Awaitable[Saml]]:
    async def make(*, jit: bool = True, name: str = "Acme") -> Saml:
        organization_id = await make_organization(name)
        actor = Actor(
            await make_user(organization_id, roles=["org_admin"]),
            organization_id,
            frozenset(permissions_for(["org_admin"])),
        )
        domain = f"saml-{uuid7().hex[-10:]}.example.test"
        idp = FakeSamlIdp()
        async with app_db.tenant(organization_id) as session:
            rows = await session.execute(select(Role.key, Role.id).where(Role.key.is_not(None)))
            roles = {key: role_id for key, role_id in rows}
            await save_connection(
                session,
                actor,
                ConnectionInput(
                    provider="saml",
                    name="Acme SAML",
                    client_id=None,
                    client_secret=None,
                    metadata_xml=idp.metadata(),
                    jit_enabled=jit,
                    role_claim="groups",
                    role_mapping={"hv-admins": roles["org_admin"]},
                ),
                settings=SETTINGS,
                oidc=OIDC,
            )
            claimed = await claim_domain(session, actor, domain)

            async def resolver(name: str) -> list[str]:
                return [claimed.txt_value] if name == claimed.txt_name else []

            await verify_domain(session, actor, claimed.id, resolver=resolver)
        service = SsoService(app_db, valkey, settings=SETTINGS, oidc=OIDC)
        return Saml(organization_id, domain, idp, service, roles, actor)

    return make


async def started(saml: Saml, email: str) -> tuple[SsoStart, Request]:
    start = await saml.service.start(
        email, origin="https://app.hirevion.localhost", next_path="/jobs"
    )
    assert start is not None
    return start, saml.idp.read(start.redirect_url)


def answer(saml: Saml, request: Request, name_id: str, **changes: Any) -> str:
    attributes = changes.pop(
        "attributes", {"groups": ["hv-admins"], "displayName": ["Ada Lovelace"]}
    )
    return saml.idp.post(
        request,
        audience=SETTINGS.saml_entity_id,
        name_id=name_id,
        attributes=attributes,
        **changes,
    )


async def finish(
    saml: Saml,
    start: SsoStart,
    request: Request,
    response: str,
    *,
    binding: str | None = None,
    current: SessionContext | None = None,
) -> SsoOutcome:
    assert await saml.service.park_saml_response(request.relay_state, response)
    return await saml.service.finish_saml(
        state=request.relay_state,
        binding=start.binding if binding is None else binding,
        current=current,
        **WHERE,
    )


async def sign_in(saml: Saml, email: str, **changes: Any) -> SsoOutcome:
    start, request = await started(saml, email)
    return await finish(saml, start, request, answer(saml, request, email, **changes))


async def actions(engine: AsyncEngine, organization_id: UUID) -> list[str]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT action FROM audit_logs WHERE organization_id = :org ORDER BY seq"),
            {"org": organization_id},
        )
        return [row.action for row in rows]


async def test_the_request_names_our_acs_and_entity_on_the_origin_it_came_from(
    make_saml,
) -> None:
    saml = await make_saml()
    _start, request = await started(saml, saml.email("ada"))
    assert request.acs_url == "https://app.hirevion.localhost/api/v1/auth/sso/saml/acs"
    assert request.issuer == SETTINGS.saml_entity_id and request.destination == saml.idp.sso_url
    assert request.force_authn is False
    assert acs_uri(SETTINGS, "http://app.hirevion.localhost:3100").startswith(
        "http://app.hirevion.localhost:3100/"
    )
    assert acs_uri(SETTINGS, "https://evil.example.test") == request.acs_url


async def test_a_new_person_is_provisioned_with_their_mapped_groups(
    make_saml, app_db: Database, admin_engine: AsyncEngine
) -> None:
    saml = await make_saml()
    outcome = await sign_in(saml, saml.email("ada"))
    assert isinstance(outcome, SsoSignedIn) and outcome.next == "/jobs"
    async with app_db.tenant(saml.organization_id) as session:
        user = (await session.scalars(select(User).where(User.email == saml.email("ada")))).one()
        assert (user.name, user.status) == ("Ada Lovelace", "active")
        roles = (
            await session.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id))
        ).all()
        assert list(roles) == [saml.roles["org_admin"]]
        identity = (
            await session.scalars(select(SsoIdentity).where(SsoIdentity.user_id == user.id))
        ).one()
        assert identity.subject == saml.email("ada")
    logged = await actions(admin_engine, saml.organization_id)
    assert "user.provisioned" in logged and "auth.login.succeeded" in logged


async def test_a_returning_person_is_found_by_their_name_id(make_saml) -> None:
    saml = await make_saml()
    email = saml.email("grace")
    start, request = await started(saml, email)
    first = await finish(
        saml,
        start,
        request,
        answer(
            saml,
            request,
            "persistent-7f3a",
            name_id_format=PERSISTENT,
            attributes={"email": [email]},
        ),
    )
    assert isinstance(first, SsoSignedIn)
    start, request = await started(saml, email)
    again = await finish(
        saml,
        start,
        request,
        answer(saml, request, "persistent-7f3a", name_id_format=PERSISTENT, attributes={}),
    )
    assert isinstance(again, SsoSignedIn)
    assert again.login.context.user_id == first.login.context.user_id


async def test_an_answer_is_parked_only_for_a_sign_in_under_way(make_saml) -> None:
    saml = await make_saml()
    assert not await saml.service.park_saml_response("nobody-started-this", "PHg+")
    start, request = await started(saml, saml.email("ada"))
    assert not await saml.service.park_saml_response(request.relay_state, "x" * 400_000)
    signed_in = await finish(saml, start, request, answer(saml, request, saml.email("ada")))
    assert isinstance(signed_in, SsoSignedIn)


async def test_another_browser_cannot_finish_and_the_state_is_single_use(
    make_saml, admin_engine: AsyncEngine
) -> None:
    saml = await make_saml()
    email = saml.email("ada")
    start, request = await started(saml, email)
    refused = await finish(
        saml, start, request, answer(saml, request, email), binding="another-browser"
    )
    assert refused == SsoRefused("failed", "/jobs")
    assert "auth.sso.failed" in await actions(admin_engine, saml.organization_id)
    # The flow is gone: the same answer can't be brought back.
    again = await saml.service.finish_saml(
        state=request.relay_state, binding=start.binding, current=None, **WHERE
    )
    assert again == SsoRefused("expired", "/")


async def test_a_used_assertion_is_refused_even_if_its_flow_came_back(
    make_saml, valkey: Redis
) -> None:
    saml = await make_saml()
    email = saml.email("ada")
    start, request = await started(saml, email)
    [flow_key] = await valkey.keys("sso:flow:*")
    flow_value = await valkey.get(flow_key)
    assert flow_value is not None
    response = answer(saml, request, email)
    assert isinstance(await finish(saml, start, request, response), SsoSignedIn)
    await valkey.set(flow_key, flow_value, ex=60)  # as if the state had been taken twice
    assert await finish(saml, start, request, response) == SsoRefused("failed", "/jobs")


def wrapped(response: str) -> str:
    """XSW: the signed original moved into Extensions, a forged assertion read in its place."""
    root = decode(response)
    original = root.find(f"{{{SAML}}}Assertion")
    assert original is not None
    forged = copy.deepcopy(original)
    name = forged.find(f".//{{{SAML}}}NameID")
    assert name is not None
    name.text = "boss@example.test"
    extensions = etree.Element(f"{{{SAMLP}}}Extensions")
    extensions.append(original)
    root.insert(1, extensions)
    root.append(forged)
    return encode(root)


async def test_refusals_say_why_and_are_audited(make_saml, admin_engine: AsyncEngine) -> None:
    saml = await make_saml()
    email = saml.email("ada")
    start, request = await started(saml, email)
    assert await finish(saml, start, request, wrapped(answer(saml, request, email))) == SsoRefused(
        "failed", "/jobs"
    )
    start, request = await started(saml, email)
    denied = answer(
        saml,
        request,
        email,
        status="urn:oasis:names:tc:SAML:2.0:status:Responder",
        second_status="urn:oasis:names:tc:SAML:2.0:status:RequestDenied",
    )
    assert await finish(saml, start, request, denied) == SsoRefused("cancelled", "/jobs")
    start, request = await started(saml, email)
    other = await make_saml(name="Globex")  # another organisation's provider signs it
    _other_start, other_request = await started(other, other.email("ada"))
    forged = other.idp.post(
        Request(request.id, request.acs_url, request.relay_state, False, "", ""),
        audience=SETTINGS.saml_entity_id,
        name_id=email,
    )
    assert await finish(saml, start, request, forged) == SsoRefused("failed", "/jobs")
    assert other_request.id != request.id
    async with admin_engine.connect() as conn:
        reasons = [
            json.loads(row.details)["why"] if isinstance(row.details, str) else row.details["why"]
            for row in await conn.execute(
                text(
                    "SELECT details FROM audit_logs WHERE organization_id = :org "
                    "AND action = 'auth.sso.failed' ORDER BY seq"
                ),
                {"org": saml.organization_id},
            )
        ]
    assert len(reasons) == 3 and all(reasons)


async def test_without_provisioning_an_unknown_person_has_no_account(make_saml) -> None:
    saml = await make_saml(jit=False)
    assert await sign_in(saml, saml.email("nobody")) == SsoRefused("no-account", "/jobs")


async def test_step_up_asks_the_provider_to_sign_the_person_in_again(make_saml) -> None:
    saml = await make_saml()
    email = saml.email("ada")
    signed_in = await sign_in(saml, email)
    assert isinstance(signed_in, SsoSignedIn)
    context = signed_in.login.context

    async def step_up(**changes: Any) -> SsoOutcome:
        start = await saml.service.start_step_up(context, origin=None, next_path="/recruiters")
        assert start is not None
        request = saml.idp.read(start.redirect_url)
        assert request.force_authn is True
        return await finish(
            saml, start, request, answer(saml, request, email, **changes), current=context
        )

    stale = datetime.now(UTC) - timedelta(minutes=30)
    assert await step_up(authn_instant=stale) == SsoRefused("failed", "/recruiters", step_up=True)
    assert await step_up() == SsoSteppedUp("/recruiters")


async def test_a_connection_switched_mid_sign_in_refuses_the_answer(
    make_saml, app_db: Database
) -> None:
    saml = await make_saml()
    email = saml.email("ada")
    start, request = await started(saml, email)
    idp = FakeIdp()
    async with app_db.tenant(saml.organization_id) as session:
        await save_connection(
            session,
            saml.actor,
            ConnectionInput(
                provider="oidc",
                name="Acme sign-in",
                client_id=idp.client_id,
                client_secret=idp.client_secret,
                issuer=idp.issuer,
            ),
            settings=SETTINGS,
            oidc=OidcClient(allow_private=False, transport=idp.transport()),
        )
    assert await finish(saml, start, request, answer(saml, request, email)) == SsoRefused(
        "failed", "/jobs"
    )
