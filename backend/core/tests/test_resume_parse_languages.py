"""A resume in another language is read with its own prompt, and kept in English with its own
words beside it (audit Q105, ADR-0136)."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from pydantic import BaseModel

from hirevion_core.ai.openai_compat import strict_schema
from hirevion_core.ai.types import AiContext, ChatMessage, LlmResult, Tier
from hirevion_core.candidates import intelligence
from hirevion_core.documents.originals import Originals, english_text
from hirevion_core.documents.resume import (
    PROMPT_VERSION,
    TRANSLATED_PROMPT_VERSION,
    ResumeExtraction,
    TranslatedExtraction,
    parse_resume,
    parser_of,
)
from hirevion_core.ids import uuid7
from hirevion_core.interviews.background import private_names
from hirevion_core.screening.blind import blind_text
from hirevion_core.screening.passages import resume_passages

from .language_resumes import RESUMES, answer, text_of

OTHERS = [code for code in RESUMES if code != "en"]


class Reader:
    """Answers the parse with `value`, and keeps what it was asked."""

    def __init__(self, value: dict[str, Any]) -> None:
        self.value = value
        self.messages: list[ChatMessage] = []
        self.context: AiContext | None = None

    async def complete[T: BaseModel](
        self,
        ctx: AiContext,
        messages: Sequence[ChatMessage],
        schema: type[T],
        *,
        tier: Tier = "fast",
    ) -> LlmResult[T]:
        self.messages, self.context = list(messages), ctx
        return LlmResult(schema.model_validate(self.value), "fake", 1, 1)


async def read(code: str, value: dict[str, Any] | None = None) -> tuple[dict[str, Any], Reader]:
    reader = Reader(answer(code) if value is None else value)
    text = text_of(code)
    result = await parse_resume(
        reader,  # type: ignore[arg-type]
        UUID(int=1),
        text,
        [text],
        document_id=uuid7(),
    )
    return result.profile, reader


def reasons(profile: dict[str, Any]) -> list[tuple[str, str]]:
    return [(one["field"], one["reason"]) for one in profile["warnings"]]


async def test_an_english_resume_is_read_as_before() -> None:
    profile, reader = await read("en")
    assert reader.context is not None and reader.context.prompt_version == PROMPT_VERSION
    assert reader.messages[-1]["content"].startswith("<resume>\n")
    assert profile["language"] == {"code": "en", "tested": True}
    assert "statements" not in profile and "original" not in str(profile)
    assert english_text(profile) == ""
    assert "translation" not in str(strict_schema(ResumeExtraction))


@pytest.mark.parametrize("code", OTHERS)
async def test_it_is_kept_in_english_with_its_own_words(code: str) -> None:
    profile, reader = await read(code)
    own, english = RESUMES[code], RESUMES["en"]
    assert reader.context is not None
    assert reader.context.prompt_version == TRANSLATED_PROMPT_VERSION == parser_of(profile)
    assert reader.messages[-1]["content"].startswith('<resume language="')
    assert profile["language"] == {"code": code, "tested": True}
    assert reasons(profile) == []

    (job,) = profile["positions"]
    assert (job["quote"], job["original"]) == (english["job"], own["job"])
    duty, lead = job["responsibilities"]
    assert (duty["quote"], duty["original"]) == (english["duty"], own["duty"])
    assert (lead["quote"], lead["original"]) == (english["lead"], own["lead"])
    # Where it stands is found by the resume's own words.
    assert (duty["page"], duty["section"]) == (1, "experience")
    assert [skill["name"] for skill in profile["skills"]] == ["Python", "Django", "PostgreSQL"]
    assert job["technologies"] == ["Python"]
    assert [one["quote"] for one in profile["statements"]] == [english["relocate"]]
    assert profile["name"]["value"] == own["name"]


@pytest.mark.parametrize("code", OTHERS)
async def test_rules_read_the_same_in_every_language(code: str) -> None:
    """The experience, the skills with their months, and the passages: what the score is made of."""
    profile, _ = await read(code)
    english, _ = await read("en")
    as_of = date(2026, 12, 23)
    mine, theirs = (intelligence.compute(one, as_of=as_of) for one in (profile, english))
    assert mine == theirs
    assert [p.text for p in resume_passages(profile)] == [p.text for p in resume_passages(english)]


async def test_made_up_words_are_left_out_in_any_language() -> None:
    value = answer("hi")
    value["positions"][0]["responsibilities"] += [
        # Not in the resume, however good its translation.
        {"text": "Ran the bank", "quote": "बैंक चलाया", "translation": "Ran the bank"},
        # In the resume, and about something else.
        {
            "text": "Kubernetes clusters",
            "quote": RESUMES["hi"]["lead"],
            "translation": "Led a team of five engineers",
        },
    ]
    profile, _ = await read("hi", value)
    assert len(profile["positions"][0]["responsibilities"]) == 2
    assert reasons(profile) == [("positions[0].responsibilities", "quote-not-found")] * 2


async def test_a_translation_with_another_number_is_marked() -> None:
    value = answer("de")
    value["positions"][0]["responsibilities"][0]["translation"] = (
        "Built payment APIs in Python that 120 teams use"
    )
    profile, _ = await read("de", value)
    duty = profile["positions"][0]["responsibilities"][0]
    assert duty["translation_unsure"] is True
    assert reasons(profile) == [("positions[0].responsibilities", "translation-numbers-differ")]
    # A small number may have been a word: "fünf" and 5.
    value = answer("de")
    value["positions"][0]["responsibilities"][1]["translation"] = "Led a team of 5 engineers"
    assert reasons((await read("de", value))[0]) == []


async def test_a_line_left_untranslated_stays_and_is_marked() -> None:
    value = copy.deepcopy(answer("ta"))
    value["positions"][0]["responsibilities"][0]["translation"] = None
    profile, _ = await read("ta", value)
    duty = profile["positions"][0]["responsibilities"][0]
    assert duty["quote"] == RESUMES["ta"]["duty"] and "original" not in duty
    assert duty["translation_unsure"] is True
    # Nothing in English says this job used Python, so the job isn't credited with it.
    assert reasons(profile) == [
        ("positions[0].responsibilities", "not-translated"),
        ("positions[0].technologies", "not-in-its-lines"),
    ]


# What is shown beside a finding


async def test_the_resumes_own_words_stand_beside_what_is_quoted() -> None:
    profile, _ = await read("hi")
    own, english = RESUMES["hi"], RESUMES["en"]
    originals = Originals(profile)
    assert originals.of(english["duty"]) == own["duty"]
    assert originals.of("payment APIs in Python") == own["duty"]  # part of a line
    both = f"{english['duty']} {english['lead']}"
    assert originals.of(both) == f"{own['duty']}\n{own['lead']}"
    assert originals.of("Kubernetes") is None
    found = {"skills": [{"evidence": [{"quote": english["lead"]}], "quote": None}]}
    assert originals.beside(found)["skills"][0]["evidence"] == [
        {"quote": english["lead"], "original": own["lead"]}
    ]
    assert Originals((await read("en"))[0]).beside(found) is found
    assert english["relocate"] in english_text(profile).split("\n")


async def test_the_name_stays_hidden_in_both_scripts() -> None:
    profile, _ = await read("hi")
    text = "Priya Sharma built payment APIs\nप्रिया शर्मा ने एपीआई बनाए\nBuilt payment APIs"
    assert blind_text(text, profile) == "Built payment APIs"
    assert {"Priya", "Sharma"} <= set(private_names(profile, ["प्रिया शर्मा"]))


def test_every_quote_has_a_place_for_its_translation() -> None:
    parts = strict_schema(TranslatedExtraction)["$defs"]
    quoted = [part for part in parts.values() if "quote" in part["properties"]]
    assert len(quoted) == len(parts) >= 9
    assert all("translation" in part["properties"] for part in quoted)
