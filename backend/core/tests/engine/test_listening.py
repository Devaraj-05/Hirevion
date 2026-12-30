"""An interviewer that listens (ADR-0109): what candidates ask for along the way, stopping, silence,
going deeper, easier questions, picking up what was said, late transcripts, and the time left after
coding. The engine is driven with a fake clock; nothing here waits or calls a model."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

import pytest

from hirevion_core.engine import bridges, integrity, phrasing
from hirevion_core.engine.analysis import Analysed, AnswerAnalysis
from hirevion_core.engine.orchestrator import Orchestrator, Turn
from hirevion_core.engine.silence import QuietClock, SilenceSettings, due
from hirevion_core.engine.state import InterviewState
from hirevion_core.protected_topics import protected_topic

from .factory import NOW, library, make_context, make_state

SECONDS = SilenceSettings()
FAQ = (
    ("What is the salary range?", "It is 12 to 18 lakh rupees a year."),
    ("Is the role remote?", "Two days a week are in the office."),
)
ANSWER = (
    "I would put a cache in front of the database with a short expiry, because the same rows are "
    "read again and again, and I would measure the hit rate so we know it is worth it."
)
JUDGING = re.compile(
    r"\b(good|great|excellent|perfect|correct|right|wrong|well done|nice|impressive|better|"
    r"easier|weak|poor|unfortunately)\b",
    re.IGNORECASE,
)


def pool(skills: tuple[str, ...], each: int = 9, **kw: Any) -> list[Any]:
    rungs = ("easy", "medium", "hard")
    return [
        library(skill, rungs[n % 3], f"{skill} matter {n}: how would you handle it?", **kw)
        for skill in skills
        for n in range(each)
    ]


def judged(quality: str, missing: tuple[str, ...] = ()) -> Analysed:
    share = {"strong": 0.9, "partial": 0.5, "weak": 0.1, "no_answer": 0.0}[quality]
    return Analysed(
        AnswerAnalysis(
            correctness=share,
            completeness=share,
            depth=share,
            missing_concepts=list(missing),
            quality=quality,  # type: ignore[arg-type]
        ),
        "model",
    )


def started(state: InterviewState, *, at: datetime = NOW) -> Orchestrator:
    """An interview with its first main question open."""
    engine = Orchestrator()
    engine.begin(state, at)
    engine.answer(state, "I'm a backend developer with five years in payments.", at)
    assert state.current is not None and state.current.kind == "main"
    return engine


def finish(
    engine: Orchestrator,
    state: InterviewState,
    quality: Callable[[int], str],
    *,
    now: datetime = NOW,
    seconds: int = 75,
    said: str = ANSWER,
) -> tuple[list[Turn], datetime]:
    turns: list[Turn] = []
    n = 0
    while not state.ended:
        now += timedelta(seconds=seconds)
        question = state.current
        assert question is not None
        if question.kind == "final":
            turns.append(engine.answer(state, "No, that's all, thanks", now))
        elif question.kind == "coding":
            turns.append(engine.submit_code(state, now, language="python", chars=90))
        else:
            n += 1
            turns.append(engine.answer(state, said, now, analysed=judged(quality(n))))
    return turns, now


def events(turns: list[Turn], kind: str) -> list[dict[str, Any]]:
    return [payload for turn in turns for name, payload in turn.events if name == kind]


# Stopping (Q46)


def test_asking_to_stop_is_confirmed_once_and_then_ends_kindly() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    turn = engine.answer(state, "I want to stop now", NOW + timedelta(seconds=20))
    assert turn.say == [phrasing.of("en").stop_confirm]
    assert state.current is question and turn.closed == [] and turn.answer is None
    turn = engine.answer(state, "Yes please", NOW + timedelta(seconds=30))
    assert turn.completed == "candidate_ended" == state.ended_reason
    assert "Thank you for your time, Asha" in turn.text and "in touch" in turn.text
    # The question they stopped at is closed without an answer or a score, and named.
    assert (question.id, "skipped") in turn.closed and turn.answer is None
    assert state.interrupted_question == question.id
    assert not any(mark.question_id == question.id for mark in state.answer_quality)


def test_a_candidate_who_is_unwell_is_told_about_another_time() -> None:
    state = make_state()
    engine = started(state)
    turn = engine.answer(state, "Sorry, I'm not feeling well", NOW)
    assert "another time" in turn.text and "sorry" in turn.text.casefold()
    turn = engine.answer(state, "Yes", NOW)
    assert turn.completed == "candidate_unwell"
    assert "another time" in turn.text and "end of the interview" not in turn.text


def test_no_carries_on_with_the_same_question() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    engine.answer(state, "Can we stop here?", NOW)
    turn = engine.answer(state, "No, let's continue", NOW)
    assert not state.ended and state.current is question and question.text in turn.text
    assert state.stopping is None


def test_going_on_with_the_answer_after_asking_to_stop_is_an_answer() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    engine.answer(state, "I need to go", NOW)
    assert engine.needs_analysis(state, ANSWER)
    turn = engine.answer(state, ANSWER, NOW, analysed=judged("partial"))
    assert turn.answer is not None and turn.answer.question_id == question.id
    assert not state.ended and state.stopping is None


def test_a_mumble_after_the_confirmation_is_asked_again_and_never_taken_for_yes() -> None:
    state = make_state()
    engine = started(state)
    engine.answer(state, "I want to stop", NOW)
    turn = engine.answer(state, "Okay", NOW)
    assert turn.say == [phrasing.of("en").stop_ask_again] and not state.ended


def test_going_quiet_after_asking_to_stop_ends_it_as_asked() -> None:
    state = make_state()
    engine = started(state)
    engine.answer(state, "I have to leave now", NOW)
    assert engine.silence(state, 5, NOW).say == []
    again = phrasing.of("en").stop_ask_again
    assert engine.silence(state, SECONDS.stop_confirm, NOW).say == [again]
    turn = engine.silence(state, SECONDS.stop_give_up, NOW)
    assert turn.completed == "candidate_ended"
    assert events([turn], "stop.confirmed")[0]["confirmed"] is False


def test_answers_about_stopping_things_are_answers() -> None:
    state = make_state()
    engine = started(state)
    for said in (
        "We stop the container and start a new one",
        "The process ends when its parent does",
        "I'd end the transaction before the call",
    ):
        assert engine.needs_analysis(state, said)


def test_stopping_works_while_coding_but_talking_to_the_code_does_not() -> None:
    state = make_state(
        make_context(
            questions=[
                *pool(("Python",), 2),
                library(
                    "Python",
                    "medium",
                    "Write a function that merges two lists.",
                    type="coding",
                    coding={"languages": ["python"]},
                ),
            ],
            skills=(("Python", 100),),
            job_skills=(("Python", "required"),),
            question_count=1,
            coding={"enabled": True, "languages": ["python"], "minutes": 10},
        )
    )
    engine = started(state)
    now = NOW
    while state.current is not None and state.current.kind != "coding":
        now += timedelta(seconds=60)
        engine.answer(state, ANSWER, now, analysed=judged("strong"))
    assert engine.answer(state, "okay stop", now).say == []
    assert engine.silence_after(state) is None  # writing code is quiet work
    turn = engine.answer(state, "I want to end the interview", now)
    assert turn.say == [phrasing.of("en").stop_confirm]
    assert not state.ended
    engine.answer(state, "yes that works now I think", now)  # said to the code
    assert not state.ended


# Silence (Q47)


def walk(engine: Orchestrator, state: InterviewState, seconds: float) -> list[tuple[float, Turn]]:
    """`seconds` of quiet, asked about once a second like the agent does; a new question starts
    the count again."""
    out: list[tuple[float, Turn]] = []
    quiet, now, asked = 0.0, NOW, state.current.id if state.current else None
    for _ in range(int(seconds)):
        quiet, now = quiet + 1, now + timedelta(seconds=1)
        turn = engine.silence(state, quiet, now)
        if turn.say or turn.completed:
            out.append((quiet, turn))
        current = state.current.id if state.current else None
        if current != asked:
            quiet, asked = 0.0, current
        if state.ended:
            break
    return out


def test_silence_is_met_step_by_step_and_then_the_interview_ends_kindly() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    heard = walk(engine, state, 400)
    said = [(at, turn.text) for at, turn in heard]
    assert said[0] == (SECONDS.nudge, phrasing.of("en").silence_nudge)
    assert said[1][0] == SECONDS.repeat and question.text in said[1][1]
    assert said[2] == (SECONDS.microphone, phrasing.of("en").silence_microphone)
    lost = heard[3]
    assert lost[0] == SECONDS.give_up and (question.id, "timed_out") in lost[1].closed
    assert lost[1].asked is not None  # on to the next question
    # The second in a row isn't closed: one longer wait, for the microphone.
    pause = heard[7]
    assert pause[1].text == phrasing.of("en").silence_pause and pause[1].closed == []
    end = heard[8]
    assert end[0] == SECONDS.give_up + SECONDS.pause
    assert end[1].completed == "technical" and "sound problem" in end[1].text
    assert events([end[1]], "interview.no_sound")
    # Nobody is scored for not being heard.
    assert state.answer_quality == []


def test_the_microphone_check_is_shown_as_well_as_said() -> None:
    state = make_state()
    engine = started(state)
    for quiet in (SECONDS.nudge, SECONDS.repeat):
        engine.silence(state, quiet, NOW)
    turn = engine.silence(state, SECONDS.microphone, NOW)
    assert turn.notice is not None and turn.notice["kind"] == "microphone"
    assert turn.notice["id"] and "microphone" in turn.notice["text"]


def test_words_start_the_wait_again_and_forget_the_lost_question() -> None:
    state = make_state()
    engine = started(state)
    walk(engine, state, SECONDS.give_up)  # the first question is lost
    assert state.silence.lost == 1
    engine.silence(state, SECONDS.nudge, NOW)
    engine.answer(state, ANSWER, NOW, analysed=judged("partial"))
    assert state.silence.lost == 0 and state.silence.step == 0


def test_the_introduction_has_the_same_steps() -> None:
    state = make_state()
    engine = Orchestrator()
    engine.begin(state, NOW)
    heard = walk(engine, state, SECONDS.give_up)
    assert [turn.text for _, turn in heard][:1] == [phrasing.of("en").silence_nudge]
    assert state.current is not None and state.current.kind == "main"


def test_a_moment_makes_every_step_wait_longer() -> None:
    state = make_state()
    engine = started(state)
    engine.answer(state, "I need a minute to think", NOW)
    assert engine.silence(state, SECONDS.nudge, NOW).say == []
    assert engine.silence_after(state) == SECONDS.nudge + SECONDS.moment
    engine.control(state, "need_a_moment", NOW)
    assert engine.silence_after(state) == SECONDS.nudge + SECONDS.moment


def test_a_short_reply_to_a_prompt_answers_the_prompt_not_the_question() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    engine.silence(state, SECONDS.nudge, NOW)  # "would you like me to repeat the question?"
    assert not engine.needs_analysis(state, "Yes please")
    turn = engine.answer(state, "Yes please", NOW)
    assert question.text in turn.text and state.current is question
    engine.silence(state, SECONDS.nudge, NOW)
    assert engine.answer(state, "No, thanks", NOW).say == [phrasing.of("en").moment]
    for quiet in (SECONDS.nudge, SECONDS.repeat, SECONDS.microphone):
        engine.silence(state, quiet, NOW)
    turn = engine.answer(state, "Hello?", NOW)
    assert turn.text == phrasing.of("en").silence_back.format(question=question.text)
    assert state.current is question


def test_silence_at_the_final_questions_just_finishes() -> None:
    state = make_state(make_context(questions=[], question_count=1))
    engine = started(state)
    while state.current is not None and state.current.kind != "final":
        engine.answer(state, ANSWER, NOW, analysed=judged("strong"))
    heard = walk(engine, state, 60)
    assert heard[0][1].say == [phrasing.of("en").silence_final]
    assert heard[1][0] == SECONDS.final and state.ended_reason == "finished"


def test_the_timings_are_settings() -> None:
    settings = SilenceSettings(nudge=20, give_up=120)
    assert (settings.nudge, settings.repeat, settings.give_up) == (20.0, 30.0, 120.0)
    state = make_state()
    started(state)
    step = due(state, settings)
    assert step == (20.0, "nudge")


def test_only_real_quiet_is_counted() -> None:
    clock = QuietClock()
    clock.asked("q1", 0.0)
    clock.interviewer(True, 0.0)
    assert clock.quiet(9.0) == 0.0  # the interviewer is still asking
    clock.interviewer(False, 10.0)
    assert clock.quiet(14.0) == 4.0
    clock.candidate(True, 14.0)  # a cough, or the start of an answer
    assert clock.quiet(20.0) == 4.0
    clock.candidate(False, 20.0)
    assert clock.quiet(22.0) == 6.0
    clock.busy(True, 22.0)  # the turn is being worked out
    assert clock.quiet(30.0) == 6.0
    clock.busy(False, 30.0)
    clock.present(False, 31.0)  # the connection dropped
    assert clock.quiet(90.0) == 7.0
    clock.present(True, 90.0)
    clock.interviewer(True, 91.0)  # a gentle prompt: the wait goes on where it was
    clock.interviewer(False, 95.0)
    assert clock.quiet(96.0) == 9.0
    clock.heard(96.0)
    assert clock.quiet(97.0) == 1.0
    clock.asked("q2", 98.0)  # nothing counts until the new question has been said
    assert clock.quiet(120.0) == 0.0
    clock.arm(120.0)
    assert clock.quiet(121.0) == 1.0


# Requests that keep the question open (Q48, Q50)


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("Can you hear me?", "I can hear you"),
        ("Hello?", "I can hear you"),
        ("Are you a real person?", "I'm an AI interviewer"),
        ("Can we do this in Hindi?", "set to English"),
        ("This interview is ridiculous", "sorry"),
        ("You are useless", "respectful"),
        ("How much time is left?", "minutes left"),
        ("Can I assume it fits in memory?", "assuming"),
    ],
)
def test_a_request_gets_a_short_reply_and_the_question_stays_open(said: str, expected: str) -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    turn = engine.answer(state, said, NOW)
    assert expected in turn.text and len(turn.text) < 220
    assert turn.closed == [] and turn.answer is None and turn.asked is None
    assert state.current is question


def test_a_hint_is_a_neutral_nudge_and_never_any_content() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    assert question is not None
    said = [engine.answer(state, "Can you give me a hint?", NOW).text for _ in range(4)]
    assert "thinking out loud" in said[0] and question.text in said[0]
    assert said[0] != said[1]
    assert state.current is question and question.hints == 4
    for text in said:
        without = text.replace(question.text, "")
        assert not any(c.casefold() in without.casefold() for c in question.expected_concepts)
        assert not JUDGING.search(without)


def test_a_thinking_sound_is_not_an_answer() -> None:
    state = make_state()
    engine = started(state)
    question = state.current
    turn = engine.answer(state, "Um, okay, so", NOW)
    assert turn.say == [] and turn.answer is None and state.current is question


def test_skipping_moves_on_kindly_and_i_dont_know_keeps_its_meaning() -> None:
    state = make_state()
    engine = started(state)
    turn = engine.answer(state, "Can we skip this one?", NOW)
    assert turn.say[0].startswith("That's fine") and turn.asked is not None
    assert turn.answer is not None and turn.answer.analysis["intent"] == "skip"
    turn = engine.answer(state, "I don't know", NOW)
    assert turn.say[0].startswith("That's alright") and turn.asked is not None


def test_repeated_abuse_is_flagged_for_a_person_and_never_ends_the_interview() -> None:
    state = make_state()
    engine = started(state)
    first = engine.answer(state, "Shut up", NOW)
    assert first.events == [] and "abusive_language" not in state.flags
    second = engine.answer(state, "You are a stupid robot", NOW)
    assert events([second], "guardrail.flagged")[0]["kind"] == "abuse"
    assert "abusive_language" in state.flags and not state.ended


# Questions about the job (Q57)


def test_a_question_about_the_job_is_answered_mid_interview_from_the_faq() -> None:
    state = make_state(make_context(faq=FAQ))
    engine = started(state)
    question = state.current
    assert question is not None
    turn = engine.answer(state, "Before that, how much would I get paid?", NOW)
    assert "12 to 18 lakh" in turn.text and question.text in turn.text
    assert state.current is question and turn.candidate_questions == []


def test_what_the_faq_doesnt_cover_is_kept_for_the_hiring_team() -> None:
    state = make_state(make_context(faq=FAQ))
    engine = started(state)
    turn = engine.answer(state, "Is there a joining bonus for this role?", NOW)
    assert "pass your question on" in turn.text and "lakh" not in turn.text
    assert turn.candidate_questions == ["Is there a joining bonus for this role?"]
    assert ("faq.unanswered", {"question": "Is there a joining bonus for this role?"}) in (
        turn.events
    )


def test_an_faq_answer_that_asks_something_personal_is_never_read_out() -> None:
    state = make_state(make_context(faq=[("What is the salary?", "What is your current salary?")]))
    engine = started(state)
    turn = engine.answer(state, "What is the salary for this role?", NOW)
    assert "current salary" not in turn.text and turn.candidate_questions


def test_at_the_end_yes_and_thanks_are_not_questions() -> None:
    state = make_state(make_context(questions=[], question_count=1, faq=FAQ))
    engine = started(state)
    while state.current is not None and state.current.kind != "final":
        engine.answer(state, ANSWER, NOW, analysed=judged("strong"))
    question = state.current
    turn = engine.answer(state, "Yes, I have a question", NOW)
    assert turn.say == [phrasing.of("en").go_ahead] and state.current is question
    turn = engine.answer(state, "I also ran a small bakery's website last year", NOW)
    assert turn.candidate_questions == [] and phrasing.of("en").noted in turn.text
    turn = engine.answer(state, "Okay, thank you so much", NOW)
    assert turn.completed == "finished"


# What the interviewer mustn't say (Q52)


def test_a_pinned_question_about_the_person_is_withheld_not_asked() -> None:
    pinned = [
        library("Python", "easy", "How old are you?"),
        library("Python", "easy", "How do you read a file in Python?"),
    ]
    state = make_state(make_context(pinned=pinned))
    engine = Orchestrator()
    engine.begin(state, NOW)
    turn = engine.answer(state, "I'm a developer.", NOW)
    assert turn.asked is not None and turn.asked.text == "How do you read a file in Python?"
    assert events([turn], "question.withheld")[0]["topic"] == "age"


def test_a_rule_or_a_models_words_about_the_person_are_never_said() -> None:
    rules = [{"when": "strong", "prompt": "Are you married?"}]
    state = make_state(
        make_context(questions=pool(("Python", "PostgreSQL"), rules=rules), minutes=45)
    )
    engine = started(state)
    turn = engine.answer(
        state,
        ANSWER,
        NOW + timedelta(seconds=60),
        analysed=judged("strong"),
        follow_up_text="What is your religion?",
    )
    assert "married" not in turn.text and "religion" not in turn.text


# Going deeper (Q53)


def test_some_strong_answers_get_one_deeper_question_about_their_own_words() -> None:
    state = make_state(make_context(questions=pool(("Python", "PostgreSQL"), 24)), minutes=45)
    engine = started(state)
    turns, _ = finish(engine, state, lambda _: "strong")
    deeper = [
        t.asked
        for t in turns
        if t.asked is not None and t.asked.source_ref.get("generated") == "deeper"
    ]
    mains = [q for q in state.questions_asked if q.kind == "main" and q.difficulty != "easy"]
    assert deeper and len(deeper) <= (len(mains) + 1) // 2
    assert deeper[0].source_ref["mentioned"] == "caching" and "caching" in deeper[0].text
    assert len({q.text for q in deeper}) == len(deeper)
    assert all(protected_topic(q.text) is None for q in deeper)


def test_a_recruiters_rule_comes_before_the_engines_own_deeper_question() -> None:
    rules = [{"when": "strong", "prompt": "What if traffic doubles overnight?"}]
    state = make_state(make_context(questions=pool(("Python",), 9, rules=rules)), minutes=45)
    engine = started(state)
    turn = engine.answer(state, ANSWER, NOW + timedelta(seconds=60), analysed=judged("strong"))
    assert turn.asked is not None and turn.asked.text == "What if traffic doubles overnight?"


def test_a_deeper_question_never_takes_another_questions_subject() -> None:
    questions = [
        library("Python", "medium", f"Python subject {n}: how would you handle it?")
        for n in range(3)
    ]
    state = make_state(make_context(questions=questions))
    engine = started(state)
    for question in state.pool:
        question.concept = question.topic = "Fast reads" if question.used else "Caching"
    turn = engine.answer(state, ANSWER, NOW + timedelta(seconds=60), analysed=judged("strong"))
    assert turn.asked is None or turn.asked.source_ref.get("mentioned") != "caching"


def test_no_deeper_question_without_time() -> None:
    state = make_state(minutes=45)
    engine = started(state)
    late = NOW + timedelta(minutes=41)
    turn = engine.answer(state, ANSWER, late, analysed=judged("strong"))
    assert turn.asked is None or turn.asked.kind != "follow_up"


# Weak answers (Q54)


def test_one_easier_question_comes_before_a_skill_is_left() -> None:
    state = make_state(make_context(questions=pool(("Python", "PostgreSQL"), 12)), minutes=45)
    engine = started(state)
    first = state.current_topic
    skill = state.skill(first)
    assert skill is not None
    turns: list[Turn] = []
    for n in range(1, 12):
        turns.append(
            engine.answer(
                state,
                "Not much, I think.",
                NOW + timedelta(seconds=30 * n),
                analysed=judged("weak"),
            )
        )
        if skill.dropped:
            break
    eased = [t for t in turns if events([t], "skill.eased")]
    assert len(eased) == 1
    assert eased[0].asked is not None
    assert eased[0].asked.skill == first and eased[0].asked.difficulty == "easy"
    assert "easier" not in eased[0].text.casefold()
    # Weak again: the interview goes on to another skill, with a kind sentence.
    last = turns[-1]
    assert events([last], "skill.dropped") and last.asked is not None
    assert last.asked.skill != first
    assert any(line in last.text for line in phrasing.of("en").leaving)
    assert not JUDGING.search(last.text.replace(last.asked.text, ""))


@pytest.mark.parametrize("minutes", [20, 30, 45, 60])
def test_a_weak_candidates_interview_isnt_over_after_twelve_minutes(minutes: int) -> None:
    skills = ("Python", "PostgreSQL", "Redis", "Docker")
    state = make_state(
        make_context(
            skills=tuple((s, 25) for s in skills),
            job_skills=tuple((s, "required") for s in skills),
            questions=pool(skills, 24),
            question_count=8,
            minutes=minutes,
        ),
        minutes=minutes,
    )
    engine = started(state)
    _, end = finish(engine, state, lambda _: "weak", said="Not much, I think.")
    assert end - NOW >= timedelta(minutes=minutes - 4)
    assert all(s.answered >= (3 if minutes >= 30 else 1) for s in state.skills)
    asked = [q.id for q in state.questions_asked]
    assert len(asked) == len(set(asked))


# What comes next (Q3, Q5)


def test_the_next_question_leans_towards_what_was_just_said() -> None:
    questions = [
        library("Python", "medium", f"Python subject {n}: how would you handle it?")
        for n in range(6)
    ]
    state = make_state(
        make_context(
            questions=questions, skills=(("Python", 100),), job_skills=(("Python", "required"),)
        )
    )
    for n, question in enumerate(state.pool):
        question.concept = f"Subject {n}"
        question.topic = question.concept
    engine = started(state)
    assert state.current is not None
    last = [q for q in state.pool if not q.used][-1]
    last.concept = last.topic = "Rate limiting"
    turn = engine.answer(
        state,
        "We put rate limiting in front of the service, because one client could take it down.",
        NOW + timedelta(seconds=60),
        analysed=judged("weak"),
    )
    assert turn.asked is not None and turn.asked.text == last.text
    assert "rate limiting" in turn.text.replace(turn.asked.text, "").casefold()
    [why] = events([turn], "question.chosen")
    assert why["because"] == "mentioned" and why["question_id"] == turn.asked.id


def test_the_difficulty_is_never_traded_for_a_mention() -> None:
    questions = [
        library("Python", "easy", "Python subject A: how would you handle it?"),
        library("Python", "hard", "Python subject B: how would you handle it?"),
        library("Python", "easy", "Python subject C: how would you handle it?"),
    ]
    state = make_state(
        make_context(
            questions=questions,
            skills=(("Python", 100),),
            job_skills=(("Python", "required"),),
            mix={"easy": 100, "medium": 0, "hard": 0},
            adaptive=False,
        )
    )
    for question in state.pool:
        question.concept = "Rate limiting" if question.difficulty == "hard" else question.text[:16]
    engine = started(state)
    turn = engine.answer(
        state, "It needs rate limiting.", NOW + timedelta(seconds=60), analysed=judged("weak")
    )
    assert turn.asked is not None and turn.asked.difficulty == "easy"


def test_the_words_between_questions_vary_are_short_and_never_judge() -> None:
    state = make_state(make_context(questions=pool(("Python", "PostgreSQL"), 24)), minutes=60)
    engine = started(state)
    turns, _ = finish(engine, state, lambda n: ("strong", "partial", "weak")[n % 3])
    between: list[str] = []
    for turn in turns:
        if turn.asked is None or turn.asked.kind != "main":
            continue
        words = turn.text.replace(turn.asked.text, "").strip()
        assert not JUDGING.search(words), words
        assert len(words.split()) <= 24, words
        assert protected_topic(words) is None
        between.append(words)
    assert len(set(between)) >= 5
    assert all(a != b for a, b in pairwise(between))


def test_only_our_own_terms_are_ever_said_back() -> None:
    state = make_state()
    said = (
        "My wife Priya and I built a gurdwara website with caching, and my manager Suresh was "
        "useless, but we got retries and a read replica in place"
    )
    named = [term.text for term in bridges.mentioned(state, said)]
    assert named == ["caching", "retries", "replication"]


# A transcript that arrives late (Q60)


def test_words_said_over_a_question_nobody_heard_join_the_answer_before() -> None:
    state = make_state()
    engine = started(state)
    first = state.current
    assert first is not None
    asked = NOW + timedelta(seconds=60)
    engine.answer(state, ANSWER, asked, analysed=judged("weak"))
    second = state.current
    assert second is not None and second.id != first.id
    over = asked + timedelta(seconds=3)  # it was being read out by then
    tail = "and I would also set a limit on how many rows it returns"
    assert not engine.needs_analysis(state, tail, over, unheard=True)
    turn = engine.answer(state, tail, over, spoken_at=over, unheard=True)
    assert turn.answer is not None and turn.answer.question_id == first.id
    assert turn.say[-1] == second.text and len(turn.say) == 2  # thanked, and asked again
    assert state.current is second and turn.asked is None


def test_words_said_over_the_greeting_answer_the_introduction() -> None:
    state = make_state()
    engine = Orchestrator()
    engine.begin(state, NOW)
    said = "I'm a backend developer with five years in payments."
    turn = engine.answer(state, said, NOW + timedelta(seconds=2), unheard=True)
    assert turn.answer is not None and turn.answer.text == said  # nothing came before it
    assert state.current is not None and state.current.kind == "main"


def test_words_spoken_before_the_question_was_asked_join_the_earlier_answer() -> None:
    state = make_state()
    engine = started(state)
    first = state.current
    assert first is not None
    began = NOW + timedelta(seconds=50)
    asked = NOW + timedelta(seconds=60)
    engine.answer(state, ANSWER, asked, analysed=judged("weak"))
    second = state.current
    assert second is not None and second.id != first.id
    tail = "and I would also set a limit on how many rows it returns"
    assert not engine.needs_analysis(state, tail, began)
    turn = engine.answer(state, tail, asked + timedelta(seconds=2), spoken_at=began)
    assert turn.answer is not None and turn.answer.question_id == first.id
    assert turn.answer.flags == ["late_transcript"] and turn.answer.quality is None
    assert turn.said_about == first.id
    assert turn.say == [] and turn.asked is None and turn.closed == []
    assert state.current is second  # still waiting for its own answer
    # The same words spoken after it was asked are about it.
    later = asked + timedelta(seconds=10)
    assert engine.needs_analysis(state, tail, later)


def test_a_late_answer_rescues_a_question_that_was_taken_for_silence() -> None:
    state = make_state()
    engine = started(state)
    first = state.current
    assert first is not None
    lost = walk(engine, state, SECONDS.give_up)[-1][1]
    assert (first.id, "timed_out") in lost.closed
    turn = engine.answer(
        state, ANSWER, NOW + timedelta(seconds=95), spoken_at=NOW + timedelta(seconds=80)
    )
    assert (first.id, "answered") in turn.closed and state.silence.lost == 0


def test_a_request_is_a_request_however_late_it_arrives() -> None:
    state = make_state()
    engine = started(state)
    engine.answer(state, ANSWER, NOW + timedelta(seconds=60), analysed=judged("weak"))
    turn = engine.answer(state, "I want to stop now", NOW + timedelta(seconds=61), spoken_at=NOW)
    assert turn.say == [phrasing.of("en").stop_confirm]


# Integrity (Q66)


def test_one_weak_sign_is_a_note_and_two_are_for_a_person() -> None:
    at = NOW
    delivery = integrity.Delivery(
        asked_at=at,
        question_seconds=6,
        started_at=at + timedelta(seconds=40),
        ended_at=at + timedelta(seconds=70),
    )
    fluent = (
        "The service keeps a pool of connections and each worker takes one for as long as the "
        "query runs then gives it back so that the next worker can have it and when all of them "
        "are taken the caller waits for a while and then it fails with an error that we count and "
        "alert on when it passes a limit that we chose from the load tests we ran before launch"
    )
    alone = integrity.look(fluent, delivery=delivery)
    assert alone.level == "note" and [r.signal for r in alone.reasons] == ["silence_then_fluent"]
    around = integrity.Around(events=[("APPLICATION_FOCUS_CHANGE", at + timedelta(seconds=20))])
    both = integrity.look(fluent, delivery=delivery, around=around)
    assert both.level == "review" and {r.signal for r in both.reasons} == {
        "silence_then_fluent",
        "left_window",
    }
    assert all(r.detail for r in both.reasons)


def test_another_candidates_answer_is_a_strong_sign_and_a_shared_phrase_is_not() -> None:
    other = f"{ANSWER} Then I would look at the slowest queries and add the indexes they need."
    copied = integrity.look(ANSWER, around=integrity.Around(others=[other]))
    assert copied.level == "review" and copied.reasons[0].signal == "same_as_another_candidate"
    own = "I would add a cache with a short expiry, and look at what the slowest users see first."
    assert integrity.look(own, around=integrity.Around(others=[other])).level == "none"


def test_an_even_pace_is_only_ever_a_weak_sign() -> None:
    steady = [n * 0.4 for n in range(60)]
    pace = integrity.pace_of(steady)
    assert pace is not None and pace < integrity.EVEN_PACE
    human = [n * 0.35 + (n // 7) * 0.9 for n in range(60)]
    spread = integrity.pace_of(human)
    assert spread is not None and spread > integrity.EVEN_PACE
    assert integrity.pace_of(steady[:10]) is None
    found = integrity.look(" ".join(["word"] * 60), delivery=integrity.Delivery(pace=pace))
    assert found.level == "note"


def test_the_reasons_go_with_the_answer_and_no_score_changes() -> None:
    state = make_state()
    engine = started(state)
    signs = integrity.Integrity(
        [
            integrity.Reason("left_window", False, "The interview window was left once meanwhile."),
            integrity.Reason("even_pace", False, "The pace is very even, as when reading aloud."),
        ]
    )
    turn = engine.answer(state, ANSWER, NOW, analysed=judged("strong"), signs=signs)
    assert turn.answer is not None and integrity.FLAG in turn.answer.flags
    assert turn.answer.analysis["integrity"]["level"] == "review"
    assert len(turn.answer.analysis["integrity"]["reasons"]) == 2
    assert turn.answer.quality == "strong" and turn.answer.analysis["correctness"] == 0.9
    assert events([turn], "integrity.review")[0]["reasons"][0].startswith("The interview window")


# Time left after coding (Q68)


def test_time_left_after_an_early_submission_goes_back_to_the_skills() -> None:
    coding = library(
        "Python",
        "medium",
        "Write a function that merges two sorted lists.",
        type="coding",
        coding={"languages": ["python"]},
    )
    state = make_state(
        make_context(
            questions=[*pool(("Python", "PostgreSQL"), 24), coding],
            coding={"enabled": True, "languages": ["python"], "minutes": 15},
            question_count=8,
            minutes=30,
        ),
        minutes=30,
    )
    engine = started(state)
    turns, end = finish(engine, state, lambda _: "partial")
    kinds = [q.kind for q in state.questions_asked]
    after = kinds[kinds.index("coding") + 1 :]
    assert after.count("main") >= 3 and after[-1] == "final"
    assert end - NOW >= timedelta(minutes=26)
    [submitted] = [t for t in turns if events([t], "coding.submitted")]
    assert phrasing.of("en").more_time in submitted.text
    assert state.ended_reason == "finished"
