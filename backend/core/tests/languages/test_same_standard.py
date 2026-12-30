# ruff: noqa: E501 -- a Hindi letter is wider than it looks to the check
"""One standard in every language (ADR-0161): the same answers, given in English and in Hindi, earn
the same. What the candidate really said stays the evidence, with its translation beside it.

The mock profile grades by rules, so this proves the pipeline treats the two alike (the reading,
the quotes, the caps, the weights). Whether a real model does is measured with
`hv eval-interviews --live` on a set in both languages, which a Hindi speaker has to write."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.registry import DIMENSIONS, rubric_from_policy
from hirevion_core.evaluation.scoring import (
    QuestionEvaluator,
    QuestionScore,
    build_request,
    digest,
)
from hirevion_core.interview_languages import PACKS
from hirevion_core.interviews.templates import BUILT_IN_DEFAULTS

from ..evaluation.factory import CONCEPTS, ORG, PARTIAL, QUESTION, STRONG, WEAK, make_case

RUBRIC = rubric_from_policy(BUILT_IN_DEFAULTS["rubric"])
NEAR = 1.0
"""Points of ten that a dimension may differ by; the overall score by half of it."""


@dataclass(frozen=True)
class Script:
    """One question with the same three answers in both languages."""

    name: str
    english: str
    hindi: str
    concepts: Sequence[str]
    answers: Sequence[tuple[str, str]]


SCRIPTS = [
    Script(
        "slow query",
        QUESTION,
        "कोई query धीमी क्यों है, यह आप कैसे पता करते हैं?",
        CONCEPTS,
        [
            (
                STRONG,
                "असली plan देखने के लिए मैं EXPLAIN ANALYZE चलाता हूँ। बड़ी table पर sequential scan सबसे "
                "पहली चीज़ है जिसे मैं देखता हूँ। फिर मैं देखता हूँ कि table की statistics ताज़ा हैं, क्योंकि पुरानी "
                "statistics से planner गलत चुनता है। Production में मैंने बदलाव को पहले और बाद में measure "
                "किया, और index जोड़ने के trade-offs की तुलना की।",
            ),
            (
                PARTIAL,
                "मैं explain analyze चलाकर plan देखता हूँ। Production में मैंने इसे एक बार measure किया था।",
            ),
            (WEAK, "मुझे पक्का नहीं पता, शायद यह उसे तेज़ करने के बारे में कुछ है।"),
        ],
    ),
    Script(
        "queue",
        "Why would you put a message queue between two services?",
        "दो services के बीच message queue क्यों रखी जाती है?",
        ["decouple services", "retry failed messages", "absorb spikes"],
        [
            (
                "A queue decouples the services, so one can be down while the other keeps working. "
                "It absorbs spikes because the messages wait instead of overloading the consumer. "
                "For example, I used one for emails, and we retry failed messages with a delay.",
                "Queue services को decouple करती है, इसलिए एक बंद हो तो भी दूसरी काम करती रहती है। वह "
                "spikes को absorb करती है क्योंकि messages इंतज़ार करते हैं, consumer पर load डालने के बजाय। "
                "उदाहरण के लिए, मैंने इसे emails के लिए इस्तेमाल किया, और हम failed messages को थोड़ी देर बाद "
                "retry करते हैं।",
            ),
            (
                "It decouples the services, so they don't call each other directly.",
                "यह services को decouple करती है, इसलिए वे एक दूसरे को सीधे call नहीं करतीं।",
            ),
        ],
    ),
]
PAIRS = [
    pytest.param(script, english, hindi, id=f"{script.name} {n}")
    for script in SCRIPTS
    for n, (english, hindi) in enumerate(script.answers, start=1)
]


async def judged(question: str, answer: str, concepts: Sequence[str]) -> QuestionScore:
    case = make_case(answer, text=question, concepts=concepts)
    return await QuestionEvaluator(offline_llm()[0]).evaluate(ORG, case, RUBRIC, refs={})


@pytest.mark.parametrize(("script", "english", "hindi"), PAIRS)
async def test_the_same_answer_earns_the_same_in_both_languages(
    script: Script, english: str, hindi: str
) -> None:
    ours = await judged(script.english, english, script.concepts)
    theirs = await judged(script.hindi, hindi, script.concepts)
    apart = {
        name: (ours.dimensions[name].score, theirs.dimensions[name].score)
        for name in DIMENSIONS
        if abs(ours.dimensions[name].score - theirs.dimensions[name].score) > NEAR
    }
    assert not apart, apart
    assert abs(ours.overall - theirs.overall) <= NEAR / 2, (ours.overall, theirs.overall)
    assert set(ours.missing_concepts) == set(theirs.missing_concepts)
    assert ours.unsupported == theirs.unsupported


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda script: script.name)
async def test_answers_are_ranked_the_same_in_both_languages(script: Script) -> None:
    english = [
        (await judged(script.english, a, script.concepts)).overall for a, _ in script.answers
    ]
    hindi = [(await judged(script.hindi, a, script.concepts)).overall for _, a in script.answers]
    assert english == sorted(english, reverse=True) and hindi == sorted(hindi, reverse=True)


async def test_the_evidence_is_what_was_said_with_its_translation_beside_it() -> None:
    script = SCRIPTS[0]
    score = await judged(script.hindi, script.answers[0][1], script.concepts)
    cited = [item for name in DIMENSIONS for item in score.dimensions[name].evidence]
    assert cited
    for item in cited:
        assert item.quote in script.answers[0][1]  # verified against the transcript, as ever
        assert PACKS["hi"].written_in(item.quote)
        assert item.translation and item.as_json()["translation"] == item.translation


async def test_an_answer_in_english_is_judged_by_the_request_it_always_was() -> None:
    request = build_request(make_case(STRONG))
    assert "answer_language" not in request
    score = await judged(QUESTION, STRONG, CONCEPTS)
    assert score.input_digest == digest(request)
    for name in DIMENSIONS:
        assert all("translation" not in e.as_json() for e in score.dimensions[name].evidence)


async def test_who_answers_in_the_other_language_is_judged_in_the_one_they_spoke() -> None:
    """Nobody loses points for changing the language, in either direction."""
    script = SCRIPTS[0]
    english, hindi = script.answers[0]
    same = await judged(script.english, english, script.concepts)
    crossed = await judged(script.english, hindi, script.concepts)
    back = await judged(script.hindi, english, script.concepts)
    assert abs(same.overall - crossed.overall) <= NEAR
    assert abs(same.overall - back.overall) <= NEAR
