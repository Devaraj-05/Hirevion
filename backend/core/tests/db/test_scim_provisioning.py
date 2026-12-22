"""SCIM 2.0 provisioning in the database (D4-4 SP-19, ADR-0101): accounts created, matched,
changed, disabled, deleted and revived; groups giving roles through the SSO mapping; the
organisation's token."""

import base64
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core import api_keys
from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Refused
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.fake_idp import FakeIdp
from hirevion_core.identity.fake_saml_idp import FakeSamlIdp
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.scim import groups, token, users
from hirevion_core.identity.scim.context import ScimContext
from hirevion_core.identity.scim.errors import ScimError
from hirevion_core.identity.scim.filters import parse_attribute_list
from hirevion_core.identity.sessions import create_session
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity.sso_config import ConnectionInput, save_connection
from hirevion_core.ids import uuid7
from hirevion_core.models import MfaRecoveryCode, Passkey, Role, User, UserRole, WebSession

pytestmark = pytest.mark.db

BASE = "https://app.example.test/api/v1/scim/v2"
SETTINGS = IdentitySettings(sso_key=SecretStr(base64.b64encode(os.urandom(32)).decode()))
OIDC = OidcClient(allow_private=False, transport=FakeIdp().transport())
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"


@dataclass(frozen=True)
class Org:
    id: UUID
    admin_id: UUID
    context: ScimContext
    roles: dict[str, UUID]

    @property
    def domain(self) -> str:
        """Emails are unique on the platform, so each test organisation has its own domain."""
        return f"{self.id.hex[-10:]}.example.com"

    @property
    def admin(self) -> Actor:
        return Actor(self.admin_id, self.id, frozenset(permissions_for(["org_admin"])))


@pytest.fixture
async def acme(app_db: Database, make_organization: Callable[[str], Awaitable[UUID]], make_user):
    org = await make_organization("Acme")
    admin_id = await make_user(org, email=f"admin-{org.hex[-8:]}@acme.test", roles=["org_admin"])
    async with app_db.tenant(org) as session:
        roles = {key: id_ for key, id_ in (await session.execute(select(Role.key, Role.id))).all()}
    return Org(org, admin_id, ScimContext(org, uuid7(), BASE), roles)


def person(user_name: str, email: str | None = None, **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
        "userName": user_name,
        "name": {"givenName": "Barbara", "familyName": "Jensen"},
        **extra,
    }
    if email:
        body["emails"] = [{"value": email, "type": "work", "primary": True}]
    return body


def patch(*operations: dict[str, Any]) -> dict[str, Any]:
    return {"schemas": [PATCH], "Operations": list(operations)}


async def listed(app_db: Database, org: Org, filter_text: str | None = None) -> list[str]:
    async with app_db.tenant(org.id) as session:
        found = await users.list_users(
            session,
            org.context,
            filter_text=filter_text,
            start=1,
            count=200,
            attributes=[],
            excluded=[],
        )
    return [resource["userName"] for resource in found["Resources"]]


async def account(app_db: Database, org: Org, user_id: str) -> tuple[User, set[str]]:
    async with app_db.tenant(org.id) as session:
        user = await session.get_one(User, UUID(user_id))
        keys = set(
            (
                await session.scalars(
                    select(Role.key)
                    .join(UserRole, UserRole.role_id == Role.id)
                    .where(UserRole.user_id == user.id)
                )
            ).all()
        )
    return user, {key for key in keys if key}


async def test_a_new_account_is_invited_with_the_default_role(app_db: Database, acme: Org) -> None:
    async with app_db.tenant(acme.id) as session:
        created = await users.create_user(
            session, acme.context, person("bjensen", f"BJensen@{acme.domain}", externalId="E-1")
        )
    assert created["userName"] == "bjensen" and created["externalId"] == "E-1"
    assert created["emails"] == [
        {"value": f"BJensen@{acme.domain}", "type": "work", "primary": True}
    ]
    assert created["name"] == {"givenName": "Barbara", "familyName": "Jensen"}
    assert "active" not in created, "the provider didn't say"
    assert created["meta"]["location"] == f"{BASE}/Users/{created['id']}"
    user, roles = await account(app_db, acme, created["id"])
    assert (user.email, user.name, user.status) == (
        f"bjensen@{acme.domain}",
        "Barbara Jensen",
        "invited",
    )
    assert roles == {"recruiter"}


async def test_filters_find_accounts_scim_never_touched_by_their_email(
    app_db: Database, acme: Org
) -> None:
    async with app_db.tenant(acme.id) as session:
        await users.create_user(session, acme.context, person("bjensen", f"b@{acme.domain}"))
    admin_email = f"admin-{acme.id.hex[-8:]}@acme.test"
    assert await listed(app_db, acme) == [admin_email, "bjensen"]
    assert await listed(app_db, acme, f'userName eq "{admin_email.upper()}"') == [admin_email]
    assert await listed(app_db, acme, 'userName eq "BJENSEN"') == ["bjensen"]
    assert await listed(app_db, acme, 'emails[type eq "work" and value co "EXAMPLE"]') == [
        "bjensen"
    ]
    assert await listed(app_db, acme, f'emails.value eq "{admin_email}"') == [admin_email]
    assert await listed(app_db, acme, 'name.familyName sw "jen"') == ["bjensen"]
    assert await listed(app_db, acme, "active pr") == [admin_email]
    assert await listed(app_db, acme, 'not (userName eq "bjensen")') == [admin_email]
    assert await listed(app_db, acme, 'externalId eq "x" or displayName pr') == [admin_email]
    assert await listed(app_db, acme, 'meta.created gt "2000-01-01T00:00:00Z"') == [
        admin_email,
        "bjensen",
    ]
    with pytest.raises(ScimError, match="title"):
        await listed(app_db, acme, 'title eq "x"')


async def test_paging_and_projections(app_db: Database, acme: Org) -> None:
    async with app_db.tenant(acme.id) as session:
        for number in range(3):
            await users.create_user(
                session, acme.context, person(f"u{number}", f"u{number}@x.test")
            )
        page = await users.list_users(
            session,
            acme.context,
            filter_text=None,
            start=2,
            count=2,
            attributes=parse_attribute_list("userName"),
            excluded=[],
        )
    assert (page["totalResults"], page["startIndex"], page["itemsPerPage"]) == (4, 2, 2)
    assert [set(resource) for resource in page["Resources"]] == [{"schemas", "id", "userName"}] * 2


async def test_names_and_emails_are_unique(
    app_db: Database, acme: Org, make_organization, make_user, admin_engine: AsyncEngine
) -> None:
    other = await make_organization("Globex")
    await make_user(other, email="taken@globex.test")
    async with admin_engine.begin() as connection:
        await connection.execute(
            text(
                "INSERT INTO verified_domains (id, organization_id, domain, verification_token, "
                "verified_at) VALUES (:id, :org, 'globex.example', 'token', now())"
            ),
            {"id": uuid7(), "org": other},
        )
    async with app_db.tenant(acme.id) as session:
        await users.create_user(session, acme.context, person("bjensen", f"b@{acme.domain}"))
    for body, status, kind in (
        (person("BJENSEN", f"other@{acme.domain}"), 409, "uniqueness"),
        (person("someone", f"B@{acme.domain}"), 409, "uniqueness"),
        (person("someone", "taken@globex.test"), 409, "uniqueness"),
        (person("someone", "new@globex.example"), 400, "invalidValue"),
        (person("someone"), 400, "invalidValue"),
        (person("someone", "not-an-email"), 400, "invalidValue"),
    ):
        with pytest.raises(ScimError) as caught:
            async with app_db.tenant(acme.id) as session:
                await users.create_user(session, acme.context, body)
        assert (caught.value.status, caught.value.scim_type) == (status, kind), body
    async with app_db.tenant(acme.id) as session:
        named = await users.create_user(session, acme.context, person(f"c@{acme.domain}"))
    assert named["userName"] == f"c@{acme.domain}" and "emails" not in named


async def test_disabling_ends_sessions_and_keeps_the_last_admin(
    app_db: Database, acme: Org
) -> None:
    async with app_db.tenant(acme.id) as session:
        created = await users.create_user(
            session, acme.context, person("bjensen", f"b@{acme.domain}")
        )
        await create_session(
            session,
            user_id=UUID(created["id"]),
            organization_id=acme.id,
            ip=None,
            user_agent=None,
            settings=SETTINGS,
            now=datetime.now(UTC),
        )
    async with app_db.tenant(acme.id) as session:
        off = await users.patch_user(
            session,
            acme.context,
            created["id"],
            patch({"op": "Replace", "path": "active", "value": "False"}),
        )
    assert off["active"] is False
    user, _ = await account(app_db, acme, created["id"])
    assert user.status == "disabled"
    async with app_db.tenant(acme.id) as session:
        live = await session.scalars(
            select(WebSession).where(WebSession.user_id == user.id, WebSession.revoked_at.is_(None))
        )
        assert live.all() == []
        on = await users.patch_user(
            session,
            acme.context,
            created["id"],
            patch({"op": "replace", "value": {"active": True}}),
        )
    assert on["active"] is True
    assert (await account(app_db, acme, created["id"]))[0].status == "invited"
    with pytest.raises(Conflict, match="last-admin"):
        async with app_db.tenant(acme.id) as session:
            await users.patch_user(
                session,
                acme.context,
                str(acme.admin_id),
                patch({"op": "replace", "path": "active", "value": False}),
            )


async def test_replace_and_entra_style_patch(app_db: Database, acme: Org) -> None:
    async with app_db.tenant(acme.id) as session:
        created = await users.create_user(
            session, acme.context, person("bjensen", f"b@{acme.domain}", displayName="Babs")
        )
        replaced = await users.replace_user(
            session,
            acme.context,
            created["id"],
            {
                "userName": "bjensen",
                "emails": [{"value": f"barbara@{acme.domain}", "type": "work"}],
                "active": True,
            },
        )
    assert "name" not in replaced and "displayName" not in replaced
    assert replaced["active"] is True
    user, _ = await account(app_db, acme, created["id"])
    assert (user.email, user.name, user.email_verified_at) == (
        f"barbara@{acme.domain}",
        "barbara",
        None,
    )
    async with app_db.tenant(acme.id) as session:
        patched = await users.patch_user(
            session,
            acme.context,
            created["id"],
            patch(
                {
                    "op": "Replace",
                    "value": {
                        'emails[type eq "work"].value': f"bj@{acme.domain}",
                        "name.givenName": "Barb",
                        "displayName": "Barb J",
                    },
                }
            ),
        )
    assert patched["emails"][-1] == {"type": "work", "value": f"bj@{acme.domain}"}
    assert patched["name"] == {"givenName": "Barb"} and patched["displayName"] == "Barb J"
    with pytest.raises(ScimError) as caught:
        async with app_db.tenant(acme.id) as session:
            await users.patch_user(
                session, acme.context, created["id"], patch({"op": "remove", "path": "userName"})
            )
    assert caught.value.scim_type == "mutability"


async def test_delete_hides_the_account_and_a_post_revives_it(app_db: Database, acme: Org) -> None:
    async with app_db.tenant(acme.id) as session:
        created = await users.create_user(
            session, acme.context, person("bjensen", f"b@{acme.domain}")
        )
        await session.execute(
            text("INSERT INTO user_roles (organization_id, user_id, role_id) VALUES (:o, :u, :r)"),
            {"o": acme.id, "u": UUID(created["id"]), "r": acme.roles["org_admin"]},
        )
    async with app_db.tenant(acme.id) as session:
        await users.delete_user(session, acme.context, created["id"])
    assert (await account(app_db, acme, created["id"]))[0].status == "disabled"
    assert await listed(app_db, acme, 'userName eq "bjensen"') == []
    for call in (
        lambda s: users.get_user(s, acme.context, created["id"], attributes=[], excluded=[]),
        lambda s: users.delete_user(s, acme.context, created["id"]),
        lambda s: users.patch_user(
            s, acme.context, "not-a-uuid", patch({"op": "remove", "path": "x"})
        ),
    ):
        with pytest.raises(ScimError) as caught:
            async with app_db.tenant(acme.id) as session:
                await call(session)
        assert caught.value.status == 404
    async with app_db.tenant(acme.id) as session:
        revived = await users.create_user(
            session, acme.context, person("bjensen2", f"B@{acme.domain}", active=True)
        )
    assert revived["id"] == created["id"] and revived["userName"] == "bjensen2"
    user, roles = await account(app_db, acme, created["id"])
    assert (user.status, roles) == ("invited", {"recruiter"})


async def test_a_revived_account_keeps_no_way_in_from_before(app_db: Database, acme: Org) -> None:
    """The address may be another person's by then: whoever had the account knows its password."""
    async with app_db.tenant(acme.id) as session:
        created = await users.create_user(session, acme.context, person("jo", f"jo@{acme.domain}"))
        user = await session.get_one(User, UUID(created["id"]))
        user.status, user.email_verified_at = "active", datetime.now(UTC)
        user.password_hash, user.totp_secret = "a-hash", b"a-sealed-secret"
        user.totp_enabled_at = datetime.now(UTC)
        ids = {"organization_id": acme.id, "user_id": user.id}
        session.add(MfaRecoveryCode(**ids, code_hash=os.urandom(32)))
        session.add(
            Passkey(
                **ids,
                credential_id=os.urandom(16),
                public_key=b"a-key",
                name="Laptop",
                device_type="single_device",
            )
        )
    async with app_db.tenant(acme.id) as session:
        await users.delete_user(session, acme.context, created["id"])
    async with app_db.tenant(acme.id) as session:
        await users.create_user(session, acme.context, person("jo", f"jo@{acme.domain}"))
    revived, _ = await account(app_db, acme, created["id"])
    assert (revived.status, revived.email_verified_at) == ("invited", None)
    assert (revived.password_hash, revived.totp_secret, revived.totp_enabled_at) == (None,) * 3
    async with app_db.tenant(acme.id) as session:
        for model in (MfaRecoveryCode, Passkey):
            left = await session.scalars(select(model.id).where(model.user_id == revived.id))
            assert left.all() == []


async def mapped_connection(app_db: Database, org: Org, mapping: dict[str, str]) -> None:
    async with app_db.tenant(org.id) as session:
        await save_connection(
            session,
            org.admin,
            ConnectionInput(
                provider="saml",
                name="Acme SAML",
                client_id=None,
                client_secret=None,
                metadata_xml=FakeSamlIdp().metadata(),
                role_claim="groups",
                role_mapping={key: org.roles[role] for key, role in mapping.items()},
                default_role_id=org.roles["interviewer"],
            ),
            settings=SETTINGS,
            oidc=OIDC,
        )


async def test_mapped_groups_give_their_members_roles(app_db: Database, acme: Org) -> None:
    await mapped_connection(
        app_db, acme, {"Hirevion Admins": "org_admin", "0c4d-entra-object": "hiring_manager"}
    )
    async with app_db.tenant(acme.id) as session:
        bj = (await users.create_user(session, acme.context, person("bj", f"bj@{acme.domain}")))[
            "id"
        ]
        jo = (await users.create_user(session, acme.context, person("jo", f"jo@{acme.domain}")))[
            "id"
        ]
    assert (await account(app_db, acme, bj))[1] == {"interviewer"}, "the connection's default"
    async with app_db.tenant(acme.id) as session:
        admins = await groups.create_group(
            session,
            acme.context,
            {"displayName": "hirevion admins", "members": [{"value": bj}, {"value": jo}]},
        )
        managers = await groups.create_group(
            session, acme.context, {"displayName": "Managers", "externalId": "0c4d-entra-object"}
        )
        await groups.patch_group(
            session,
            acme.context,
            managers["id"],
            patch({"op": "Add", "path": "members", "value": [{"value": jo}]}),
        )
    assert [member["value"] for member in admins["members"]] == [bj, jo]
    assert (await account(app_db, acme, bj))[1] == {"org_admin"}
    assert (await account(app_db, acme, jo))[1] == {"org_admin", "hiring_manager"}
    async with app_db.tenant(acme.id) as session:
        await groups.patch_group(
            session,
            acme.context,
            admins["id"],
            patch({"op": "remove", "path": f'members[value eq "{jo}"]'}),
        )
        found = await users.get_user(session, acme.context, jo, attributes=[], excluded=[])
    assert [group["display"] for group in found["groups"]] == ["Managers"]
    assert (await account(app_db, acme, jo))[1] == {"hiring_manager"}
    async with app_db.tenant(acme.id) as session:
        await groups.replace_group(
            session, acme.context, admins["id"], {"displayName": "Former admins"}
        )
    assert (await account(app_db, acme, bj))[1] == {"interviewer"}, "back to the default"
    async with app_db.tenant(acme.id) as session:
        await groups.delete_group(session, acme.context, managers["id"])
    assert (await account(app_db, acme, jo))[1] == {"interviewer"}


async def test_a_new_mapping_gives_the_groups_members_their_roles(
    app_db: Database, acme: Org
) -> None:
    async with app_db.tenant(acme.id) as session:
        bj = (await users.create_user(session, acme.context, person("bj", f"bj@{acme.domain}")))[
            "id"
        ]
        await groups.create_group(
            session, acme.context, {"displayName": "Sales", "members": [{"value": bj}]}
        )
    assert (await account(app_db, acme, bj))[1] == {"recruiter"}, "no mapping: untouched"
    await mapped_connection(app_db, acme, {"sales": "hiring_manager"})
    assert (await account(app_db, acme, bj))[1] == {"hiring_manager"}
    await mapped_connection(app_db, acme, {})
    assert (await account(app_db, acme, bj))[1] == {"interviewer"}


async def test_groups_hold_accounts_with_unique_names(app_db: Database, acme: Org) -> None:
    async with app_db.tenant(acme.id) as session:
        await groups.create_group(session, acme.context, {"displayName": "Sales"})
    for body, status in (
        ({"displayName": "SALES"}, 409),
        ({"displayName": "X", "members": [{"value": str(uuid7())}]}, 400),
        ({"displayName": "Y", "members": [{"value": str(acme.admin_id), "type": "Group"}]}, 400),
        ({"members": []}, 400),
    ):
        with pytest.raises(ScimError) as caught:
            async with app_db.tenant(acme.id) as session:
                await groups.create_group(session, acme.context, body)
        assert caught.value.status == status, body
    async with app_db.tenant(acme.id) as session:
        found = await groups.list_groups(
            session,
            acme.context,
            filter_text='displayName eq "sales"',
            start=1,
            count=10,
            attributes=[],
            excluded=parse_attribute_list("members"),
        )
    assert [group["displayName"] for group in found["Resources"]] == ["Sales"]


async def test_the_last_admin_keeps_the_role_a_group_gave(app_db: Database, acme: Org) -> None:
    await mapped_connection(app_db, acme, {"Admins": "org_admin"})
    async with app_db.tenant(acme.id) as session:
        admins = await groups.create_group(
            session,
            acme.context,
            {"displayName": "Admins", "members": [{"value": str(acme.admin_id)}]},
        )
    with pytest.raises(Conflict, match="last-admin"):
        async with app_db.tenant(acme.id) as session:
            await groups.patch_group(
                session, acme.context, admins["id"], patch({"op": "remove", "path": "members"})
            )


async def test_only_an_organisation_admin_issues_the_token(
    app_db: Database, acme: Org, make_user
) -> None:
    recruiter = Actor(
        await make_user(acme.id, roles=["recruiter"]),
        acme.id,
        frozenset(permissions_for(["recruiter"])) | {"admin.security.manage"},
    )
    with pytest.raises(Refused, match="escalation"):
        async with app_db.tenant(acme.id) as session:
            await token.issue_token(session, recruiter)
    platform = Actor(uuid7(), PLATFORM_ORGANIZATION_ID, frozenset(permissions_for(["super_admin"])))
    with pytest.raises(Refused, match="scim-platform"):
        async with app_db.tenant(acme.id) as session:
            await token.issue_token(session, platform)
    async with app_db.tenant(acme.id) as session:
        first = await token.issue_token(session, acme.admin)
        second = await token.issue_token(session, acme.admin)
        live = await token.current_token(session)
    assert live is not None and live.id == second.row.id and live.scopes == ["scim"]
    async with app_db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        assert await api_keys.authenticate(session, first.key) is None
        principal = await api_keys.authenticate(session, second.key)
    assert principal is not None and principal.scopes == frozenset({"scim"})
    async with app_db.tenant(acme.id) as session:
        assert await token.revoke_token(session, acme.admin) == 1
        assert await token.current_token(session) is None
    with pytest.raises(Exception, match="scopes"):
        async with app_db.tenant(acme.id) as session:
            await api_keys.create_key(
                session, acme.admin, name="sneaky", scopes=["scim"], expires_at=None
            )
