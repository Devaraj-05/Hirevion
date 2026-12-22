"""Known hidden interview helpers, as data (Q117).

`known_tools.json` lists the tools, what is publicly known of each, where it was read, and the
rules that recognise them. `build_policy` adds those rules to the blocked ones of every interview,
beside the platform's catalogue in the database, so a new version of the list ships with the
server and needs no migration. The rules are matched on the candidate's computer like any other.

A match is a signal for a person to review, never proof. A renamed tool matches nothing here; the
desktop finds those by how their windows hide (`crates/monitor`, `WindowTracker`).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterable, Mapping
from functools import lru_cache
from importlib.resources import files
from typing import Any

CATEGORY = "ai_assistant"


@lru_cache(maxsize=1)
def known_tools() -> dict[str, Any]:
    """The list itself. Read only: every caller shares it."""
    source = files("hirevion_core.proctoring") / "known_tools.json"
    loaded: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
    return loaded


def _key(match: str, value: str) -> tuple[str, str]:
    # Matching ignores case on the desktop, so telling two rules apart does too.
    return match, value.strip().lower()


def known_tool_rules(catalogue: Iterable[tuple[str, str]] = ()) -> list[dict[str, Any]]:
    """The blocking rules of the list, each once. `catalogue` holds the `(match, value)` of the
    rules the platform and the organisation already have, switched-off ones included: those
    decide, so switching a rule off there also switches off its copy here."""
    seen = {_key(match, value) for match, value in catalogue}
    rules: list[dict[str, Any]] = []
    for tool in known_tools()["tools"]:
        for rule in tool["rules"]:
            key = _key(rule["match"], rule["value"])
            if key in seen:
                continue
            seen.add(key)
            body: Mapping[str, Any] = {**rule, "category": CATEGORY}
            rules.append(copy.deepcopy(dict(body)))
    return rules
