"""A whole interview held in Hindi: every sentence the interviewer says is Hindi, from the
greeting to the last word, whatever the candidate does on the way (ADR-0161)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from hirevion_core.engine.analysis import Analysed, heuristic
from hirevion_core.engine.orchestrator import Orchestrator, Turn
from hirevion_core.engine.state import InterviewState
from hirevion_core.interview_languages import PACKS
from hirevion_core.interviews.plan import item

from ..engine.factory import NOW, PROFILE, library, make_context, make_state

HINDI = PACKS["hi"]
STRONG = (
    "Pool connections को खुला रखता है, ताकि हर request पर नया connection न खोलना पड़े और हम "
    "connections को reuse करें। उसका maximum pool size होता है, और जब सारे connections busy हों तो "
    "caller wait timeout तक इंतज़ार करता है, क्योंकि database की भी एक limit होती है।"
)
PARTIAL = "Pool से हम connections को reuse करते हैं, इसलिए load बढ़ने पर भी service तेज़ रहती है।"
WEAK = "शायद database के लिए कुछ होता है, मुझे ठीक से याद नहीं।"
CONCEPTS = ["reuse connections", "maximum pool size", "wait timeout"]
SAID = (
    STRONG,
    PARTIAL,
    "सवाल फिर से बोलिए",
    WEAK,
    "मुझे थोड़ा सोचने दीजिए",
    STRONG,
    "कोई हिंट दीजिए",
    PARTIAL,
    "कितना समय बचा है?",
    "मुझे नहीं पता",
    "क्या आप एक रोबोट हैं?",
    STRONG,
    "मेरा इंटरव्यू कैसा जा रहा है?",
    "Can we do this in English please?",
)


def hindi_state(**context: object) -> InterviewState:
    plan = [
        item(
            f"plan:{n}",
            skill=skill,
            difficulty=level,
            type="scenario",
            text=f"{skill} के काम में situation {n} को production के अंदर कैसे सँभाला जाए?",
            concept=f"{skill} situation {n}",
            expected_concepts=CONCEPTS,
            source="generated",
            source_ref={"from": "job"},
            follow_up_rules=[],
        )
        for n, (skill, level) in enumerate(
            [
                (skill, level)
                for skill in ("Python", "PostgreSQL")
                for level in ("easy", "medium", "hard", "medium")
            ],
            start=1,
        )
    ]
    made = make_context(profile=PROFILE, questions=[], **context)  # type: ignore[arg-type]
    return make_state(replace(made, language="hi-IN", plan=plan, plan_version=1))


def hold(state: InterviewState) -> list[Turn]:
    engine = Orchestrator()
    now = NOW
    turns = [engine.begin(state, now)]
    for n in range(80):
        if state.ended:
            break
        now += timedelta(seconds=75)
        question = state.current
        assert question is not None
        if question.kind == "coding":
            turns.append(engine.submit_code(state, now, language="python", chars=80))
            continue
        if question.kind == "introduction":
            text = "मैं पाँच साल से backend engineer के तौर पर Python में services बना रहा हूँ।"
        elif question.kind == "final":
            text = "क्या यह role remote है?" if state.faq_asked == 0 else "नहीं, बस इतना ही।"
        else:
            text = SAID[n % len(SAID)]
        analysed = None
        if engine.needs_analysis(state, text):
            found = heuristic(question.text, text, question.expected_concepts, question.skill)
            analysed = Analysed(found, "heuristic")
        turns.append(engine.answer(state, text, now, analysed=analysed))
    assert state.ended, "the interview never finished"
    return turns


def test_a_hindi_interview_is_hindi_from_the_first_word_to_the_last() -> None:
    state = hindi_state(
        faq=(("Is the role remote?", "It is hybrid: three days a week in the office."),)
    )
    turns = hold(state)
    said = [turn.text for turn in turns if turn.text]
    assert len(said) > 8
    lead = HINDI.phrases.faq_lead
    for text in said:
        # The company's own answer is read as it was written, and announced as such.
        own = text.split(lead)[0] if lead in text else text
        assert HINDI.written_in(own), text
    everything = " ".join(said)
    assert "नमस्ते Asha" in everything
    assert lead in everything and "It is hybrid" in everything
    assert state.ended_reason == "finished"
    # The candidate was heard in Hindi: requests kept the question open, answers were judged.
    assert {q.kind for q in state.questions_asked} >= {"introduction", "main", "final"}


def test_a_library_question_nobody_could_translate_is_still_asked() -> None:
    """A question in the other language is better than an interview with a hole in it."""
    pinned = library("Python", "medium", "How does the garbage collector find a cycle?")
    made = make_context(pinned=[pinned], questions=[], question_count=2)
    state = make_state(replace(made, language="hi-IN"))
    turns = hold(state)
    assert any(pinned.text in turn.text for turn in turns if turn.text)


def test_the_same_interview_in_english_says_no_hindi() -> None:
    state = make_state()
    engine = Orchestrator()
    turn = engine.begin(state, NOW)
    assert PACKS["en"].written_in(turn.text) and not HINDI.written_in(turn.text)
