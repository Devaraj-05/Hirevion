"""Every SCIM request Microsoft and Okta document, replayed as written against the API (ADR-0135).

A live Entra ID or Okta tenant is the owner's to try; what those services send is public, so it is
checked here. Each test names the page its requests come from. Bodies are the documents' own, with
only the ids and the email domain changed to the test's.

- Entra ID, "Tutorial: Develop and plan provisioning for a SCIM endpoint in Microsoft Entra ID":
  https://learn.microsoft.com/entra/identity/app-provisioning/use-scim-to-provision-users-and-groups
- Entra ID, "Known issues and resolutions with SCIM 2.0 protocol compliance" (what it sends today,
  and with the `aadOptscim062020` flag):
  https://learn.microsoft.com/entra/identity/app-provisioning/application-provisioning-config-problem-scim-compatibility
- Entra ID, "Tutorial: Validate a SCIM endpoint" (the SCIM Validator's checks):
  https://learn.microsoft.com/entra/identity/app-provisioning/scim-validator-tutorial
- Okta, "SCIM 2.0": https://developer.okta.com/docs/api/openapi/okta-scim/guides/scim-20/
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select

from hirevion_core.db.session import Database
from hirevion_core.models import Role, User, UserRole

pytestmark = pytest.mark.db

SCIM = "/api/v1/scim/v2"
MEDIA = "application/scim+json"
USER = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP = "urn:ietf:params:scim:schemas:core:2.0:Group"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
LIST = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"


class Provider:
    """The organisation as its identity provider reaches it: over SCIM, with its token."""

    def __init__(self, org: UUID, scim: AsyncClient, db: Database) -> None:
        self.org, self.scim, self.db = org, scim, db
        self.domain = f"{org.hex[-10:]}.example.com"

    async def send(
        self, method: str, path: str, status: int, body: Any = None, **query: Any
    ) -> dict[str, Any]:
        response = await self.scim.request(
            method,
            f"{SCIM}{path}",
            json=body,
            params=query or None,
            headers={"content-type": MEDIA} if body is not None else None,
        )
        assert response.status_code == status, f"{method} {path}: {response.text}"
        if status == 204:
            assert response.content == b""
            return {}
        assert response.headers["content-type"].startswith(MEDIA)
        found: dict[str, Any] = response.json()
        return found

    async def patch(self, path: str, *operations: dict[str, Any]) -> dict[str, Any]:
        return await self.send(
            "PATCH", path, 200, {"schemas": [PATCH], "Operations": list(operations)}
        )

    async def find(self, endpoint: str, condition: str, **query: Any) -> list[dict[str, Any]]:
        found = await self.send("GET", endpoint, 200, filter=condition, **query)
        assert found["schemas"] == [LIST]
        assert found["totalResults"] == len(found["Resources"])
        resources: list[dict[str, Any]] = found["Resources"]
        return resources

    async def account(self, user_id: str) -> tuple[User, list[str]]:
        async with self.db.tenant(self.org) as session:
            user = await session.get_one(User, UUID(user_id))
            keys = await session.scalars(
                select(Role.key)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user.id)
            )
            return user, sorted(key for key in keys if key)


@pytest.fixture
async def provider(
    api: FastAPI,
    app_db: Database,
    make_organization,
    make_user,
    signed_in,
    client_for: Callable[[FastAPI], AsyncClient],
) -> AsyncIterator[Provider]:
    org = await make_organization("Documented")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    issued = await admin.post("/api/v1/organization/scim/token")
    assert issued.status_code == 201, issued.text
    scim = client_for(api)
    scim.headers["Authorization"] = f"Bearer {issued.json()['token']}"
    yield Provider(org, scim, app_db)


def scim_error(response: Response, status: int, scim_type: str | None = None) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert body["schemas"] == [ERROR] and body["status"] == str(status)
    assert body.get("scimType") == scim_type


# Entra ID


def entra_user(domain: str, **changes: Any) -> dict[str, Any]:
    """ "Create User": the userName isn't an email address, `roles` is empty, `meta` is sent."""
    return {
        "schemas": [USER, ENTERPRISE],
        "externalId": str(uuid4()),
        "userName": f"Test_User_{uuid4()}",
        "active": True,
        "emails": [{"primary": True, "type": "work", "value": f"Test_{uuid4().hex}@{domain}"}],
        "meta": {"resourceType": "User"},
        "name": {
            "formatted": "givenName familyName",
            "familyName": "familyName",
            "givenName": "givenName",
        },
        "roles": [],
        **changes,
    }


async def test_entra_test_connection_and_zero_results(provider: Provider) -> None:
    """ "Test Connection" asks for a user and a group that can't exist: an empty list, not 404."""
    assert await provider.find("/Users", f'userName eq "{uuid4()}"') == []
    assert (
        await provider.find("/Groups", f'displayName eq "{uuid4()}"', excludedAttributes="members")
        == []
    )


async def test_entra_creates_and_finds_a_user(provider: Provider) -> None:
    sent = entra_user(provider.domain)
    created = await provider.send("POST", "/Users", 201, sent)
    # "Values sent should be stored in the same format they were sent."
    for name in ("externalId", "userName", "active", "emails", "name"):
        assert created[name] == sent[name], name
    assert "roles" not in created
    assert await provider.send("GET", f"/Users/{created['id']}", 200) == created
    # "Any attributes that are considered for user uniqueness must be usable as part of a
    # filtered query": the userName, or the work address.
    email = sent["emails"][0]["value"]
    for condition in (
        f'userName eq "{sent["userName"]}"',
        f'emails[type eq "work"].value eq "{email}"',
        f'externalId eq "{sent["externalId"]}"',
        f'userName eq "{sent["userName"]}" and active eq true',
    ):
        assert [item["id"] for item in await provider.find("/Users", condition)] == [created["id"]]
    assert await provider.find("/Users", f'emails[type eq "home"].value eq "{email}"') == []
    # The SCIM Validator's "Create Duplicate User".
    duplicate = await provider.scim.post(f"{SCIM}/Users", json=sent)
    scim_error(duplicate, 409, "uniqueness")
    missing = await provider.scim.get(f"{SCIM}/Users/5171a35d82074e068ce2")
    scim_error(missing, 404)


async def test_entra_updates_a_user(provider: Provider) -> None:
    created = await provider.send("POST", "/Users", 201, entra_user(provider.domain))
    path = f"/Users/{created['id']}"
    # "Update User [Multi-valued properties]".
    changed = await provider.patch(
        path,
        {
            "op": "Replace",
            "path": 'emails[type eq "work"].value',
            "value": f"updatedEmail@{provider.domain}",
        },
        {"op": "Replace", "path": "name.familyName", "value": "updatedFamilyName"},
    )
    assert changed["emails"] == [
        {"value": f"updatedEmail@{provider.domain}", "type": "work", "primary": True}
    ]
    assert changed["name"]["familyName"] == "updatedFamilyName"
    user, _ = await provider.account(created["id"])
    assert user.email == f"updatedemail@{provider.domain}"
    # "Update User [Single-valued properties]", the validator's "Update Joining Property".
    renamed = f"5b50642d-79fc-4410-9e90-4c077cdd1a59@{provider.domain}"
    await provider.patch(path, {"op": "Replace", "path": "userName", "value": renamed})
    [found] = await provider.find("/Users", f'userName eq "{renamed}"')
    assert found["id"] == created["id"]
    # "Requests to replace multiple attributes", without the flag: an extension attribute, which
    # Hirevion doesn't keep, comes along and must not fail the rest.
    changed = await provider.patch(
        path,
        {"op": "Replace", "path": "displayName", "value": "Pvlo"},
        {
            "op": "Replace",
            "path": 'emails[type eq "work"].value',
            "value": f"TestBcwqnm@{provider.domain}",
        },
        {"op": "Replace", "path": "name.givenName", "value": "Gtfd"},
        {"op": "Replace", "path": "name.familyName", "value": "Pkqf"},
        {"op": "Replace", "path": "externalId", "value": "Eqpj"},
        {"op": "Replace", "path": f"{ENTERPRISE}:employeeNumber", "value": "Eqpj"},
    )
    assert (changed["displayName"], changed["externalId"]) == ("Pvlo", "Eqpj")
    assert changed["name"]["givenName"] == "Gtfd"
    # The same with the flag: one operation without a path, whose keys are paths.
    changed = await provider.patch(
        path,
        {
            "op": "replace",
            "path": 'emails[type eq "work"].value',
            "value": f"TestMhvaes@{provider.domain}",
        },
        {
            "op": "replace",
            "value": {
                "displayName": "Bjfe",
                "name.givenName": "Kkom",
                "name.familyName": "Unua",
                f"{ENTERPRISE}:employeeNumber": "Aklq",
            },
        },
    )
    assert changed["displayName"] == "Bjfe"
    assert (changed["name"]["givenName"], changed["name"]["familyName"]) == ("Kkom", "Unua")
    # "Requests made to add a single-value string attribute" Hirevion doesn't keep: ignored.
    for op in ("Add", "add"):
        await provider.patch(path, {"op": op, "path": "nickName", "value": "Babs"})
    await provider.patch(
        path, {"op": "Add", "path": f"{ENTERPRISE}:manager", "value": str(uuid4())}
    )


@pytest.mark.parametrize("off", ["False", False])
async def test_entra_disables_restores_and_deletes_a_user(provider: Provider, off: Any) -> None:
    """Soft delete: `active` is the string "False" today, a boolean with the flag. The account
    still answers; only a DELETE hides it."""
    sent = entra_user(provider.domain)
    created = await provider.send("POST", "/Users", 201, sent)
    path = f"/Users/{created['id']}"
    changed = await provider.patch(path, {"op": "Replace", "path": "active", "value": off})
    assert changed["active"] is False
    [found] = await provider.find("/Users", f'userName eq "{sent["userName"]}"')
    assert found["active"] is False
    assert (await provider.account(created["id"]))[0].status == "disabled"
    restored = await provider.patch(
        path, {"op": "Replace", "path": "active", "value": "True" if off == "False" else True}
    )
    assert restored["active"] is True
    assert (await provider.account(created["id"]))[0].status == "invited"
    await provider.send("DELETE", path, 204)
    scim_error(await provider.scim.get(f"{SCIM}{path}"), 404)
    assert await provider.find("/Users", f'userName eq "{sent["userName"]}"') == []


async def test_entra_groups(provider: Provider) -> None:
    group_name = f"Recruiters {uuid4().hex[:6]}"
    sent = {
        "schemas": [
            GROUP,
            "http://schemas.microsoft.com/2006/11/ResourceManagement/ADSCIM/2.0/Group",
        ],
        "externalId": str(uuid4()),
        "displayName": group_name,
        "meta": {"resourceType": "Group"},
    }
    group = await provider.send("POST", "/Groups", 201, sent)
    assert (group["displayName"], group["externalId"]) == (group_name, sent["externalId"])
    scim_error(await provider.scim.post(f"{SCIM}/Groups", json=sent), 409, "uniqueness")
    path = f"/Groups/{group['id']}"
    assert "members" not in await provider.send("GET", path, 200, excludedAttributes="members")
    [found] = await provider.find(
        "/Groups", f'displayName eq "{group_name}"', excludedAttributes="members"
    )
    assert found["id"] == group["id"]

    ids = [
        (await provider.send("POST", "/Users", 201, entra_user(provider.domain)))["id"]
        for _ in range(2)
    ]
    for user_id in ids:
        # "Update Group [Add Members]": `$ref` is null.
        await provider.patch(
            path,
            {"op": "Add", "path": "members", "value": [{"$ref": None, "value": user_id}]},
        )
    members = (await provider.send("GET", path, 200))["members"]
    assert [member["value"] for member in members] == ids
    # "Requests to determine whether a reference attribute has a certain value".
    [found] = await provider.find(
        "/Groups", f'id eq "{group["id"]}" and members eq "{ids[0]}"', attributes="id"
    )
    assert set(found) == {"schemas", "id"}
    # "Update Group [Remove Members]": the ids in `value`; with the flag, a value filter.
    await provider.patch(
        path, {"op": "Remove", "path": "members", "value": [{"$ref": None, "value": ids[0]}]}
    )
    changed = await provider.patch(path, {"op": "remove", "path": f'members[value eq "{ids[1]}"]'})
    assert "members" not in changed
    # Removing someone who already left is no error: Entra ID sends it again after a retry.
    await provider.patch(path, {"op": "Remove", "path": "members", "value": [{"value": ids[0]}]})
    # "Update Group [Non-member attributes]".
    changed = await provider.patch(
        path, {"op": "Replace", "path": "displayName", "value": f"{group_name} updatedDisplayName"}
    )
    assert changed["displayName"] == f"{group_name} updatedDisplayName"
    await provider.send("DELETE", path, 204)


async def test_entra_discovers_the_schemas(provider: Provider) -> None:
    """ "Must return a list response", camel-cased values, and no nulls."""
    found = await provider.send("GET", "/Schemas", 200)
    assert found["schemas"] == [LIST]

    def check(value: Any) -> None:
        assert value is not None
        if isinstance(value, dict):
            assert value.get("mutability", "readWrite") in (
                "readOnly",
                "readWrite",
                "immutable",
                "writeOnly",
            )
            for item in value.values():
                check(item)
        if isinstance(value, list):
            for item in value:
                check(item)

    check(found)


# Okta


def okta_user(email: str, **changes: Any) -> dict[str, Any]:
    """ "Create the user": a placeholder `password`, a `locale` and empty `groups` come along."""
    return {
        "schemas": [USER],
        "userName": email,
        "name": {"givenName": "Test", "familyName": "User"},
        "emails": [{"primary": True, "value": email, "type": "work"}],
        "displayName": "Test User",
        "locale": "en-US",
        "externalId": f"00u{uuid4().hex[:17]}",
        "groups": [],
        "password": "1mz050nq",
        "active": True,
        **changes,
    }


async def test_okta_creates_and_updates_a_user(provider: Provider) -> None:
    email = f"test.user@{provider.domain}"
    page = {"startIndex": 1, "count": 100}
    empty = await provider.send("GET", "/Users", 200, filter=f'userName eq "{email}"', **page)
    # "The itemsPerPage, startIndex, and totalResults values need to be exchanged as integers."
    assert (empty["totalResults"], empty["startIndex"], empty["itemsPerPage"]) == (0, 1, 0)
    created = await provider.send("POST", "/Users", 201, okta_user(email))
    assert "password" not in created
    path = f"/Users/{created['id']}"
    # "Update the user": the object it read, changed, with `id`, `meta` and `display` back.
    changed = await provider.send(
        "PUT",
        path,
        200,
        {
            "schemas": [USER],
            "id": created["id"],
            "userName": email,
            "name": {"givenName": "Another", "middleName": "Excited", "familyName": "User"},
            "emails": [{"primary": True, "value": email, "type": "work", "display": email}],
            "active": True,
            "groups": [],
            "meta": {"resourceType": "User"},
        },
    )
    assert changed["name"]["givenName"] == "Another"
    assert (await provider.account(created["id"]))[0].name == "Another User"
    # New OIN integrations deactivate and activate with a PATCH without a path.
    off = await provider.patch(path, {"op": "replace", "value": {"active": False}})
    assert off["active"] is False
    on = await provider.patch(path, {"op": "replace", "value": {"active": True}})
    assert on["active"] is True
    # Integrations made with the wizard send the whole user instead.
    off = await provider.send(
        "PUT",
        path,
        200,
        {**okta_user(email), "id": created["id"], "active": False},
    )
    assert off["active"] is False
    assert (await provider.account(created["id"]))[0].status == "disabled"
    scim_error(await provider.scim.post(f"{SCIM}/Users", json=okta_user(email)), 409, "uniqueness")


async def test_okta_imports_page_by_page(provider: Provider) -> None:
    """ "The SCIM server must consistently return the same ordering of results": every account
    comes once, 100 at a time, whatever changes between the pages."""
    made = set()
    for number in range(103):
        email = f"person.{number}@{provider.domain}"
        made.add((await provider.send("POST", "/Users", 201, okta_user(email)))["id"])
    seen: list[str] = []
    start, total = 1, 1
    while start <= total:
        page = await provider.send("GET", "/Users", 200, startIndex=start, count=100)
        total = page["totalResults"]
        assert page["startIndex"] == start
        assert page["itemsPerPage"] == len(page["Resources"]) <= 100
        seen += [item["id"] for item in page["Resources"]]
        await provider.patch(f"/Users/{seen[0]}", {"op": "replace", "value": {"active": True}})
        start += 100
    assert len(seen) == len(set(seen)) == total == 104  # and the admin who set it up
    assert made < set(seen)


async def test_okta_pushes_groups(provider: Provider) -> None:
    one, two = [
        (await provider.send("POST", "/Users", 201, okta_user(f"{name}@{provider.domain}")))["id"]
        for name in ("one", "two")
    ]
    name = f"Test SCIMv2 {uuid4().hex[:6]}"
    group = await provider.send(
        "POST", "/Groups", 201, {"schemas": [GROUP], "displayName": name, "members": []}
    )
    path = f"/Groups/{group['id']}"
    [found] = await provider.find("/Groups", f'displayName eq "{name}"', startIndex=1, count=100)
    assert found["id"] == group["id"]
    # "Update a specific group name": the value names the group's own id, "each time there's a
    # group membership update operation".
    renamed = await provider.patch(
        path, {"op": "replace", "value": {"id": group["id"], "displayName": f"{name}0"}}
    )
    assert renamed["displayName"] == f"{name}0"
    # Another id is still a change nobody may make.
    refused = await provider.scim.patch(
        f"{SCIM}{path}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "value": {"id": str(uuid4()), "displayName": "X"}}],
        },
    )
    scim_error(refused, 400, "mutability")
    # "Update specific group membership": a remove of someone who isn't in it, and an add.
    changed = await provider.patch(
        path,
        {"op": "remove", "path": f'members[value eq "{two}"]'},
        {"op": "add", "path": "members", "value": [{"value": one, "display": "test.user"}]},
    )
    assert [member["value"] for member in changed["members"]] == [one]
    changed = await provider.patch(
        path,
        {
            "op": "replace",
            "path": "members",
            "value": [{"value": one, "display": "one"}, {"value": two, "display": "two"}],
        },
    )
    assert [member["value"] for member in changed["members"]] == [one, two]
    # Integrations made with the wizard send the whole group.
    changed = await provider.send(
        "PUT",
        path,
        200,
        {
            "schemas": [GROUP],
            "id": group["id"],
            "displayName": "Tour Guides",
            "members": [{"value": two, "display": "Mandy Pepperidge"}],
        },
    )
    assert [member["value"] for member in changed["members"]] == [two]
    # "You must return the members list payload when GET /Groups/{groupID} is requested without
    # any query parameters."
    assert len((await provider.send("GET", path, 200))["members"]) == 1
    await provider.send("DELETE", path, 204)
