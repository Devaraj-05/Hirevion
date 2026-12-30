"""The question quality gate (C9, ADR-0108): what a question must be before a candidate is asked it.

An AI-written question reaches a candidate with nobody reading it first, so every one passes two
checks, and one a recruiter writes or rewords gets the same checks as advice:

1. **Rules** (`rule_problems`): exactly one question, a length that can be followed by ear, on the
   skill, not answerable with yes or no, no trivia, no hint of the answer, no leading words,
   nothing about who the candidate is and nothing confidential. Plain code: the same text always
   gets the same result.
2. **A critic** (`criticise`): one call to the model for the whole batch, for what rules can't see
   (the wrong level, two tasks in one sentence, wording that only makes sense on paper).

A critic that can't be reached never costs an interview its questions: they are kept on the rules
alone, and say so.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import AiContext, AiError, ChatMessage, LLMService
from hirevion_core.engine.guardrails import safe_question, words
from hirevion_core.engine.planner import concept_key, said
from hirevion_core.interview_languages import DEFAULT, gloss, pack_for, pack_of_text
from hirevion_core.interviews.generation import prompt_block
from hirevion_core.protected_topics import protected_topic

log = logging.getLogger(__name__)

PURPOSE = "questions.critic"
PROMPT_VERSION = "question-critic-v1"
WORDS_MIN, WORDS_MAX = 8, 45
"""A shorter question says too little to answer well; a longer one can't be held in the head."""
FOLLOW_UP_WORDS = (4, 35)
CRITIC_BATCH = 30
"""At most this many questions in one critic call."""
_PROMPT = (files("hirevion_core.interviews") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)

CriticCode = Literal[
    "one_question",
    "unclear",
    "off_skill",
    "wrong_level",
    "yes_no",
    "trivia",
    "answer_given",
    "protected",
    "secret",
    "leading",
]
Code = Literal[CriticCode, "not_a_question", "length", "unsayable"]
CRITIC_CODES: tuple[str, ...] = get_args(CriticCode)
MESSAGES: dict[str, str] = {
    "one_question": "It asks more than one thing: ask one, and leave the rest to a follow-up",
    "not_a_question": "It doesn't end as a question",
    "length": f"A question that is heard needs {WORDS_MIN} to {WORDS_MAX} words",
    "off_skill": "It is about another skill than the one it is listed under",
    "wrong_level": "It is clearly easier or harder than its level",
    "yes_no": "It can be answered with yes or no: ask how, why or what instead",
    "trivia": "It asks for a fact to remember (a version, a date, a name), not for a skill",
    "answer_given": "The question gives its own answer away",
    "protected": "It asks about something personal that a hiring decision may not use",
    "secret": "It asks for a company's confidential information",
    "leading": "It hints at the answer or passes judgement",
    "unclear": "It isn't clear when heard once, without the job or the resume in front of you",
    "unsayable": "It holds formatting, scores or instructions that can't be read aloud",
    "duplicate": "It asks what another question of this interview already asks",
    "quote": "It quotes something the resume doesn't say",
    "type": "It isn't a kind of question an interview asks",
    "concept": "It doesn't say what it tests",
    "language": "It isn't in the language of the interview",
    "no_expected_points": "It is a new question now: say what a strong answer covers, so the "
    "answer can be scored",
}


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    message: str
    by: Literal["rule", "critic"] = "rule"


def problem(
    code: str, by: Literal["rule", "critic"] = "rule", message: str | None = None
) -> Problem:
    return Problem(code, message or MESSAGES[code], by)


# Rules

_ASKING = r"how|what|why|when|which|where|who|whose"
_JOINED = re.compile(
    rf"(?:[,;]|\band\b|\bor\b|\bthen\b)\s+(?:(?:and|or|then|also)\s+)*(?:{_ASKING})\b"
    r"(?!\s+(?:to|not)\b)(?!\s*\?)",
    re.IGNORECASE,
)
_ASKS_FIRST = re.compile(r"^(?:how|what|why|which|who|whose)\b", re.IGNORECASE)
_AUXILIARY = (
    r"do|does|did|is|are|was|were|am|can|could|has|have|had|will|would|should|shall|may|might"
)
_CLOSED = re.compile(rf"(?:^|[,;:]\s+(?:and\s+|so\s+|then\s+)?)(?:{_AUXILIARY})\s", re.IGNORECASE)
_OPEN = re.compile(
    r"\b(?:how|why|what|which|where|who|whose|explain|describe|walk|talk|tell|give|show|share|"
    r"outline|compare|name|list|take|summari[sz]e|define|sketch|say)\b",
    re.IGNORECASE,
)
# Asks whether, however it goes on: "Do you know how…", "Have you ever…".
_WHETHER = re.compile(
    r"(?:^|[,;:]\s+)(?:do you (?:know|have|like|agree|think that|use)|have you (?:ever\s+)?\w+|"
    r"are you (?:familiar|comfortable|able|aware|good)|did you (?:ever\s+)?(?:use|know|work|like)|"
    r"can you (?:use|write|code|work))\b",
    re.IGNORECASE,
)
_TRIVIA = re.compile(
    r"\b(?:which|what)\s+(?:exact\s+|specific\s+|[\w.#+]+\s+)?(?:version|release|year|edition)\b"
    r"[^?]*\b(?:first|introduced|added|released|removed|deprecated|came|come|began|started|"
    r"latest|newest|created|founded|supported)\b|"
    r"\bwho\s+(?:first\s+)?(?:created|invented|founded)\b|"
    r"\bwhen\s+was\s+[\w.#+ ]+\s+(?:released|created|introduced|founded)\b|"
    r"\bwhat\s+(?:does|do)\s+(?:the\s+)?(?:acronym\s+|letters\s+|abbreviation\s+)?[\w.#+/]+\s+"
    r"stand\s+for\b|"
    r"\b(?:what|which)\s+(?:is|was)\s+the\s+(?:latest|newest|current)\s+(?:\w+\s+)?version\b|"
    r"\b(?:what|which)\b[^?]{0,60}\b(?:introduced|added|released|removed|deprecated|new)\s+"
    r"(?:in|with|since)\s+(?:[\w.#+]+\s+){0,2}v?\d+(?:\.\d+)*\b|"
    r"\b(?:what|which)\s+(?:is|was)\s+the\s+default\s+(?:\w+\s+)?port\b",
    re.IGNORECASE,
)
_LEADING = re.compile(
    r"\b(?:obviously|surely|of\s+course|needless\s+to\s+say|everyone\s+knows|"
    r"as\s+(?:you|we)\s+(?:all\s+)?(?:surely\s+)?know|as\s+an\s+expert|"
    r"even\s+a\s+(?:beginner|junior)|"
    r"(?:simple|easy|basic|trick|tricky|obvious)\s+question(?!-)|"
    r"impressive|brilliant|terrible|stupid|silly|ridiculous|"
    r"(?:only|right|correct)\s+(?:sensible\s+|sane\s+)?(?:choice|answer)\s+is)\b|"
    r"(?<!why )(?<!when )\b(?:do|does|did|is|are|was|were|would|should|could|can|has|have|wo)"
    r"n'?t\s+(?:you|it|that|this|we|they)\b|"
    r",\s*(?:right|correct|no|yes|agreed)\s*\?",
    re.IGNORECASE,
)
_OWN_EMPLOYER = (
    r"(?:your|our)\s+(?:(?:current|present|previous|former|last|old)\s+)*"
    r"(?:employer|company|client|customer|organisation|organization|firm)s?"
)
_FIGURES = (
    r"(?:source\s+code|revenue|profits?|margins?|budget|pricing|roadmap|client\s+list|"
    r"customer\s+list|salar(?:y|ies)|passwords?|credentials|api\s+keys?)"
)
_SECRET = re.compile(
    r"\b(?:confidential|proprietary|trade\s+secrets?|under\s+(?:an?\s+)?nda|insider)\b"
    r"(?=[^?]*\b(?:you|your|our)\b)|"
    rf"(?<!how )\b(?:(?:can|could|would|will)\s+you\s+(?:share|reveal|disclose|give|show|tell)|"
    rf"(?:share|reveal|disclose|give|show|tell)\s+(?:me|us))\b[^?]{{0,50}}\b{_FIGURES}\b|"
    rf"\b{_FIGURES}\s+(?:of|at)\s+{_OWN_EMPLOYER}\b|"
    rf"\b{_OWN_EMPLOYER}'s?\s+(?:internal\s+|unreleased\s+)?{_FIGURES}\b|"
    r"\b(?:salary|pay)\s+(?:band|range|budget)\s+(?:for|of)\s+(?:this|the)\s+(?:role|job)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?।])\s+")


def _word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


_STOP = _word_set(
    """a an and are as at be by for from how in into is it its of on or that the their them this
    to what when where which while who why will with would you your do does did can could
    should"""
)
_TYPOGRAPHY = str.maketrans({"\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"'})


def _plain(text: str) -> str:
    """`text` on one line with straight quotes, as the rules read it."""
    return " ".join(text.translate(_TYPOGRAPHY).split())


def spoken_words(text: str) -> int:
    """How many words `text` has when it is said aloud ("read/write" is two)."""
    return len(words(re.sub("[/\u2013\u2014]", " ", text)))


def _asked(text: str) -> str:
    """The sentence that asks: the last one, after any scene-setting."""
    return _SENTENCE.split(text.strip())[-1]


def _stem(word: str) -> str:
    for ending in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def _content(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9+#]+", gloss(text).lower()) if w not in _STOP}


def gives_answer(text: str, concepts: Iterable[str], skill: str = "") -> bool:
    """Whether the question already says most of what a strong answer is expected to say."""
    inside = _content(text)
    known = _content(skill)
    points = [wanted for concept in concepts if (wanted := _content(concept) - known)]
    if not points:
        return False
    given = sum(1 for wanted in points if wanted <= inside)
    return given / len(points) >= 0.6


def _names(text: str, skill: str) -> bool:
    return f" {concept_key(skill)} " in f" {concept_key(text)} "


def off_skill(wording: str, skill: str, others: Iterable[str]) -> bool:
    """Whether `wording` names another skill of the interview and not the one it is for."""
    if _names(wording, skill):
        return False
    return any(_names(wording, other) for other in others if other.casefold() != skill.casefold())


def _yes_no(text: str) -> bool:
    """Whether "yes" or "no" answers it: it opens with a verb ("Would you…"), whatever scene is
    set before the comma, and never goes on to ask how, why or what."""
    asked = _asked(text)
    closed = pack_of_text(text).closed_question
    if closed is not None:
        return bool(closed.search(asked))
    if _WHETHER.search(asked):
        return True
    opened = _CLOSED.search(asked)
    if opened is None or _OPEN.search(asked[: opened.start()] if opened.start() else ""):
        return False
    return not _OPEN.search(asked[opened.end() :])


def _several(text: str) -> bool:
    if text.count("?") > 1:
        return True
    asked = _asked(text)
    joined = len(_JOINED.findall(asked))
    return joined >= (2 if _ASKS_FIRST.match(asked) else 3)


def rule_problems(
    text: str,
    *,
    skill: str,
    concepts: Iterable[str] = (),
    other_skills: Iterable[str] = (),
    concept: str = "",
) -> list[Problem]:
    """What is wrong with `text` as a spoken question, by the rules; the worst first. Empty when
    nothing is."""
    plain = _plain(text)
    found: list[str] = []
    if protected_topic(plain) is not None:
        found.append("protected")
    if _SECRET.search(plain):
        found.append("secret")
    if not plain.endswith("?"):
        found.append("not_a_question")
    elif safe_question(plain) is None and "protected" not in found:
        found.append("unsayable")
    if _several(plain):
        found.append("one_question")
    if not WORDS_MIN <= spoken_words(plain) <= WORDS_MAX:
        found.append("length")
    if off_skill(f"{plain} {concept}", skill, other_skills):
        found.append("off_skill")
    if _yes_no(plain):
        found.append("yes_no")
    if _TRIVIA.search(plain):
        found.append("trivia")
    if gives_answer(plain, concepts, skill):
        found.append("answer_given")
    if _LEADING.search(plain):
        found.append("leading")
    return [problem(code) for code in found]


def statement_problems(text: str) -> list[Problem]:
    """What rules a coding question's statement out, besides `safe_statement`."""
    found = ["protected"] if protected_topic(text) is not None else []
    if _SECRET.search(_plain(text)):
        found.append("secret")
    return [problem(code) for code in found]


FOLLOW_UP_BLOCKERS = frozenset(
    {"protected", "secret", "not_a_question", "unsayable", "one_question", "trivia", "leading"}
)


def follow_up(text: str | None, question: str) -> str | None:
    """A follow-up's wording when it is fit to say after `question`, else None: the same guards
    as a question, though it may be short and may lean on what was just said."""
    safe = safe_question(text)
    if safe is None or said(safe) == said(question):
        return None
    low, high = FOLLOW_UP_WORDS
    if not low <= spoken_words(safe) <= high:
        return None
    if any(p.code in FOLLOW_UP_BLOCKERS for p in rule_problems(safe, skill="")):
        return None
    return safe


def follow_up_rules(prompts: Mapping[str, str | None], question: str) -> list[dict[str, Any]]:
    """The follow-ups for a strong, a partial and a weak answer that pass the guards, as the
    engine reads them. `by` says the AI wrote them, not the library."""
    return [
        {"when": when, "prompt": prompt, "by": "ai"}
        for when in ("strong", "partial", "weak")
        if (prompt := follow_up(prompts.get(when), question)) is not None
    ]


# The critic


@dataclass(frozen=True, slots=True)
class Asked:
    """A question as the critic reads it."""

    text: str
    skill: str
    level: str
    concepts: Sequence[str] = ()


class Verdict(BaseModel):
    number: int
    problems: list[CriticCode] = Field(default_factory=list, max_length=len(CRITIC_CODES))
    reason: str = Field("", max_length=300)


class Verdicts(BaseModel):
    verdicts: list[Verdict] = Field(default_factory=list, max_length=CRITIC_BATCH)


def critic_message(job_title: str, questions: Sequence[Asked]) -> str:
    listed = [
        {
            "number": number,
            "skill": question.skill,
            "level": question.level,
            "question": question.text,
            "expected_concepts": list(question.concepts),
        }
        for number, question in enumerate(questions, start=1)
    ]
    return "\n\n".join(
        [
            prompt_block("job", job_title),
            prompt_block("questions", json.dumps(listed, ensure_ascii=False, indent=1)),
        ]
    )


async def _one_batch(
    llm: LLMService,
    organization_id: UUID,
    refs: Mapping[str, str],
    job_title: str,
    questions: Sequence[Asked],
    language: str = DEFAULT,
) -> list[list[Problem] | None]:
    """Each question's problems in one call; None for one the critic didn't answer for."""
    context = AiContext(
        organization_id=organization_id,
        purpose=PURPOSE,
        prompt_version=PROMPT_VERSION,
        input_refs=dict(refs),
    )
    messages: list[ChatMessage] = [
        {"role": "system", "content": _PROMPT + pack_for(language).prompts.critic},
        {"role": "user", "content": critic_message(job_title, questions)},
    ]
    try:
        result = await llm.complete(context, messages, Verdicts, tier="strong")
    except AiError as error:
        log.warning("The question critic couldn't be reached; the rules stand alone: %s", error)
        return [None] * len(questions)
    out: list[list[Problem] | None] = [None] * len(questions)
    for verdict in result.value.verdicts:
        if 1 <= verdict.number <= len(questions):
            reason = " ".join(verdict.reason.split())
            out[verdict.number - 1] = [
                problem(code, "critic", f"{MESSAGES[code]}. {reason}" if reason else None)
                for code in dict.fromkeys(verdict.problems)
            ]
    return out


async def criticise(
    llm: LLMService,
    organization_id: UUID,
    refs: Mapping[str, str],
    job_title: str,
    questions: Sequence[Asked],
    language: str = DEFAULT,
) -> list[list[Problem] | None]:
    """The critic's problems per question, in order: empty when it found none, None when it said
    nothing about that question (unreachable, or left out of its reply)."""
    out: list[list[Problem] | None] = []
    for start in range(0, len(questions), CRITIC_BATCH):
        batch = questions[start : start + CRITIC_BATCH]
        out += await _one_batch(llm, organization_id, refs, job_title, batch, language)
    return out


def _mock_critic(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    """The mock profile's critic finds nothing: it can't judge wording, and says so by passing
    every question, so only the rules are tested without a real model."""
    numbers = re.findall(r'^\s*"number": (\d+),$', messages[-1]["content"], re.MULTILINE)
    return {"verdicts": [{"number": int(n), "problems": [], "reason": ""} for n in numbers]}


respond_with(PURPOSE, _mock_critic)


@dataclass(slots=True)
class GateReport:
    """What the gate did while one plan was written."""

    written: int = 0
    """Questions the AI wrote that were looked at."""
    kept: int = 0
    turned_away: Counter[str] = field(default_factory=Counter)
    """How many were refused, by the first reason found (`MESSAGES`' codes)."""
    rounds: int = 0
    """Times more were asked for, to replace refused ones."""
    unchecked: int = 0
    """Questions kept on the rules alone, because the critic gave no answer for them."""

    @property
    def refused(self) -> int:
        return sum(self.turned_away.values())
