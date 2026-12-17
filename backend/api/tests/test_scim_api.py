"""SCIM 2.0 over HTTP (D4-4 SP-19, ADR-0101): the organisation's token, discovery, SCIM errors,
and the request sequences Entra ID and Okta send."""

from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import select

from hirevion_core.db.session import Database
from hirevion_core.models import User

pytestmark = pytest.mark.db

SCIM = "/api/v1/scim/v2"
MEDIA = "application/scim+json"
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR = "urn:ietf:params:scim:api:messages:2.0:Error"


class Acme:
    def __init__(self, org: UUID, admin: AsyncClient, scim: AsyncClient, token: str) -> None:
        self.org, self.admin, self.scim, self.token = org, admin, scim, token
        self.domain = f"{org.hex[-10:]}.example.com"


@pytest.fixture
async def acme(
    api: FastAPI,
    make_organization,
    make_user,
    signed_in,
    client_for: Callable[[FastAPI], AsyncClient],
) -> AsyncIterator[Acme]:
    org = await make_organization("Acme")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    issued = await admin.post("/api/v1/organization/scim/token")
    assert issued.status_code == 201, issued.text
    body = issued.json()
    assert body["base_url"] == "https://app.hirevion.localhost/api/v1/scim/v2"
    scim = client_for(api)
    scim.headers["Authorization"] = f"Bearer {body['token']}"
    yield Acme(org, admin, scim, body["token"])


def scim_error(response: Response, status: int, scim_type: str | None = None) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith(MEDIA)
    body = response.json()
    assert body["schemas"] == [ERROR] and body["status"] == str(status)
    assert body.get("scimType") == scim_type
    return body


async def test_only_the_scim_token_gets_in(
    api: FastAPI, acme: Acme, client_for: Callable[[FastAPI], AsyncClient], make_user, signed_in
) -> None:
    anonymous = client_for(api)
    refused = await anonymous.get(f"{SCIM}/Users")
    scim_error(refused, 401)
    assert refused.headers["www-authenticate"].startswith("Bearer")
    wrong = client_for(api)
    wrong.headers["Authorization"] = "Bearer hv_000000000000_" + "x" * 43
    scim_error(await wrong.get(f"{SCIM}/Users"), 401)
    created = await acme.admin.post(
        "/api/v1/organization/api-keys", json={"name": "Reports", "scopes": ["jobs:read"]}
    )
    assert created.status_code == 201
    public = client_for(api)
    public.headers["Authorization"] = f"Bearer {created.json()['key']}"
    scim_error(await public.get(f"{SCIM}/Users"), 403)
    sneaky = await acme.admin.post(
        "/api/v1/organization/api-keys", json={"name": "Sneaky", "scopes": ["scim"]}
    )
    assert sneaky.status_code == 422
    recruiter = await signed_in(acme.org, await make_user(acme.org, roles=["recruiter"]))
    assert (await recruiter.post("/api/v1/organization/scim/token")).status_code == 403
    settings = (await acme.admin.get("/api/v1/organization/sso")).json()["scim"]
    assert settings["base_url"].endswith("/api/v1/scim/v2")
    assert acme.token.startswith(settings["token"]["prefix"])
    ok = await acme.scim.get(f"{SCIM}/ServiceProviderConfig")
    assert ok.status_code == 200 and ok.headers["content-type"].startswith(MEDIA)
    assert "ratelimit-policy" in {key.lower() for key in ok.headers}
    assert (await acme.admin.delete("/api/v1/organization/scim/token")).status_code == 204
    scim_error(await acme.scim.get(f"{SCIM}/Users"), 401)
    assert (await acme.admin.get("/api/v1/organization/sso")).json()["scim"]["token"] is None


async def test_discovery_and_unknown_paths(acme: Acme) -> None:
    types = (await acme.scim.get(f"{SCIM}/ResourceTypes")).json()
    assert [item["id"] for item in types["Resources"]] == ["User", "Group"]
    schemas = (await acme.scim.get(f"{SCIM}/Schemas")).json()
    assert types["totalResults"] == schemas["totalResults"] == 2
    user_schema = await acme.scim.get(f"{SCIM}/Schemas/urn:ietf:params:scim:schemas:core:2.0:User")
    assert user_schema.json()["name"] == "User"
    assert (await acme.scim.get(f"{SCIM}/ResourceTypes/Group")).json()["endpoint"] == "/Groups"
    scim_error(await acme.scim.get(f"{SCIM}/ResourceTypes/Nope"), 404)
    scim_error(await acme.scim.get(f"{SCIM}/Nothing/here"), 404)
    not_allowed = await acme.scim.post(f"{SCIM}/ServiceProviderConfig", json={})
    scim_error(not_allowed, 405)
    assert not_allowed.headers["allow"] == "GET"
    scim_error(await acme.scim.post(f"{SCIM}/Users/{UUID(int=1)}", json={}), 405)
    scim_error(await acme.scim.post(f"{SCIM}/.search", json={}), 501)


async def test_bad_requests_are_scim_errors(acme: Acme) -> None:
    scim_error(
        await acme.scim.post(
            f"{SCIM}/Users", content=b'{"userName": "x"', headers={"content-type": MEDIA}
        ),
        400,
        "invalidSyntax",
    )
    scim_error(
        await acme.scim.get(f"{SCIM}/Users", params={"filter": "userName eq"}), 400, "invalidFilter"
    )
    scim_error(await acme.scim.get(f"{SCIM}/Users", params={"count": "many"}), 400, "invalidValue")
    scim_error(await acme.scim.post(f"{SCIM}/Users", json={"name": {}}), 400, "invalidValue")
    scim_error(await acme.scim.get(f"{SCIM}/Users/not-an-id"), 404)


async def test_the_entra_id_sequence(acme: Acme, app_db: Database) -> None:
    email = f"alice@{acme.domain}"
    found = await acme.scim.get(f"{SCIM}/Users", params={"filter": f'userName eq "{email}"'})
    assert found.json()["totalResults"] == 0 and found.json()["Resources"] == []
    created = await acme.scim.post(
        f"{SCIM}/Users",
        headers={"content-type": MEDIA},
        json={
            "schemas": [
                "urn:ietf:params:scim:schemas:core:2.0:User",
                "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User",
            ],
            "externalId": "alice",
            "userName": email,
            "active": True,
            "displayName": "Alice Adams",
            "emails": [{"primary": True, "type": "work", "value": email}],
            "name": {"formatted": "Alice Adams", "familyName": "Adams", "givenName": "Alice"},
            "title": "Recruiter",
            "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {"department": "HR"},
        },
    )
    assert created.status_code == 201, created.text
    alice = created.json()
    assert created.headers["location"] == alice["meta"]["location"]
    assert "title" not in alice and alice["active"] is True
    again = await acme.scim.get(f"{SCIM}/Users", params={"filter": f'userName eq "{email}"'})
    assert [item["id"] for item in again.json()["Resources"]] == [alice["id"]]
    changed = await acme.scim.patch(
        f"{SCIM}/Users/{alice['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [
                {"op": "Replace", "path": "displayName", "value": "Alice A. Adams"},
                {"op": "Add", "path": 'emails[type eq "home"].value', "value": "alice@home.test"},
                {"op": "Replace", "path": "active", "value": "False"},
            ],
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["active"] is False
    async with app_db.tenant(acme.org) as session:
        user = await session.scalar(select(User).where(User.id == UUID(alice["id"])))
        assert user is not None and (user.name, user.status) == ("Alice A. Adams", "disabled")
    groups = await acme.scim.get(
        f"{SCIM}/Groups",
        params={"filter": 'displayName eq "Recruiters"', "excludedAttributes": "members"},
    )
    assert groups.json()["totalResults"] == 0
    group = await acme.scim.post(
        f"{SCIM}/Groups",
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:Group"],
            "displayName": "Recruiters",
            "externalId": "g-1",
        },
    )
    assert group.status_code == 201
    added = await acme.scim.patch(
        f"{SCIM}/Groups/{group.json()['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "Add", "path": "members", "value": [{"value": alice["id"]}]}],
        },
    )
    assert [member["value"] for member in added.json()["members"]] == [alice["id"]]
    member_of = await acme.scim.get(
        f"{SCIM}/Groups", params={"filter": f'members[value eq "{alice["id"]}"]'}
    )
    assert member_of.json()["totalResults"] == 1
    gone = await acme.scim.delete(f"{SCIM}/Users/{alice['id']}")
    assert gone.status_code == 204
    scim_error(await acme.scim.get(f"{SCIM}/Users/{alice['id']}"), 404)
    listed = await acme.scim.get(f"{SCIM}/Groups/{group.json()['id']}")
    assert "members" not in listed.json()


async def test_the_okta_sequence(acme: Acme) -> None:
    email = f"bob@{acme.domain}"
    created = await acme.scim.post(
        f"{SCIM}/Users",
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "userName": email,
            "name": {"givenName": "Bob", "familyName": "Brown"},
            "emails": [{"primary": True, "value": email, "type": "work"}],
            "displayName": "Bob Brown",
            "locale": "en-US",
            "groups": [],
            "password": "never-kept-1",
            "active": True,
        },
    )
    bob = created.json()
    replaced = await acme.scim.put(
        f"{SCIM}/Users/{bob['id']}",
        json={
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "id": bob["id"],
            "userName": email,
            "name": {"givenName": "Robert", "familyName": "Brown"},
            "emails": [{"primary": True, "value": email, "type": "work"}],
            "active": True,
        },
    )
    assert replaced.status_code == 200
    assert replaced.json()["name"] == {"givenName": "Robert", "familyName": "Brown"}
    assert "displayName" not in replaced.json()
    off = await acme.scim.patch(
        f"{SCIM}/Users/{bob['id']}",
        json={"schemas": [PATCH], "Operations": [{"op": "replace", "value": {"active": False}}]},
    )
    assert off.json()["active"] is False
    group = (
        await acme.scim.post(
            f"{SCIM}/Groups",
            json={"displayName": "Okta push", "members": [{"value": bob["id"], "display": email}]},
        )
    ).json()
    removed = await acme.scim.patch(
        f"{SCIM}/Groups/{group['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "remove", "path": f'members[value eq "{bob["id"]}"]'}],
        },
    )
    assert "members" not in removed.json()
    search = await acme.scim.post(
        f"{SCIM}/Users/.search",
        json={
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:SearchRequest"],
            "filter": f'userName eq "{email}"',
            "attributes": ["userName", "active"],
        },
    )
    [resource] = search.json()["Resources"]
    assert set(resource) == {"schemas", "id", "userName", "active"}


async def test_the_last_admin_is_a_scim_conflict(acme: Acme) -> None:
    [admin] = (await acme.scim.get(f"{SCIM}/Users", params={"filter": "active eq true"})).json()[
        "Resources"
    ]
    refused = await acme.scim.patch(
        f"{SCIM}/Users/{admin['id']}",
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "active", "value": False}],
        },
    )
    assert "admin" in scim_error(refused, 409)["detail"]
