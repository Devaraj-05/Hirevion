"""Speech recognition and speech style never become a score (ADR-0107)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from hirevion_core.evaluation.aggregate import SYNTHESIS_PURPOSE, Synthesizer, aggregate
from hirevion_core.evaluation.evidence import Turn
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.registry import DIMENSIONS, rubric_from_policy
from hirevion_core.evaluation.scoring import PURPOSE, QuestionEvaluator
from hirevion_core.evaluation.speech import (
    LOW_CONFIDENCE_FLAG,
    LOW_TRANSCRIPT_CONFIDENCE,
    SPEECH_STYLE_FLAG,
    answer_confidence,
    is_low,
    mentions_speech_style,
)

from .factory import ORG, STRONG, make_case

EVEN = rubric_from_policy(None)
REFS = {"interview": "iv-1", "evaluation": "ev-1"}


def turn(text: str, confidence: float | None) -> Turn:
    return Turn(1, text, 0, 1000, "q1", confidence)


def test_an_answers_confidence_is_weighted_by_the_words() -> None:
    long, short = "one two three four five six seven eight nine", "ten"
    assert answer_confidence([turn(long, 0.9), turn(short, 0.4)]) == 0.85
    assert answer_confidence([turn(long, 0.9), turn(short, None)]) == 0.9
    assert answer_confidence([turn(long, None)]) is None
    assert is_low(LOW_TRANSCRIPT_CONFIDENCE - 0.01) and not is_low(LOW_TRANSCRIPT_CONFIDENCE)
    assert not is_low(None)


async def test_an_answer_heard_badly_is_flagged_and_its_score_is_unchanged() -> None:
    llm, _ = offline_llm()
    evaluator = QuestionEvaluator(llm)
    case = make_case(STRONG)
    unclear = replace(case, turns=[replace(t, confidence=0.55) for t in case.turns])
    plain = await evaluator.evaluate(ORG, case, EVEN, refs=REFS)
    flagged = await evaluator.evaluate(ORG, unclear, EVEN, refs=REFS)
    assert flagged.confidence == 0.55 and LOW_CONFIDENCE_FLAG in flagged.flags
    assert plain.confidence is None and LOW_CONFIDENCE_FLAG not in plain.flags
    assert flagged.overall == plain.overall


@pytest.mark.parametrize(
    "text",
    [
        "The candidate has a strong accent, which made parts hard to follow.",
        "Poor pronunciation of technical terms.",
        "Speaks fluently and with confidence.",
        "The answer had many filler words.",
        "Limited English, but the idea is there.",
        "Clear for a non-native speaker.",
        "Several grammatical errors.",
    ],
)
def test_words_about_how_someone_speaks_are_found(text: str) -> None:
    assert mentions_speech_style(text)


@pytest.mark.parametrize(
    "text",
    [
        "Explains the plan in a clear order, from the scan to the index.",
        "Uses an accent colour for the button and an accent-insensitive collation.",
        "Knows that a fluent interface returns the builder.",
        "The language of the query matters less than the plan.",
        "Did not explain how the grammar of the parser resolves the conflict.",
    ],
)
def test_technical_words_are_left_alone(text: str) -> None:
    assert not mentions_speech_style(text)


def reply(rationale: str, **changes: Any) -> dict[str, Any]:
    dimension = {"score": 7.0, "quotes": ["run EXPLAIN ANALYZE"], "rationale": rationale}
    return {
        **{name: dict(dimension) for name in DIMENSIONS},
        "missing_concepts": [],
        "note": "",
        **changes,
    }


async def test_a_rationale_about_an_accent_is_dropped_and_flagged() -> None:
    llm, _ = offline_llm()
    llm.scripted[PURPOSE] = reply(
        "Names the plan and the scan.",
        communication={
            "score": 3.0,
            "quotes": ["run EXPLAIN ANALYZE"],
            "rationale": "The heavy accent makes it hard to follow.",
        },
        note="Good content despite the pronunciation.",
        missing_concepts=["fluency in English", "table statistics"],
    )
    score = await QuestionEvaluator(llm).evaluate(ORG, make_case(STRONG), EVEN, refs=REFS)
    assert score.dimensions["communication"].rationale == ""
    assert score.dimensions["correctness"].rationale == "Names the plan and the scan."
    assert score.note == "" and score.missing_concepts == ["table statistics"]
    assert SPEECH_STYLE_FLAG in score.flags


async def test_the_synthesis_drops_findings_about_how_the_candidate_speaks() -> None:
    llm, _ = offline_llm()
    case = make_case(STRONG)
    scores = [await QuestionEvaluator(llm).evaluate(ORG, case, EVEN, refs=REFS)]
    llm.scripted[SYNTHESIS_PURPOSE] = {
        "strengths": [
            {"text": "Reads the real plan.", "skill": None, "quotes": ["run EXPLAIN ANALYZE"]},
            {"text": "Fluent English.", "skill": None, "quotes": ["run EXPLAIN ANALYZE"]},
        ],
        "knowledge_gaps": [{"text": "Mispronounced terms.", "skill": None, "quotes": []}],
        "follow_up_performance": {"summary": "", "quotes": []},
        "communication": {
            "summary": "A noticeable accent, but clear.",
            "quotes": ["run EXPLAIN ANALYZE"],
        },
    }
    result = aggregate(scores, [], EVEN)
    synthesis = await Synthesizer(llm).synthesize(ORG, scores, [case], result, EVEN, refs=REFS)
    assert [item.text for item in synthesis.strengths] == ["Reads the real plan."]
    assert synthesis.gaps == [] and synthesis.communication.summary == ""
    assert synthesis.speech_style
