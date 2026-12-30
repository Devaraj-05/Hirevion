"""Questions in the language an interview is held in (ADR-0161).

The AI writes an interview's own questions in its language. What people wrote (the library, the
template's pinned questions, a plan a recruiter reviewed before the language was changed) stays the
same question and is only put into other words here, when the plan is prepared, so nothing waits
for it during the interview. The original is kept beside it.

When the model can't be reached, or its wording fails the guards, the question is asked as it was
written: a question in the wrong language is better than one nobody checked.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import AiContext, AiError, ChatMessage, LLMService
from hirevion_core.engine.guardrails import safe_question, safe_statement
from hirevion_core.interview_languages import LanguagePack, pack_for

log = logging.getLogger(__name__)

PURPOSE = "questions.translate"
PROMPT_VERSION = "question-translate-v1"
BATCH = 15
_PROMPT = (files("hirevion_core.interviews") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)


@dataclass(frozen=True, slots=True)
class Wording:
    """A question's words, whatever holds it."""

    key: str
    text: str
    kind: Literal["spoken", "coding"] = "spoken"
    follow_ups: tuple[str, ...] = ()

    def as_json(self) -> dict[str, Any]:
        return {"text": self.text, "follow_ups": list(self.follow_ups)}


class Translated(BaseModel):
    key: str = Field(max_length=100)
    text: str = Field(max_length=2400)
    follow_ups: list[str] = Field(default_factory=list, max_length=6)


class TranslatedQuestions(BaseModel):
    questions: list[Translated] = Field(default_factory=list, max_length=BATCH)


def _fit(pack: LanguagePack, wording: Wording, found: Translated) -> Wording | None:
    """What came back, when it may be said and still is one question in the right language."""
    if len(found.follow_ups) != len(wording.follow_ups):
        return None
    if wording.kind == "coding":
        text = safe_statement(found.text)
    elif wording.text.rstrip().endswith("?"):
        text = safe_question(found.text)
    else:  # "Tell me about ...": a library question needn't end as one
        text = " ".join(found.text.split())
        text = text if safe_question(f"{text.rstrip('.।')}?") else None
    if text is None or not pack.written_in(text):
        return None
    if not all(safe_question(f"{one.rstrip('?.।')}?") for one in found.follow_ups):
        return None
    return Wording(wording.key, text, wording.kind, tuple(found.follow_ups))


async def in_language(
    llm: LLMService,
    organization_id: UUID,
    refs: Mapping[str, str],
    language: str,
    questions: Sequence[Wording],
) -> dict[str, Wording]:
    """`questions` in `language`, by key; one that is in it already, or that couldn't be put into
    it, is left out."""
    pack = pack_for(language)
    wanted = [q for q in questions if not pack.written_in(q.text)]
    out: dict[str, Wording] = {}
    for start in range(0, len(wanted), BATCH):
        batch = {q.key: q for q in wanted[start : start + BATCH]}
        request = {
            "language": pack.name,
            "questions": [
                {"key": q.key, "kind": q.kind, "text": q.text, "follow_ups": list(q.follow_ups)}
                for q in batch.values()
            ],
        }
        messages: list[ChatMessage] = [
            {"role": "system", "content": _PROMPT + pack.prompts.translate},
            {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
        ]
        context = AiContext(
            organization_id=organization_id,
            purpose=PURPOSE,
            prompt_version=PROMPT_VERSION,
            input_refs=dict(refs),
        )
        try:
            result = await llm.complete(context, messages, TranslatedQuestions, tier="strong")
        except AiError as error:
            log.warning("Questions couldn't be put into %s: %s", pack.name, error)
            continue
        for found in result.value.questions:
            wording = batch.get(found.key)
            fit = _fit(pack, wording, found) if wording is not None else None
            if fit is not None:
                out[fit.key] = fit
        if missing := batch.keys() - out.keys():
            log.warning("%d questions stay in the language they were written in", len(missing))
    return out


def _mock_translation(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    """The mock profile's translation: the right language and shape, with the original's first
    words so that no two are alike. Nothing in it is a real translation."""
    request = json.loads(messages[-1]["content"])
    hindi = request["language"] == "Hindi"

    def said(text: str, coding: bool) -> str:
        start = " ".join(text.rstrip("?.।").split()[:4])
        if not hindi:
            return f"In your own words, what would you say about this: {start}?"
        if coding:
            return (
                f"स्क्रीन पर दिए गए काम के लिए कोड लिखिए: {start}। लिखते हुए अपनी सोच "
                "बताते रहिए। उदाहरण भी वहीं दिया गया है।"
            )
        return f"अपने अनुभव से विस्तार में बताइए, इस बारे में आपका क्या कहना है: {start}?"

    return {
        "questions": [
            {
                "key": q["key"],
                "text": said(q["text"], q["kind"] == "coding"),
                "follow_ups": [said(one, False) for one in q["follow_ups"]],
            }
            for q in request["questions"]
        ]
    }


respond_with(PURPOSE, _mock_translation)
