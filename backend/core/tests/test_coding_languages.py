"""The coding languages (audit Q9): one list, with the name people read for each."""

from __future__ import annotations

from typing import get_args

import pytest

from hirevion_core.access.errors import Invalid
from hirevion_core.coding.console import offered_languages
from hirevion_core.engine.planner import pick_coding
from hirevion_core.interviews import questions, templates
from hirevion_core.models import coding

from .engine.factory import library, make_context, make_state


def test_there_are_eight_languages_each_with_a_name() -> None:
    assert coding.CODING_LANGUAGES == (
        "python",
        "javascript",
        "typescript",
        "sql",
        "java",
        "csharp",
        "cpp",
        "go",
    )
    assert get_args(coding.CodingLanguage) == coding.CODING_LANGUAGES
    assert tuple(coding.LANGUAGE_NAMES) == coding.CODING_LANGUAGES
    assert coding.LANGUAGE_NAMES["csharp"] == "C#"
    assert coding.LANGUAGE_NAMES["cpp"] == "C++"


def test_the_library_and_the_templates_use_the_same_list() -> None:
    assert questions.CODING_LANGUAGES is coding.CODING_LANGUAGES
    assert templates.CODING_LANGUAGES is coding.CODING_LANGUAGES


def test_the_console_offers_a_question_in_the_new_languages() -> None:
    assert offered_languages(["Java", "csharp", "cobol"]) == ["java", "csharp"]


def test_a_template_takes_every_language_and_the_refusal_names_them_all() -> None:
    values = {**templates.BUILT_IN_DEFAULTS}
    values["coding"] = {
        "enabled": True,
        "languages": list(coding.CODING_LANGUAGES),
        "minutes": 20,
    }
    checked = templates._check_settings(values)
    assert checked["coding"]["languages"] == list(coding.CODING_LANGUAGES)
    values["coding"] = {"enabled": True, "languages": ["cobol"], "minutes": 20}
    with pytest.raises(Invalid) as refused:
        templates._check_settings(values)
    assert refused.value.code == "invalid-language"
    assert "Java, C#, C++ or Go" in refused.value.title


@pytest.mark.parametrize(
    ("skill", "text", "own", "chosen", "offered"),
    [
        # A query is written in SQL, whatever else was ticked.
        ("SQL", "Write a query for the ten best customers.", [], ["python", "sql"], ["sql"]),
        ("PostgreSQL", "Write a query for the ten best customers.", [], ["java"], ["sql"]),
        # A task about one language's own framework stays in that language.
        ("Spring Boot", "Write a method that retries a call.", [], ["python", "java"], ["java"]),
        ("Algorithms", "Write merge(rows).", [], ["go", "sql", "cpp"], ["go", "cpp"]),
        # A question written for some languages: those of them the recruiter chose, else its own.
        ("Python", "Write merge(rows).", ["python", "java"], ["java", "go"], ["java"]),
        ("Python", "Write merge(rows).", ["python"], ["go"], ["python"]),
    ],
)
def test_the_engine_offers_only_languages_that_suit_the_question(
    skill: str, text: str, own: list[str], chosen: list[str], offered: list[str]
) -> None:
    question = library(skill, "medium", text, type="coding", coding={"languages": chosen})
    wanted = {"enabled": True, "languages": chosen, "minutes": 12, "difficulty": "medium"}
    state = make_state(make_context(coding=wanted, questions=[question]))
    [pooled] = [q for q in state.pool if q.type == "coding"]
    pooled.languages = own  # as a pinned question, or one from before C9, may have them
    choice = pick_coding(state)
    assert choice is not None and choice.languages == offered
