"""The SCIM resource schemas, discovery documents, request bodies and projections (D4-4 SP-19,
ADR-0101; RFC 7643 §2, §7 and RFC 7644 §3.4.2.5, §4)."""

import pytest

from hirevion_core.identity.scim.errors import ScimError
from hirevion_core.identity.scim.filters import parse_attribute_list
from hirevion_core.identity.scim.schema import (
    GROUP,
    GROUP_SCHEMA,
    USER,
    USER_SCHEMA,
    project,
    resource_type,
    schema_document,
    service_provider_config,
    writable,
)

BASE = "https://app.hirevion.example/api/v1/scim/v2"


def test_the_service_provider_config_says_what_is_supported() -> None:
    config = service_provider_config(BASE)
    assert config["schemas"] == ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"]
    assert config["patch"] == {"supported": True}
    assert config["filter"] == {"supported": True, "maxResults": 200}
    assert config["bulk"]["supported"] is False
    assert config["sort"] == {"supported": False}
    assert config["etag"] == {"supported": False}
    assert config["changePassword"] == {"supported": False}
    assert config["authenticationSchemes"][0]["type"] == "oauthbearertoken"
    assert config["meta"]["location"] == f"{BASE}/ServiceProviderConfig"


def test_resource_types_and_schemas_describe_users_and_groups() -> None:
    assert resource_type(USER, BASE) == {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
        "id": "User",
        "name": "User",
        "endpoint": "/Users",
        "description": "A Hirevion account of the organisation",
        "schema": USER_SCHEMA,
        "meta": {"resourceType": "ResourceType", "location": f"{BASE}/ResourceTypes/User"},
    }
    users = schema_document(USER, BASE)
    assert users["id"] == USER_SCHEMA
    names = [attribute["name"] for attribute in users["attributes"]]
    assert names == ["userName", "name", "displayName", "active", "emails", "groups"]
    user_name = users["attributes"][0]
    assert (user_name["required"], user_name["uniqueness"], user_name["caseExact"]) == (
        True,
        "server",
        False,
    )
    groups = users["attributes"][-1]
    assert groups["mutability"] == "readOnly"
    assert groups["multiValued"] is True
    assert [sub["name"] for sub in groups["subAttributes"]] == ["value", "$ref", "display", "type"]
    group = schema_document(GROUP, BASE)
    assert group["id"] == GROUP_SCHEMA
    assert [attribute["name"] for attribute in group["attributes"]] == ["displayName", "members"]


def test_a_body_keeps_known_writable_attributes_under_their_own_names() -> None:
    body = {
        "schemas": [USER_SCHEMA],
        "id": "ignored",
        "USERNAME": "bjensen",
        "externalId": "E-1",
        "name": {"GivenName": "Barbara", "middleName": "dropped", "familyName": "Jensen"},
        "active": "False",
        "emails": [{"value": "Bjensen@Example.com", "type": "work", "primary": "true"}],
        "groups": [{"value": "read-only"}],
        "title": "Ignored",
        "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User": {"employeeNumber": "1"},
        f"{USER_SCHEMA}:displayName": "Babs",
    }
    assert writable(USER, body) == {
        "userName": "bjensen",
        "externalId": "E-1",
        "name": {"givenName": "Barbara", "familyName": "Jensen"},
        "active": False,
        "emails": [{"value": "Bjensen@Example.com", "type": "work", "primary": True}],
        "displayName": "Babs",
    }


def test_empty_values_are_unassigned() -> None:
    assert writable(USER, {"userName": "a", "displayName": "", "name": {}, "emails": []}) == {
        "userName": "a"
    }


@pytest.mark.parametrize(
    "body",
    [
        {"userName": 5},
        {"userName": "x" * 300},
        {"active": "maybe"},
        {"name": "Barbara"},
        {"emails": [{"type": "work"}]},
        {"emails": ["b@x.test"]},
        {"emails": [{"value": 7}]},
    ],
)
def test_wrong_types_are_invalid_values(body: dict[str, object]) -> None:
    with pytest.raises(ScimError) as caught:
        writable(USER, body)
    assert (caught.value.status, caught.value.scim_type) == (400, "invalidValue")


def test_group_members_keep_their_value_and_type() -> None:
    assert writable(
        GROUP,
        {"displayName": "Sales", "members": [{"value": "u1", "display": "x", "type": "User"}]},
    ) == {"displayName": "Sales", "members": [{"value": "u1", "type": "User"}]}


USER_DOCUMENT = {
    "schemas": [USER_SCHEMA],
    "id": "u1",
    "externalId": "E-1",
    "userName": "bjensen",
    "name": {"givenName": "Barbara", "familyName": "Jensen"},
    "displayName": "Babs",
    "active": True,
    "emails": [{"value": "b@x.test", "type": "work", "primary": True}],
    "meta": {"resourceType": "User", "location": f"{BASE}/Users/u1"},
}


def keep(attributes: str = "", excluded: str = "") -> dict[str, object]:
    return project(
        USER_DOCUMENT,
        USER,
        attributes=parse_attribute_list(attributes),
        excluded=parse_attribute_list(excluded),
    )


def test_without_parameters_the_default_attributes_come_back() -> None:
    assert keep() == USER_DOCUMENT


def test_attributes_keep_only_those_asked_for_with_the_id() -> None:
    assert keep("userName,name.familyName,emails.value") == {
        "schemas": [USER_SCHEMA],
        "id": "u1",
        "userName": "bjensen",
        "name": {"familyName": "Jensen"},
        "emails": [{"value": "b@x.test"}],
    }
    assert keep(f"{USER_SCHEMA}:displayName,meta") == {
        "schemas": [USER_SCHEMA],
        "id": "u1",
        "displayName": "Babs",
        "meta": USER_DOCUMENT["meta"],
    }


def test_excluded_attributes_leave_the_id() -> None:
    kept = keep(excluded="id,emails,name.givenName,meta")
    assert "emails" not in kept and "meta" not in kept
    assert kept["id"] == "u1"
    assert kept["name"] == {"familyName": "Jensen"}
    assert kept["userName"] == "bjensen"


def test_attributes_win_over_excluded_attributes() -> None:
    assert keep("userName", excluded="userName") == {
        "schemas": [USER_SCHEMA],
        "id": "u1",
        "userName": "bjensen",
    }
