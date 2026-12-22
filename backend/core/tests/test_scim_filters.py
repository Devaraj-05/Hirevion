"""SCIM filters, attribute paths and attribute lists (D4-4 SP-19, ADR-0101; RFC 7644 §3.4.2.2,
§3.4.2.5 and §3.5.2)."""

import pytest

from hirevion_core.identity.scim.errors import ScimError
from hirevion_core.identity.scim.filters import (
    MAX_FILTER_LENGTH,
    And,
    AttrPath,
    Compare,
    Not,
    Or,
    PatchPath,
    ValuePath,
    matches,
    parse_attribute_list,
    parse_filter,
    parse_path,
)

USER = "urn:ietf:params:scim:schemas:core:2.0:user"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:user"


def cmp(attribute: str, op: str, value: object = None, sub: str | None = None) -> Compare:
    return Compare(AttrPath(attribute, sub), op, value)


def test_a_comparison() -> None:
    assert parse_filter('userName eq "bjensen"') == cmp("username", "eq", "bjensen")


def test_names_operators_and_literals_ignore_case() -> None:
    assert parse_filter('UserName EQ "x"') == cmp("username", "eq", "x")
    assert parse_filter("active Eq TRUE") == cmp("active", "eq", True)
    assert parse_filter("active ne False") == cmp("active", "ne", False)
    assert parse_filter("title PR") == cmp("title", "pr")
    assert parse_filter("nickName eq NULL") == cmp("nickname", "eq", None)


def test_schema_prefixes_and_sub_attributes() -> None:
    assert parse_filter(
        'urn:ietf:params:scim:schemas:core:2.0:User:name.familyName co "O\'Malley"'
    ) == Compare(AttrPath("name", "familyname", USER), "co", "O'Malley")
    assert parse_filter('meta.lastModified gt "2011-05-13T04:42:34Z"') == cmp(
        "meta", "gt", "2011-05-13T04:42:34Z", sub="lastmodified"
    )


def test_and_binds_tighter_than_or_and_both_lean_left() -> None:
    a, b, c = (cmp(name, "eq", "1") for name in ("a", "b", "c"))
    assert parse_filter('a eq "1" or b eq "1" and c eq "1"') == Or(a, And(b, c))
    assert parse_filter('a eq "1" and b eq "1" and c eq "1"') == And(And(a, b), c)
    assert parse_filter('(a eq "1" or b eq "1") and c eq "1"') == And(Or(a, b), c)


def test_not_takes_a_parenthesised_filter() -> None:
    assert parse_filter('not (a pr) and not(b eq "1")') == And(
        Not(cmp("a", "pr")), Not(cmp("b", "eq", "1"))
    )


def test_value_paths() -> None:
    assert parse_filter('emails[type eq "work" and value co "@example.com"]') == ValuePath(
        AttrPath("emails"),
        And(cmp("type", "eq", "work"), cmp("value", "co", "@example.com")),
    )
    assert parse_filter('members[value eq "2819c223"] or displayName sw "Sales"') == Or(
        ValuePath(AttrPath("members"), cmp("value", "eq", "2819c223")),
        cmp("displayname", "sw", "Sales"),
    )


def test_a_value_path_with_a_compared_sub_attribute() -> None:
    """How Entra ID finds an account by its work address. One value must pass both parts."""
    found = parse_filter('emails[type eq "work"].value eq "a@x.test" and active eq true')
    assert found == And(
        ValuePath(
            AttrPath("emails"), And(cmp("type", "eq", "work"), cmp("value", "eq", "a@x.test"))
        ),
        cmp("active", "eq", True),
    )
    home = {"emails": [{"type": "home", "value": "a@x.test"}, {"type": "work", "value": "b@x"}]}
    assert not matches(parse_filter('emails[type eq "work"].value eq "a@x.test"'), home)
    assert matches(parse_filter('emails[type eq "work"].value pr'), home)
    for text in (
        'emails[type eq "work"].',
        'emails[type eq "work"].value',
        "emails[type pr].a.b pr",
    ):
        with pytest.raises(ScimError):
            parse_filter(text)


def test_strings_are_json_strings() -> None:
    assert parse_filter(r'displayName eq "say \"hi\" é\\"') == cmp(
        "displayname", "eq", 'say "hi" é\\'
    )


def test_numbers() -> None:
    assert parse_filter("x gt 5") == cmp("x", "gt", 5)
    assert parse_filter("x le -1.5e2") == cmp("x", "le", -150.0)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "userName",
        "userName eq",
        'userName zz "x"',
        'userName eq "x" and',
        '(userName eq "x"',
        'userName eq "x")',
        'emails[type eq "work"',
        'emails[type[value eq "1"] eq "1"]',
        'emails[type eq "work"].value',
        "userName eq bjensen",
        'not userName eq "x"',
        '"x" eq userName',
        'userName eq "unterminated',
        'userName pr "x"',
        'userName eq "x" "y"',
        'name.given.middle eq "x"',
        '1abc eq "x"',
        'userName eq "x" xor active eq true',
    ],
)
def test_malformed_filters_are_refused(text: str) -> None:
    with pytest.raises(ScimError) as caught:
        parse_filter(text)
    assert (caught.value.status, caught.value.scim_type) == (400, "invalidFilter")


def test_size_and_depth_are_limited() -> None:
    with pytest.raises(ScimError, match="long"):
        parse_filter('userName eq "' + "x" * MAX_FILTER_LENGTH + '"')
    with pytest.raises(ScimError, match="deep"):
        parse_filter("(" * 40 + 'a eq "1"' + ")" * 40)
    assert parse_filter("(" * 10 + 'a eq "1"' + ")" * 10) == cmp("a", "eq", "1")


def test_patch_paths() -> None:
    assert parse_path("name.givenName") == PatchPath(AttrPath("name", "givenname"))
    assert parse_path("active") == PatchPath(AttrPath("active"))
    assert parse_path('emails[type eq "work"].value') == PatchPath(
        AttrPath("emails"), cmp("type", "eq", "work"), "value"
    )
    assert parse_path('members[value eq "2819c223-7f76"]') == PatchPath(
        AttrPath("members"), cmp("value", "eq", "2819c223-7f76")
    )
    assert parse_path(f"{ENTERPRISE}:manager") == PatchPath(AttrPath("manager", None, ENTERPRISE))
    assert parse_path(
        'urn:ietf:params:scim:schemas:core:2.0:User:emails[type eq "work"].value'
    ) == PatchPath(AttrPath("emails", None, USER), cmp("type", "eq", "work"), "value")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "emails[",
        'emails[type eq "work"].',
        "name..givenName",
        "a.b.c",
        '[type eq "work"]',
        'emails[type eq "work"] extra',
        'emails[type eq "work"].value.x',
        "urn:only:",
    ],
)
def test_malformed_paths_are_refused(text: str) -> None:
    with pytest.raises(ScimError) as caught:
        parse_path(text)
    assert (caught.value.status, caught.value.scim_type) == (400, "invalidPath")


def test_attribute_lists() -> None:
    assert parse_attribute_list(
        f"userName, name.givenName,{USER}:emails,{ENTERPRISE}:department"
    ) == [
        AttrPath("username"),
        AttrPath("name", "givenname"),
        AttrPath("emails", None, USER),
        AttrPath("department", None, ENTERPRISE),
    ]
    assert parse_attribute_list("") == []
    assert parse_attribute_list(None) == []


def test_elements_match_without_regard_to_case() -> None:
    element = {"value": "Bjensen@Example.com", "type": "work", "primary": True}
    assert matches(parse_filter('value eq "bjensen@example.com"'), element)
    assert matches(parse_filter('Type eq "WORK" and primary eq true'), element)
    assert not matches(parse_filter('type eq "home"'), element)
    assert matches(parse_filter('not (type eq "home")'), element)
    assert matches(parse_filter('value sw "bjensen" and value ew ".COM" and value co "@"'), element)
    assert not matches(parse_filter("display pr"), element)
    assert matches(parse_filter('display ne "x"'), element)
    assert matches(parse_filter("display eq null"), element)
    assert matches(parse_filter('type gt "home" and type lt "zzz"'), element)
    assert matches(parse_filter('type eq "home" or primary eq true'), element)


def test_resources_match_on_any_value_of_a_multi_valued_attribute() -> None:
    resource = {
        "userName": "bjensen",
        "name": {"familyName": "Jensen"},
        "emails": [{"value": "a@x.test", "type": "home"}, {"value": "b@y.test", "type": "work"}],
    }
    assert matches(parse_filter('emails.value ew "@y.test"'), resource)
    assert matches(parse_filter('emails eq "a@x.test"'), resource)
    assert matches(parse_filter('emails[type eq "work" and value sw "b"]'), resource)
    assert not matches(parse_filter('emails[type eq "work" and value sw "a"]'), resource)
    assert matches(parse_filter('name.familyName eq "jensen" and username pr'), resource)


def test_ordering_a_boolean_is_refused() -> None:
    with pytest.raises(ScimError) as caught:
        matches(parse_filter("primary gt true"), {"primary": True})
    assert caught.value.scim_type == "invalidFilter"
