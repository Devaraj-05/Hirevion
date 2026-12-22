"""SCIM PATCH (D4-4 SP-19, ADR-0101; RFC 7644 §3.5.2), with the shapes Entra ID and Okta send."""

import copy
from typing import Any

import pytest

from hirevion_core.identity.scim.errors import ScimError
from hirevion_core.identity.scim.patch import patch_document
from hirevion_core.identity.scim.schema import GROUP, USER

PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"

USER_DOC: dict[str, Any] = {
    "userName": "bjensen@example.com",
    "externalId": "E-1",
    "name": {"givenName": "Barbara", "familyName": "Jensen"},
    "displayName": "Babs",
    "active": True,
    "emails": [
        {"value": "bjensen@example.com", "type": "work", "primary": True},
        {"value": "babs@home.test", "type": "home"},
    ],
}


def patched(*operations: dict[str, Any], document: dict[str, Any] | None = None) -> dict[str, Any]:
    original = copy.deepcopy(document if document is not None else USER_DOC)
    result = patch_document(
        original,
        {"schemas": [PATCH], "Operations": list(operations)},
        GROUP if document is not None and "members" in document else USER,
    )
    assert original == (document if document is not None else USER_DOC), "the input is unchanged"
    return result


def refused(*operations: dict[str, Any]) -> ScimError:
    with pytest.raises(ScimError) as caught:
        patched(*operations)
    assert caught.value.status == 400
    return caught.value


def test_replace_a_simple_attribute_with_entras_capitals_and_string_booleans() -> None:
    result = patched(
        {"op": "Replace", "path": "active", "value": "False"},
        {"op": "replace", "path": "displayName", "value": "Barbara J"},
    )
    assert result["active"] is False
    assert result["displayName"] == "Barbara J"


def test_a_sub_attribute() -> None:
    result = patched(
        {"op": "replace", "path": "name.givenName", "value": "Barb"},
        {"op": "add", "path": "name.formatted", "value": "Barb Jensen"},
    )
    assert result["name"] == {
        "givenName": "Barb",
        "familyName": "Jensen",
        "formatted": "Barb Jensen",
    }


def test_replace_a_complex_attribute_merges_its_sub_attributes() -> None:
    result = patched({"op": "replace", "path": "name", "value": {"familyName": "J"}})
    assert result["name"] == {"givenName": "Barbara", "familyName": "J"}


def test_without_a_path_the_value_names_the_attributes() -> None:
    result = patched({"op": "replace", "value": {"active": False, "displayName": "B"}})
    assert (result["active"], result["displayName"]) == (False, "B")


def test_entras_pathless_value_with_path_keys() -> None:
    result = patched(
        {
            "op": "Replace",
            "value": {
                'emails[type eq "work"].value': "barbara@example.com",
                "name.familyName": "Jensen-Smith",
                f"{ENTERPRISE}:employeeNumber": "ignored",
            },
        }
    )
    assert result["emails"][0] == {
        "value": "barbara@example.com",
        "type": "work",
        "primary": True,
    }
    assert result["name"]["familyName"] == "Jensen-Smith"


def test_a_filtered_sub_attribute_is_replaced_on_every_match() -> None:
    result = patched({"op": "replace", "path": 'emails[type eq "home"].value', "value": "h@x.test"})
    assert result["emails"][1] == {"value": "h@x.test", "type": "home"}


def test_add_with_an_unmatched_equality_filter_creates_the_value() -> None:
    result = patched({"op": "Add", "path": 'emails[type eq "other"].value', "value": "o@x.test"})
    assert result["emails"][2] == {"type": "other", "value": "o@x.test"}


def test_replace_with_an_unmatched_filter_has_no_target() -> None:
    error = refused({"op": "replace", "path": 'emails[type eq "other"].value', "value": "o@x.test"})
    assert error.scim_type == "noTarget"


def test_add_appends_to_a_multi_valued_attribute_and_keeps_one_primary() -> None:
    result = patched(
        {"op": "add", "path": "emails", "value": [{"value": "new@x.test", "primary": True}]}
    )
    assert [email.get("primary") for email in result["emails"]] == [False, None, True]
    again = patched({"op": "add", "path": "emails", "value": USER_DOC["emails"][1]})
    assert again["emails"] == USER_DOC["emails"], "adding a value that is there changes nothing"


def test_replace_a_multi_valued_attribute_replaces_every_value() -> None:
    result = patched({"op": "replace", "path": "emails", "value": [{"value": "only@x.test"}]})
    assert result["emails"] == [{"value": "only@x.test"}]


def test_remove() -> None:
    result = patched(
        {"op": "remove", "path": "displayName"},
        {"op": "remove", "path": "name.givenName"},
        {"op": "remove", "path": 'emails[type eq "home"]'},
        {"op": "remove", "path": "externalId"},
    )
    assert "displayName" not in result and "externalId" not in result
    assert result["name"] == {"familyName": "Jensen"}
    assert [email["type"] for email in result["emails"]] == ["work"]
    assert "name" not in patched({"op": "remove", "path": "name"})


def test_removing_the_last_sub_attribute_unassigns_the_attribute() -> None:
    result = patched(
        {"op": "remove", "path": "name.givenName"}, {"op": "remove", "path": "name.familyName"}
    )
    assert "name" not in result


def test_removing_a_required_attribute_is_a_mutability_error() -> None:
    assert refused({"op": "remove", "path": "userName"}).scim_type == "mutability"
    assert refused({"op": "remove", "path": "emails.value"}).scim_type == "mutability"


def test_read_only_attributes_cant_change() -> None:
    assert refused({"op": "replace", "path": "id", "value": "x"}).scim_type == "mutability"
    assert refused({"op": "add", "path": "groups", "value": [{"value": "g"}]}).scim_type == (
        "mutability"
    )


def test_the_resources_own_id_may_come_along() -> None:
    """Okta sends the group's id beside its name; it changes nothing, so it isn't refused."""
    before = {"displayName": "Old"}
    renamed = {"op": "replace", "value": {"id": "ABC-1", "displayName": "New"}}
    body = {"schemas": [PATCH], "Operations": [renamed]}
    assert patch_document(before, body, GROUP, resource_id="abc-1") == {"displayName": "New"}
    for other in ("abc-2", None):
        with pytest.raises(ScimError) as caught:
            patch_document(before, body, GROUP, resource_id=other)
        assert caught.value.scim_type == "mutability"


def test_unknown_attributes_are_ignored() -> None:
    result = patched(
        {"op": "replace", "path": "title", "value": "Boss"},
        {"op": "add", "path": f"{ENTERPRISE}:manager", "value": {"value": "m"}},
        {"op": "replace", "path": 'addresses[type eq "work"].locality', "value": "Pune"},
    )
    assert result == USER_DOC


@pytest.mark.parametrize(
    ("operation", "scim_type"),
    [
        ({"op": "remove"}, "noTarget"),
        ({"op": "copy", "path": "displayName", "value": "x"}, "invalidSyntax"),
        ({"path": "displayName", "value": "x"}, "invalidSyntax"),
        ({"op": "replace", "path": "emails[", "value": "x"}, "invalidPath"),
        ({"op": "replace", "path": "active", "value": "nope"}, "invalidValue"),
        ({"op": "replace", "value": "not an object"}, "invalidValue"),
        ({"op": "replace", "path": "displayName", "value": 3}, "invalidValue"),
    ],
)
def test_bad_operations(operation: dict[str, Any], scim_type: str) -> None:
    assert refused(operation).scim_type == scim_type


def test_the_request_must_be_a_patch_op() -> None:
    for body in (
        {"schemas": ["urn:x"], "Operations": [{"op": "remove", "path": "displayName"}]},
        {"schemas": [PATCH], "Operations": []},
        {"schemas": [PATCH]},
        ["not", "an", "object"],
    ):
        with pytest.raises(ScimError) as caught:
            patch_document(copy.deepcopy(USER_DOC), body, USER)
        assert caught.value.scim_type == "invalidSyntax"
    lower = patch_document(
        copy.deepcopy(USER_DOC),
        {"schemas": [PATCH], "operations": [{"op": "remove", "path": "displayName"}]},
        USER,
    )
    assert "displayName" not in lower


GROUP_DOC: dict[str, Any] = {
    "displayName": "Sales",
    "externalId": "G-1",
    "members": [{"value": "u1"}, {"value": "u2"}, {"value": "u3"}],
}


def members(result: dict[str, Any]) -> list[str]:
    return [member["value"] for member in result.get("members", [])]


def test_group_members_the_entra_way() -> None:
    result = patched(
        {"op": "Add", "path": "members", "value": [{"value": "u4"}, {"value": "u1"}]},
        {"op": "Remove", "path": "members", "value": [{"value": "u2"}]},
        document=GROUP_DOC,
    )
    assert members(result) == ["u1", "u3", "u4"]


def test_group_members_the_okta_way() -> None:
    result = patched(
        {"op": "remove", "path": 'members[value eq "u3"]'},
        {"op": "replace", "value": {"displayName": "Sales EU"}},
        document=GROUP_DOC,
    )
    assert members(result) == ["u1", "u2"]
    assert result["displayName"] == "Sales EU"
    assert members(patched({"op": "remove", "path": "members"}, document=GROUP_DOC)) == []
    replaced = patched(
        {"op": "replace", "path": "members", "value": [{"value": "u9"}]}, document=GROUP_DOC
    )
    assert members(replaced) == ["u9"]
