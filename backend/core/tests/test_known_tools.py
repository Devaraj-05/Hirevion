"""The list of known hidden interview helpers (Q117): every entry says where it was read, a rule
never fires on a program's name alone, and the platform's own catalogue decides first."""

from __future__ import annotations

from datetime import date

import pytest

from hirevion_core.models.proctoring import RULE_MATCHES
from hirevion_core.proctoring.known_tools import CATEGORY, known_tool_rules, known_tools

TOOLS = known_tools()["tools"]


def test_the_list_has_a_version_and_the_day_it_was_checked() -> None:
    assert known_tools()["version"] >= 1
    date.fromisoformat(known_tools()["checked_on"])
    assert len({tool["name"] for tool in TOOLS}) == len(TOOLS) >= 15


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: str(tool["name"]))
def test_every_tool_is_sourced_and_its_rules_can_be_matched(tool: dict[str, object]) -> None:
    sources = tool["sources"]
    assert isinstance(sources, list) and sources
    assert all(str(url).startswith("https://") for url in sources)
    assert tool["origin"] in ("commercial", "open_source")
    rules = tool["rules"]
    assert isinstance(rules, list)
    if not rules:
        # A tool nothing can name is still listed, with the reason.
        assert tool["no_rule_because"]
    for rule in rules:
        assert rule["match"] in RULE_MATCHES and len(rule["value"].strip()) >= 4
        assert all(item["match"] in RULE_MATCHES and item["value"] for item in rule.get("with", []))
        if rule["match"] == "name":
            assert rule["with"], "a name alone never blocks"
            assert rule["value"] == tool["process_name"]
        if rule["match"] == "publisher":
            assert rule["value"] == tool["publisher"]


def test_each_rule_is_listed_once_under_the_ai_assistant_category() -> None:
    rules = known_tool_rules()
    keys = [(rule["match"], rule["value"].lower()) for rule in rules]
    assert len(keys) == len(set(keys)) and ("window_title", "interview coder") in keys
    assert {rule["category"] for rule in rules} == {CATEGORY}
    # A caller that changes its copy changes nobody else's.
    rules[0]["value"] = "changed"
    assert known_tool_rules()[0]["value"] != "changed"


def test_a_rule_the_platform_already_has_is_not_repeated() -> None:
    rules = known_tool_rules([("window_title", "INTERVIEW CODER"), ("name", "cluely")])
    values = {(rule["match"], rule["value"]) for rule in rules}
    assert ("window_title", "Interview Coder") not in values and ("name", "cluely") not in values
    assert ("window_title", "Verve AI") in values
