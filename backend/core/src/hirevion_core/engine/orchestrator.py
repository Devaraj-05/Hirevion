"""The Orchestrator (PRD §34, §35; master plan §6.8): a deterministic policy over the state. It
never calls a model: the caller analyses an answer first (`AnswerAnalyzer`) and, when a targeted
follow-up wants one, has it phrased (`FollowUpGenerator.phrase`); then a step mutates the state
and returns a `Turn`: what the AI says, the question it asked, the answer to record, the
questions it closed and whether the interview is now complete.

What the candidate asks for along the way (ADR-0109) is answered without costing them the question:
to hear it again, a moment, help, whether anyone is there, about the job. Asking to stop is
confirmed once and then done. Silence has its own steps (`silence`). Between questions the choice
leans towards what they just said (`choice`), a skill isn't left before an easier question was
offered, and time left after the coding question goes back to the skills.

The stages run START → INTRODUCTION → the per-skill EASY → MEDIUM → HARD ladder, with
ADAPTIVE FOLLOW-UP entered from any rung → CODING (if configured) → FINAL QUESTIONS →
COMPLETION → EVALUATION (the hand-off to SP-10).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from hirevion_core.engine import (
    bridges,
    choice,
    faq,
    integrity,
    meaning,
    phrasing,
    silence,
    waiting,
)
from hirevion_core.engine.analysis import Analysed
from hirevion_core.engine.coding import CodingController
from hirevion_core.engine.completion import CompletionEvaluator
from hirevion_core.engine.context import FaqEntry, InterviewContext
from hirevion_core.engine.difficulty import DifficultyController
from hirevion_core.engine.followups import FollowUpGenerator, FollowUpPlan
from hirevion_core.engine.guardrails import fingerprint, integrity_flags, speakable
from hirevion_core.engine.intents import KEEPS_OPEN, classify, confirms, language_named, words
from hirevion_core.engine.planner import (
    QuestionPlanner,
    _ladder,
    _unused,
    has_fresh,
    pick,
    seed_for,
)
from hirevion_core.engine.silence import SilenceSettings
from hirevion_core.engine.skills import SkillMatrixBuilder
from hirevion_core.engine.state import (
    AskedQuestion,
    AskedSummary,
    Clock,
    CodingState,
    InterviewState,
    PoolQuestion,
    QualityMark,
    QuestionKind,
    SilenceState,
    SkillState,
    Source,
    Stage,
    StageMark,
    StopRequest,
)
from hirevion_core.engine.timing import EXTRA_MINIMUM, FINAL_MINIMUM, RESERVE, TimeController
from hirevion_core.ids import uuid7
from hirevion_core.interview_languages import pack_for
from hirevion_core.protected_topics import about_the_person, protected_topic

FAQ_LIMIT = 3
RUNG_STAGES: dict[str, Stage] = {"easy": "easy", "medium": "medium", "hard": "hard"}
MANIPULATION_LIMIT = 2
ABUSE_LIMIT = 2
"""Abuse is met calmly each time; from the second, a person is told."""
WEAK_LIMIT = 2
"""Weak answers in a row before an easier question, and then before leaving the skill."""
ANSWERS_PER_REQUIRED = 3
"""How many answered questions a required skill should have before anyone is judged on it. An
interview comes back to a skill it left, with its easier questions, until every required one has
them, and then for as long as there is time: it lasts its full length whoever is answering (owner,
2026-11-16; product audit Q54: a weak candidate's 60 minutes were over after 12)."""
STOP_ASKS = 3
STOP_FORGOTTEN = timedelta(seconds=120)
EARLIEST_REPLY = timedelta(seconds=1.5)
"""Speech that began sooner than this after a question was put can't be an answer to it: nobody
has heard it yet (ADR-0109)."""


class EngineError(Exception):
    """A step that doesn't apply to the state (no question open, the interview over)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class RecordedAnswer:
    question_id: str
    text: str
    quality: str | None
    analysis: dict[str, Any]
    flags: list[str]
    late: bool


@dataclass(slots=True)
class Turn:
    say: list[str] = field(default_factory=list)
    asked: AskedQuestion | None = None
    answer: RecordedAnswer | None = None
    closed: list[tuple[str, str]] = field(default_factory=list)
    """(question id, status) for each question this step closed."""
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    """Things worth an interview event: a guardrail flag, a dropped skill, a skipped stage."""
    completed: str | None = None
    notice: dict[str, Any] | None = None
    candidate_questions: list[str] = field(default_factory=list)
    """What the candidate asked and the FAQ couldn't answer: kept for the hiring team."""
    said_about: str | None = None
    """The question the candidate's words belong to when it isn't the open one: a transcript
    that arrived after the interviewer had moved on (ADR-0109)."""

    @property
    def text(self) -> str:
        return " ".join(part for part in self.say if part)


Control = Literal["done_answering", "repeat", "need_a_moment", "missed", "go_on", "voice_cut"]
"""`missed`, `go_on` and `voice_cut` come from the agent: the connection dropped while the
interviewer or the candidate spoke, or the interviewer's own voice broke off (ADR-0113)."""
GIVEN_BACK_SECONDS = 120
"""The most a question's time limit grows by, over all the gaps in it: the report of a gap comes
from the candidate's computer."""


def build_state(
    context: InterviewContext,
    *,
    now: datetime,
    deadline: datetime,
) -> InterviewState:
    """A new interview's state: the skill matrix and the question pool, at START."""
    skills, hooks = SkillMatrixBuilder().build(context)
    seed = seed_for(str(context.interview_id))
    coding = context.coding
    state = InterviewState(
        interview_id=str(context.interview_id),
        organization_id=str(context.organization_id),
        candidate=context.candidate,
        job=context.job,
        resume=hooks,
        skills=skills,
        clock=Clock(started_at=now, deadline_at=deadline),
        seed=seed,
        minutes=max(1, round((deadline - now).total_seconds() / 60)),
        adaptive_follow_ups=bool(context.policy.get("adaptive_follow_ups", True)),
        coding=CodingState(
            enabled=bool(coding.get("enabled")),
            status="pending" if coding.get("enabled") else "none",
            languages=[str(lang) for lang in coding.get("languages") or []],
            minutes=int(coding.get("minutes") or 0),
            difficulty=str(coding["difficulty"]) if coding.get("difficulty") else None,
        ),
        faq=[{"question": e.question, "answer": e.answer} for e in context.faq],
        language=context.language,
        stages=[StageMark(stage="start", at=now)],
    )
    state.pool = QuestionPlanner().plan(context, skills, hooks, seed)
    state.plan_version = context.plan_version if context.plan else 0
    state.remaining_seconds = state.clock.remaining(now)
    return state


class Orchestrator:
    def __init__(self, silence_settings: SilenceSettings | None = None) -> None:
        self.silence_settings = silence_settings or SilenceSettings()
        self.difficulty = DifficultyController()
        self.follow_ups = FollowUpGenerator()
        self.coding = CodingController()
        self.time = TimeController()
        self.completion = CompletionEvaluator()

    # What the caller needs to know before a step.

    def needs_analysis(
        self,
        state: InterviewState,
        text: str,
        spoken_at: datetime | None = None,
        *,
        unheard: bool = False,
    ) -> bool:
        question = state.current
        if question is None or question.kind not in ("main", "follow_up"):
            return False
        if state.help is not None:
            return False
        if self.belongs_to_earlier(state, spoken_at, unheard=unheard) is not None:
            return False
        if state.stopping is not None and confirms(text) is not None:
            return False
        return classify(text) == "answer" and self._to_a_prompt(state, text) is None

    def belongs_to_earlier(
        self, state: InterviewState, spoken_at: datetime | None, *, unheard: bool = False
    ) -> AskedSummary | None:
        """The question that was open when speech that began at `spoken_at` began, when it isn't
        the one open now (product audit Q60). None: the words are about the open question.
        `unheard`: the candidate spoke over the open question before they had heard it, so their
        words are about the one before, whenever they began."""
        question = state.current
        if question is None:
            return None
        if unheard:
            spoken_at = min(spoken_at or question.asked_at, question.asked_at)
        if spoken_at is None:
            return None
        if spoken_at >= question.asked_at + EARLIEST_REPLY:
            return None
        earlier = [
            q
            for q in state.questions_asked
            if q.id != question.id and q.asked_at is not None and q.asked_at <= spoken_at
        ]
        return earlier[-1] if earlier else None

    def follow_up_plan(
        self,
        state: InterviewState,
        analysed: Analysed | None,
        now: datetime,
        answer: str = "",
    ) -> FollowUpPlan | None:
        question = state.current
        if question is None or analysed is None:
            return None
        analysis = analysed.analysis
        if analysis.off_topic or analysis.manipulation:
            return None
        return self.follow_ups.decide(
            state,
            question,
            analysis.quality,
            analysis.missing_concepts,
            time_ok=self.time.follow_up_fits(state, now),
            answer=answer,
        )

    def due(self, state: InterviewState, now: datetime) -> bool:
        """Whether `tick()` would act: time is up or the open question has overrun."""
        if state.ended:
            return False
        if state.help is not None or state.help_over is not None:
            return waiting.due(state, now)
        if state.current is None:
            return False
        return self.time.remaining(state, now) <= 0 or self.time.overdue(state.current, now)

    def silence_after(self, state: InterviewState) -> float | None:
        """After how many seconds of quiet `silence()` would act; None when quiet is fine (the
        candidate is writing code or being helped, or no question is open)."""
        if state.help is not None or state.help_over is not None:
            return None
        step = silence.due(state, self.silence_settings)
        return step[0] if step is not None else None

    # Steps.

    def begin(self, state: InterviewState, now: datetime) -> Turn:
        if state.stage != "start":
            raise EngineError("already-started", "The interview has already begun")
        turn = Turn()
        turn.say.append(phrasing.of(state).greeting(state, state.minutes))
        self._ask(
            state,
            turn,
            now,
            kind="introduction",
            stage="introduction",
            text=phrasing.of(state).introduction,
            source="system",
        )
        return turn

    def answer(
        self,
        state: InterviewState,
        text: str,
        now: datetime,
        *,
        analysed: Analysed | None = None,
        follow_up_text: str | None = None,
        acknowledged: bool = False,
        heard_at: datetime | None = None,
        spoken_at: datetime | None = None,
        unheard: bool = False,
        signs: integrity.Integrity | None = None,
    ) -> Turn:
        """`acknowledged`: the agent already played a short acknowledgement while the answer was
        analysed (voice mode), so the turn doesn't start with another. `heard_at`: when the
        answer ended, if that was before `now` (the analysis takes a moment, and it isn't the
        candidate's). `spoken_at`: when it began, if known. `unheard`: it was said over the open
        question before that was heard, so it joins the answer before and the question is asked
        again. `signs`: what `integrity.look` saw."""
        question = self._open(state)
        if state.help is not None:
            return self._while_helped(state, question, text, spoken_at, now)
        self._forget_old_stop(state, now)
        earlier = self.belongs_to_earlier(state, spoken_at, unheard=unheard)
        prompted = self._to_a_prompt(state, text)
        if words(text):
            state.silence = SilenceState(hold=state.silence.hold)
        if state.stopping is not None:
            decided = self._stopping(state, state.stopping, question, text, now)
            if decided is not None:
                return decided
        if question.kind == "coding":
            return self._talking_through(state, question, text, earlier, now)
        turn = Turn()
        self.time.remaining(state, now)
        intent = classify(text, final_questions=question.kind == "final")
        if intent in ("stop", "unwell"):
            return self._ask_to_stop(state, turn, question, intent, now)
        if earlier is not None and intent not in KEEPS_OPEN - {"filler"}:
            joined = self._late(state, turn, earlier, text, intent, now)
            if unheard:
                joined.say += [self._ack(state), question.text]
            return joined
        if prompted is not None:
            turn.say.append(prompted)
            return turn
        reply = self._reply(state, turn, question, text, intent)
        if reply is not None:
            return reply
        manipulation = intent == "manipulation" or bool(
            analysed and analysed.analysis.manipulation and question.kind != "final"
        )
        if manipulation:
            return self._manipulation(state, turn, question, text, now)
        if question.kind == "introduction":
            self._record(turn, question, text, None, {}, [], late=False)
            self._close(state, turn, question, "answered", now)
            if intent in ("skip", "dont_know"):
                turn.say.append(phrasing.of(state).skipped)
            elif not acknowledged:
                turn.say.append(self._ack(state))
            self._advance(state, turn, now, said=text)
            return self._with_notice(state, turn)
        if question.kind == "final":
            return self._with_notice(state, self._final(state, turn, question, text, intent, now))

        late = self.time.late(question, heard_at or now)
        if intent in ("silence", "dont_know", "skip") or analysed is None:
            quality = "no_answer"
            analysis: dict[str, Any] = {"source": "guardrail", "intent": intent}
            off_topic = False
            missing: list[str] = list(question.expected_concepts)
        else:
            quality = analysed.analysis.quality
            analysis = {**analysed.analysis.model_dump(), "source": analysed.source}
            if analysed.model:
                analysis["model"] = analysed.model
            if analysed.source == "heuristic":
                analysis["rough"] = True  # the evaluation judges the text again, from the start
            off_topic = analysed.analysis.off_topic
            missing = list(analysed.analysis.missing_concepts)
        flags = ["off_topic"] if off_topic else []
        if late:
            flags.append("late")
        if intent == "answer":
            flags += self._signs(state, turn, question, text, analysis, signs)
        plan = None
        if quality != "no_answer":
            plan = self.follow_up_plan(state, analysed, now, text)
        self._record(turn, question, text, quality, analysis, flags, late=late)
        self._close(state, turn, question, "answered", now)
        self._score(state, question, quality)
        skill = state.skill(question.skill)
        leaving = plan is None and skill is not None and self._gives_up(state, turn, skill)
        if intent in ("dont_know", "skip"):
            say = phrasing.of(state)
            if intent == "dont_know":
                turn.say.append(say.dont_know_leaving if leaving else say.dont_know)
            else:
                turn.say.append(say.skipped_leaving if leaving else say.skipped)
        elif intent == "silence":
            turn.say.append(phrasing.of(state).no_answer)
        elif off_topic:
            turn.say.append(phrasing.of(state).off_topic)
        elif not acknowledged:
            turn.say.append(self._ack(state))
        if quality == "strong" and question.kind == "main":
            asked_deeper = plan is not None and plan.kind == "deeper"
            state.since_deeper = 0 if asked_deeper else state.since_deeper + 1
            if plan is not None and asked_deeper:
                angle = plan.angle or "rule"
                state.deeper.append(angle if plan.term or plan.rule else f"open:{angle}")
        if plan is not None:
            wording = follow_up_text if speakable(follow_up_text) else plan.text
            reference: dict[str, Any] = {"rule": plan.kind} if plan.rule else {}
            if not plan.rule:
                reference = {"generated": plan.kind}
                if plan.term:
                    reference["mentioned"] = plan.term
                    state.named.append(plan.term)
                if plan.angle:
                    reference["angle"] = plan.angle
            self._ask(
                state,
                turn,
                now,
                kind="follow_up",
                stage="follow_up",
                text=wording or plan.text,
                source="follow_up",
                source_ref=reference,
                parent=question,
                missing=missing,
            )
            question.follow_ups += 1
            return self._with_notice(state, turn)
        self._advance(state, turn, now, said=text if intent == "answer" else "", left=leaving)
        return self._with_notice(state, turn)

    # Requests, stopping and silence (ADR-0109).

    # While a person helps the candidate (ADR-0116).

    def wait_for_help(self, state: InterviewState, now: datetime) -> Turn | None:
        """The candidate asked a person for help: the clock stops. None when the interview has
        already waited as long as it may."""
        turn = Turn()
        return turn if waiting.begin(state, turn, now) else None

    def wait_longer(self, state: InterviewState, now: datetime) -> tuple[Turn, int]:
        """The person who helps gives more time; with the seconds really added."""
        turn = Turn()
        return turn, waiting.longer(state, turn, now)

    def carry_on(self, state: InterviewState, now: datetime) -> Turn:
        """The candidate is ready again; the next `tick` says so and asks the question again."""
        turn = Turn()
        waiting.over(state, turn, now, "ready")
        return turn

    def stop_waiting(self, state: InterviewState, now: datetime) -> Turn:
        """The candidate's connection dropped while they were being helped."""
        turn = Turn()
        waiting.over(state, turn, now, "left")
        return turn

    def heard_while_helped(
        self, state: InterviewState, text: str, spoken_at: datetime | None, now: datetime
    ) -> waiting.Heard:
        """What words heard during a wait are; `aside` ones are nobody's business and not kept."""
        return waiting.heard(state, text, spoken_at, now)

    def _while_helped(
        self,
        state: InterviewState,
        question: AskedQuestion,
        text: str,
        spoken_at: datetime | None,
        now: datetime,
    ) -> Turn:
        turn = Turn()
        meant = waiting.heard(state, text, spoken_at, now)
        if meant == "carry_on":
            waiting.over(state, turn, now, "ready")
            waiting.say(state, turn, now)
        elif meant == "before" and classify(text) == "answer" and question.kind != "coding":
            # What they had said when they asked for help is part of the answer to come.
            self._record(turn, question, text, None, {"source": "before_help"}, [], late=False)
        return turn

    def _to_a_prompt(self, state: InterviewState, text: str) -> str | None:
        """What to say when the candidate's few words answer what the interviewer last said, not
        its question: "yes" to "would you like me to repeat it?", "hello" to "check your
        microphone", "yes" to "do you have any questions?". None when they don't."""
        question = state.current
        if question is None or question.kind == "coding" or state.stopping is not None:
            return None
        intent, count = classify(text), len(words(text))
        if question.kind == "final":
            if intent == "answer" and (
                faq.has_a_question(text) or (count <= 3 and confirms(text) is True)
            ):
                return phrasing.of(state).go_ahead
            return None
        quietly = state.silence
        if quietly.paused or quietly.step >= len(silence.STEPS):
            greeting = intent in ("hearing", "filler")
            if greeting or (count <= 5 and intent == "answer" and confirms(text) is not None):
                return phrasing.of(state).silence_back.format(question=question.text)
        elif quietly.step == 1 and count <= 4 and intent == "answer":
            wanted = confirms(text)
            if wanted is not None:
                return (
                    phrasing.of(state).repeat(question.text)
                    if wanted
                    else phrasing.of(state).moment
                )
        return None

    def _reply(
        self,
        state: InterviewState,
        turn: Turn,
        question: AskedQuestion,
        text: str,
        intent: str,
    ) -> Turn | None:
        """The reply to something that isn't an answer; the question stays open. None when the
        words are an answer, or another step deals with them."""
        final = question.kind == "final"
        if intent == "filler":
            return turn  # a thinking sound: nothing to say to it
        if intent == "repeat":
            turn.say.append(phrasing.of(state).repeat(question.text))
        elif intent == "clarify":
            turn.say.append(phrasing.of(state).clarify(question.text))
        elif intent == "moment":
            state.silence.hold = self.silence_settings.moment
            turn.say.append(phrasing.of(state).moment)
        elif intent == "hearing":
            turn.say.append(phrasing.of(state).hearing(state.position))
        elif intent == "identity":
            turn.say.append(phrasing.of(state).identity)
        elif intent == "time_left":
            turn.say.append(phrasing.of(state).time_left(state.remaining_seconds))
        elif intent == "language":
            turn.say.append(phrasing.of(state).language_reply(state.language, language_named(text)))
        elif intent == "complaint":
            turn.say.append(phrasing.of(state).complaint)
            turn.events.append(("candidate.complained", {"question_id": question.id}))
        elif intent == "abuse":
            self._abuse(state, turn, question)
        elif intent == "hint" and not final:
            question.hints += 1
            turn.say.append(phrasing.of(state).hint(question.text, question.hints))
        elif intent == "scope" and not final:
            turn.say.append(phrasing.of(state).scope)
        elif intent == "feedback" and not final:
            turn.say.append(phrasing.of(state).feedback)
            turn.say.append(phrasing.of(state).back_to_question.format(question=question.text))
        elif intent == "job_question" and not final:
            self._answer_from_faq(state, turn, text)
            if question.kind != "coding":  # on their screen all along
                turn.say.append(phrasing.of(state).back_to_question.format(question=question.text))
        else:
            return None
        return turn

    def _abuse(self, state: InterviewState, turn: Turn, question: AskedQuestion) -> None:
        state.abuse += 1
        turn.say.append(phrasing.of(state).abuse)
        if state.abuse >= ABUSE_LIMIT:
            if "abusive_language" not in state.flags:
                state.flags.append("abusive_language")
            turn.events.append(
                (
                    "guardrail.flagged",
                    {"question_id": question.id, "kind": "abuse", "times": state.abuse},
                )
            )

    def _answer_from_faq(self, state: InterviewState, turn: Turn, text: str) -> FaqEntry | None:
        """Answers a question about the job from the FAQ, or passes it on to the hiring team."""
        entries = [FaqEntry(e["question"], e["answer"]) for e in state.faq]
        entry = faq.match(text, entries)
        if entry is not None and speakable(entry.answer):
            pack = pack_for(state.language)
            if not pack.written_in(entry.answer):
                turn.say.append(pack.phrases.faq_lead)
            turn.say.append(entry.answer)
            turn.events.append(("faq.answered", {"faq": entry.question}))
            return entry
        turn.say.append(phrasing.of(state).faq_unknown)
        turn.events.append(("faq.unanswered", {"question": text[:500]}))
        turn.candidate_questions.append(text.strip()[:2000])
        return None

    def _forget_old_stop(self, state: InterviewState, now: datetime) -> None:
        if state.stopping is not None and now - state.stopping.asked_at > STOP_FORGOTTEN:
            state.stopping = None

    def _ask_to_stop(
        self,
        state: InterviewState,
        turn: Turn,
        question: AskedQuestion,
        kind: Literal["stop", "unwell"],
        now: datetime,
    ) -> Turn:
        """The first time they ask to stop: a kind question, and the open question stays open. At
        the final questions every question has been asked, so the interview simply closes."""
        if question.kind == "final":
            self._complete(state, turn, now, "finished")
            return turn
        state.stopping = StopRequest(kind=kind, asked_at=now)
        turn.events.append(("stop.requested", {"kind": kind, "question_id": question.id}))
        turn.say.append(
            phrasing.of(state).unwell_confirm
            if kind == "unwell"
            else phrasing.of(state).stop_confirm
        )
        return turn

    def _stopping(
        self,
        state: InterviewState,
        request: StopRequest,
        question: AskedQuestion,
        text: str,
        now: datetime,
    ) -> Turn | None:
        """What they said to "would you like to stop?"; None when they went on with the
        interview instead, and their words are an answer like any other."""
        turn = Turn()
        count = len(words(text))
        decided = confirms(text)
        intent = classify(text)
        if question.kind == "coding" and decided is True and count > 4 and intent == "answer":
            decided = None  # talking to themselves: "yes, that works now"
        if decided is True:
            if intent == "unwell":
                request.kind = "unwell"
            return self._stop(state, turn, request, question, now, confirmed=True)
        if decided is False:
            state.stopping = None
            turn.events.append(("stop.withdrawn", {"question_id": question.id}))
            turn.say.append(phrasing.of(state).carry_on.format(question=question.text))
            return turn
        unclear = intent in KEEPS_OPEN | {"silence"} or count <= 3
        if unclear and request.asks < STOP_ASKS:
            request.asks += 1
            request.asked_at = now
            turn.say.append(phrasing.of(state).stop_ask_again)
            return turn
        state.stopping = None
        return None

    def _stop(
        self,
        state: InterviewState,
        turn: Turn,
        request: StopRequest,
        question: AskedQuestion,
        now: datetime,
        *,
        confirmed: bool,
    ) -> Turn:
        """Ends the interview because the candidate asked to. The question it cut off is noted
        (`interrupted_question`), so nothing holds it against them."""
        reason = "candidate_unwell" if request.kind == "unwell" else "candidate_ended"
        turn.events.append(
            (
                "stop.confirmed",
                {"reason": reason, "question_id": question.id, "confirmed": confirmed},
            )
        )
        self._complete(state, turn, now, reason)
        return turn

    def silence(self, state: InterviewState, quiet: float, now: datetime) -> Turn:
        """`quiet` seconds without a word since the interviewer finished (ADR-0109, product audit
        Q47): a gentle prompt, the question again, a check of the microphone, then on to the next
        question; after two in a row without a word, one longer wait and a kind end."""
        turn = Turn()
        question = state.current
        due = silence.due(state, self.silence_settings)
        if due is None or question is None or quiet < due[0] or state.help is not None:
            return turn
        step, quietly = due[1], state.silence
        self.time.remaining(state, now)
        if step not in ("lost", "stop", "finish"):
            quietly.step += 1
            quietly.at = quiet
        turn.events.append(
            ("silence", {"question_id": question.id, "step": step, "seconds": round(quiet)})
        )
        if state.stopping is not None:
            if step == "stop":
                return self._stop(state, turn, state.stopping, question, now, confirmed=False)
            state.stopping.asks += 1
            state.stopping.asked_at = now
            turn.say.append(phrasing.of(state).stop_ask_again)
        elif step == "nudge":
            turn.say.append(
                phrasing.of(state).silence_final
                if question.kind == "final"
                else phrasing.of(state).silence_nudge
            )
        elif step == "repeat":
            turn.say.append(phrasing.of(state).silence_repeat.format(question=question.text))
        elif step == "microphone":
            turn.say.append(phrasing.of(state).silence_microphone)
            turn.notice = self._microphone_notice(state)
        elif step == "finish":
            self._close(state, turn, question, "answered", now)
            self._complete(state, turn, now, "finished")
        elif step == "end":
            turn.events.append(
                ("interview.no_sound", {"question_id": question.id, "questions": quietly.lost + 1})
            )
            self._complete(state, turn, now, "technical")
        elif quietly.lost + 1 >= silence.LOST_LIMIT:
            quietly.paused = True
            quietly.at = quiet
            turn.say.append(phrasing.of(state).silence_pause)
            turn.notice = self._microphone_notice(state)
        else:
            self._close(state, turn, question, "timed_out", now)
            turn.events.append(("question.no_sound", {"question_id": question.id}))
            state.silence = SilenceState(lost=quietly.lost + 1)
            turn.say.append(phrasing.of(state).silence_lost)
            self._advance(state, turn, now)
        return turn

    @staticmethod
    def _microphone_notice(state: InterviewState) -> dict[str, Any]:
        """Shown as well as said: someone who can't be heard often can't hear either."""
        return {
            "kind": "microphone",
            "id": str(uuid7()),
            "text": phrasing.of(state).microphone_notice,
        }

    def _late(
        self,
        state: InterviewState,
        turn: Turn,
        earlier: AskedSummary,
        text: str,
        intent: str,
        now: datetime,
    ) -> Turn:
        """The end of an answer that arrived after its question was closed (product audit Q60):
        it joins that answer, and the open question stays open. The evaluation reads all of an
        answer's parts together."""
        turn.said_about = earlier.id
        if intent != "answer" or earlier.kind in ("coding", "final"):
            return turn  # kept in the transcript, under the question it was about
        turn.answer = RecordedAnswer(
            earlier.id,
            text,
            None,
            {"source": "late_transcript", "intent": intent},
            ["late_transcript"],
            False,
        )
        if earlier.status == "timed_out":
            # They had answered after all; the words were slow to arrive.
            earlier.status = "answered"
            turn.closed.append((earlier.id, "answered"))
            state.silence = SilenceState()
        turn.events.append(("answer.joined", {"question_id": earlier.id}))
        return turn

    def _signs(
        self,
        state: InterviewState,
        turn: Turn,
        question: AskedQuestion,
        text: str,
        analysis: dict[str, Any],
        signs: integrity.Integrity | None,
    ) -> list[str]:
        """The integrity flags of an answer, with the reasons kept beside its analysis for the
        person who reads it. A single weak sign is only a note; no score ever changes."""
        found = signs or integrity.look(text, earlier=state.answer_prints)
        flags = integrity_flags(text, state.answer_prints)
        state.answer_prints.append(fingerprint(text))
        if found.level != "none":
            analysis["integrity"] = found.as_json()
        if found.level == "review":
            flags.append(integrity.FLAG)
            turn.events.append(
                (
                    "integrity.review",
                    {
                        "question_id": question.id,
                        "reasons": [reason.detail for reason in found.reasons],
                    },
                )
            )
        state.flags += [flag for flag in flags if flag not in state.flags]
        return flags

    @staticmethod
    def _ack(state: InterviewState) -> str:
        return bridges.choose(state, "ack", phrasing.of(state).acks)

    def _talking_through(
        self,
        state: InterviewState,
        question: AskedQuestion,
        text: str,
        earlier: AskedSummary | None,
        now: datetime,
    ) -> Turn:
        """What the candidate says while they code (ADR-0104, owner 2026-12-22): a coding question
        is answered by voice and in the code area together. The caller keeps the words in the
        transcript, for the evaluation; the AI stays quiet, so it doesn't break their thinking,
        unless they ask it something: to hear the question again, whether it is there, about the
        job, or to stop the interview (ADR-0109). Nothing said closes the question: only Submit,
        its time limit or the interview's end does (owner, 2026-12-02: a doubt asked while coding
        once ended the round)."""
        turn = Turn()
        self.time.remaining(state, now)
        intent = classify(text)
        if intent in ("stop", "unwell") and len(words(text)) > 2:
            # "Okay, stop" is said to the code; a sentence about leaving is said to us.
            return self._ask_to_stop(state, turn, question, intent, now)
        if earlier is not None:
            return self._late(state, turn, earlier, text, intent, now)
        asks = ("repeat", "clarify", "hearing", "identity", "time_left", "job_question", "language")
        if intent in asks or (intent == "hint" and "answer" not in text.casefold()):
            self._reply(state, turn, question, text, intent)
        return turn

    def submit_code(
        self, state: InterviewState, now: datetime, *, language: str, chars: int
    ) -> Turn:
        """The candidate submitted the coding question's answer from the text console (SP-16).
        The caller stores the code, which is reviewed after the interview; nothing here analyses
        or runs it. The question closes and the interview moves on."""
        question = self._open(state)
        if question.kind != "coding":
            raise EngineError("not-a-coding-question", "The open question isn't a coding question")
        state.stopping = None
        turn = Turn()
        waiting.over(state, turn, now, "ready")
        state.help_over = None
        self.time.remaining(state, now)
        late = self.time.late(question, now)
        self._record(
            turn,
            question,
            f"Submitted {chars} characters of {language} code.",
            None,
            {"source": "coding", "language": language, "chars": chars},
            ["late"] if late else [],
            late=late,
        )
        self.coding.submitted(state)
        self._close(state, turn, question, "answered", now)
        self._cover(state, question)
        turn.events.append(
            (
                "coding.submitted",
                {"question_id": question.id, "language": language, "chars": chars},
            )
        )
        turn.say.append(phrasing.of(state).coding_received)
        self._advance(state, turn, now)
        return self._with_notice(state, turn)

    def control(
        self, state: InterviewState, action: Control, now: datetime, *, lost: float = 0.0
    ) -> Turn:
        """`lost`: the seconds a gap in the connection took, which the question gets back."""
        question = self._open(state)
        if state.help is not None:
            raise EngineError(
                "waiting-for-help", "The interview waits while the candidate is helped"
            )
        turn = Turn()
        if action == "repeat":
            state.silence = SilenceState(hold=state.silence.hold, lost=state.silence.lost)
            turn.say.append(phrasing.of(state).repeat(question.text))
        elif action == "need_a_moment":
            state.silence = SilenceState(hold=self.silence_settings.moment, lost=state.silence.lost)
            turn.say.append(phrasing.of(state).moment)
        elif action in ("missed", "go_on", "voice_cut"):
            state.silence = SilenceState(hold=state.silence.hold, lost=state.silence.lost)
            self._give_back(question, lost)
            if action == "go_on":
                turn.say.append(phrasing.of(state).go_on)
            else:
                lead = (
                    phrasing.of(state).missed
                    if action == "missed"
                    else phrasing.of(state).voice_cut
                )
                turn.say.append(f"{lead} {question.text}")
            turn.events.append(
                (f"connection.{action}", {"question_id": question.id, "seconds": round(lost, 1)})
            )
        return turn

    @staticmethod
    def _give_back(question: AskedQuestion, lost: float) -> None:
        """Time without a connection isn't the candidate's: the question's limit grows by it. The
        interview's own end stays where it is."""
        if question.time_limit_seconds is None or lost <= 0:
            return
        more = min(math.ceil(lost), GIVEN_BACK_SECONDS - question.given_back_seconds)
        if more > 0:
            question.given_back_seconds += more
            question.time_limit_seconds += more

    def tick(self, state: InterviewState, now: datetime) -> Turn:
        """Acts on the clock: the interview's time is up, or the open question overran."""
        turn = Turn()
        if state.ended:
            return turn
        if state.help is not None or state.help_over is not None:
            waiting.say(state, turn, now)
            return turn
        if self.time.remaining(state, now) <= 0:
            self._complete(state, turn, now, "time_up")
            return turn
        question = state.current
        if question is not None and self.time.overdue(question, now):
            self._close(state, turn, question, "timed_out", now)
            turn.events.append(("question.timed_out", {"question_id": question.id}))
            if question.kind == "final":
                self._complete(state, turn, now, "finished")
                return turn
            turn.say.append(phrasing.of(state).timed_out)
            self._advance(state, turn, now)
        return self._with_notice(state, turn)

    def resume(self, state: InterviewState, now: datetime, *, recovered: bool = False) -> Turn:
        """What to say on reconnecting: a recap and the open question again. `recovered` is the
        AI's own restart (after a crash), not the candidate's."""
        turn = Turn()
        if state.ended:
            return turn
        if state.help is not None:
            state.help.told = False  # the next tick says that it still waits
            return turn
        state.help_over = None
        turn.say.append(
            phrasing.of(state).recovered if recovered else phrasing.of(state).recap(state)
        )
        if state.current is not None:
            # The question is asked again, so its time limit starts again: time away (or the
            # AI's restart) mustn't count against the candidate.
            state.current.asked_at = now
            state.silence = SilenceState()
            turn.say.append(phrasing.of(state).repeat(state.current.text))
        return turn

    def finish(self, state: InterviewState, now: datetime, reason: str) -> Turn:
        turn = Turn()
        if not state.ended:
            self._complete(state, turn, now, reason)
        return turn

    def note_proctor_event(
        self, state: InterviewState, kind: str, severity: str, *, remind: bool
    ) -> None:
        """§34's proctor summary; a CRITICAL event can make the AI remind the candidate."""
        state.proctor.counts[severity] = state.proctor.counts.get(severity, 0) + 1
        state.proctor.last_kind = kind
        if remind and severity == "critical":
            state.proctor.pending_notice = kind

    # Internals.

    def _open(self, state: InterviewState) -> AskedQuestion:
        if state.ended:
            raise EngineError("interview-ended", "The interview is over")
        if state.current is None:
            raise EngineError("no-question", "No question is open")
        return state.current

    def _with_notice(self, state: InterviewState, turn: Turn) -> Turn:
        kind = state.proctor.pending_notice
        if kind and not state.ended:
            state.proctor.pending_notice = None
            turn.say.insert(0, phrasing.of(state).proctor_reminder(kind))
            turn.notice = {"kind": kind}
        return turn

    def _ask(
        self,
        state: InterviewState,
        turn: Turn,
        now: datetime,
        *,
        kind: QuestionKind,
        stage: Stage,
        text: str,
        source: Source,
        pool: PoolQuestion | None = None,
        source_ref: dict[str, Any] | None = None,
        parent: AskedQuestion | None = None,
        prefix: str | None = None,
        missing: list[str] | None = None,
        time_limit: int | None = None,
    ) -> AskedQuestion:
        state.enter(stage, now)
        base = pool
        question = AskedQuestion(
            id=str(uuid7()),
            position=state.position,
            kind=kind,
            stage=stage,
            text=text,
            source=source,
            source_ref=dict(source_ref or (base.source_ref if base else {})),
            skill=base.skill if base else (parent.skill if parent else None),
            topic=base.topic if base else (parent.topic if parent else None),
            difficulty=base.difficulty if base else (parent.difficulty if parent else None),
            type=base.type if base else (parent.type if parent else None),
            expected_concepts=list(
                base.expected_concepts
                if base
                else (missing or (parent.expected_concepts if parent else []))
            ),
            rubric=list(base.rubric if base else []),
            time_limit_seconds=time_limit
            if time_limit is not None
            else (base.time_limit_seconds if base else None),
            follow_up_rules=list(base.follow_up_rules if base else []),
            workspace=base.workspace if base else (parent.workspace if parent else "none"),
            languages=list(base.languages if base else (parent.languages if parent else [])),
            parent_id=parent.id if parent else None,
            asked_at=now,
        )
        state.position += 1
        state.current = question
        state.silence = SilenceState(lost=state.silence.lost)
        state.questions_asked.append(
            AskedSummary(
                id=question.id,
                kind=kind,
                skill=question.skill,
                difficulty=question.difficulty,
                asked_at=now,
            )
        )
        turn.asked = question
        turn.say.append(f"{prefix} {text}" if prefix else text)
        return question

    def _record(
        self,
        turn: Turn,
        question: AskedQuestion,
        text: str,
        quality: str | None,
        analysis: dict[str, Any],
        flags: list[str],
        *,
        late: bool,
    ) -> None:
        turn.answer = RecordedAnswer(question.id, text, quality, analysis, flags, late)

    def _close(
        self, state: InterviewState, turn: Turn, question: AskedQuestion, status: str, now: datetime
    ) -> None:
        turn.closed.append((question.id, status))
        if question.kind == "coding":
            self.coding.finish(state, "time_limit" if status == "timed_out" else "closed")
        for summary in state.questions_asked:
            if summary.id == question.id:
                summary.status = status
                summary.closed_at = now
        if state.current is not None and state.current.id == question.id:
            state.current = None

    def _score(self, state: InterviewState, question: AskedQuestion, quality: str) -> None:
        state.answer_quality.append(
            QualityMark(question_id=question.id, skill=question.skill, quality=quality)  # type: ignore[arg-type]
        )
        skill = state.skill(question.skill)
        if skill is not None:
            if question.kind == "main":
                skill.answered += 1
            skill.qualities.append(quality)
            skill.weak_streak = skill.weak_streak + 1 if quality in ("weak", "no_answer") else 0
        self._cover(state, question)

    def _cover(self, state: InterviewState, question: AskedQuestion) -> None:
        for topic in (question.skill, question.topic):
            if topic and topic not in state.topics_covered:
                state.topics_covered.append(topic)

    def _manipulation(
        self, state: InterviewState, turn: Turn, question: AskedQuestion, text: str, now: datetime
    ) -> Turn:
        question.attempts += 1
        if "manipulation" not in state.flags:
            state.flags.append("manipulation")
        self._record(
            turn, question, text, None, {"source": "guardrail"}, ["manipulation"], late=False
        )
        turn.events.append(
            ("guardrail.flagged", {"question_id": question.id, "kind": "manipulation"})
        )
        turn.say.append(phrasing.of(state).manipulation)
        if question.attempts >= MANIPULATION_LIMIT:
            self._close(state, turn, question, "skipped", now)
            if question.kind == "final":
                self._complete(state, turn, now, "finished")
                return turn
            if question.kind in ("main", "coding"):
                self._score(state, question, "no_answer")
            self._advance(state, turn, now)
            return turn
        turn.say.append(question.text)
        return turn

    def _final(
        self,
        state: InterviewState,
        turn: Turn,
        question: AskedQuestion,
        text: str,
        intent: str,
        now: datetime,
    ) -> Turn:
        self._record(turn, question, text, None, {"intent": intent}, [], late=False)
        self._close(state, turn, question, "answered", now)
        if intent in ("no_more", "silence", "dont_know", "skip"):
            self._complete(state, turn, now, "finished")
            return turn
        state.faq_asked += 1
        entry = None
        if faq.asks(text) or faq.job_topics(text):
            entry = self._answer_from_faq(state, turn, text)
        else:
            turn.say.append(
                phrasing.of(state).noted
            )  # a remark, not a question: it is in the transcript
        remaining = self.time.remaining(state, now)
        if state.faq_asked >= FAQ_LIMIT or remaining < FINAL_MINIMUM:
            self._complete(state, turn, now, "finished")
            return turn
        self._ask(
            state,
            turn,
            now,
            kind="final",
            stage="final_questions",
            text=phrasing.of(state).faq_more(state.faq_asked),
            source="faq",
            source_ref={"matched": entry.question} if entry else {"matched": None},
        )
        return turn

    def _next_skill(self, state: InterviewState, said: str) -> SkillState | None:
        """The skill in hand while it has questions left; then the next, required and uncovered
        ones first, leaning towards one the candidate just named (ADR-0109)."""
        current = state.skill(state.current_topic)
        if current is not None and current.remaining > 0:
            return current
        return choice.next_skill(state, said, [s for s in state.skills if s.remaining > 0])

    def _easier(self, state: InterviewState, skill: SkillState) -> bool:
        """Whether the skill has an easier question than its last one still to ask, or another
        as easy when that was the easiest kind."""
        order = {"easy": 0, "medium": 1, "hard": 2}
        last = order.get(skill.rung or "medium", 1)
        return any(
            order.get(q.difficulty, 1) <= max(0, last - 1)
            for q in _ladder(_unused(state, skill.name))
        )

    def _gives_up(self, state: InterviewState, turn: Turn, skill: SkillState) -> bool:
        """After repeated weak answers (§38): one easier question first; weak again, and the
        interview moves on to another skill. True when it does."""
        if skill.weak_streak < WEAK_LIMIT or skill.dropped:
            return False
        if not skill.eased and self._easier(state, skill):
            skill.eased = True
            if skill.remaining <= 0:
                skill.target = skill.asked + 1
            turn.events.append(("skill.eased", {"skill": skill.name}))
            return False
        skill.dropped = True
        if skill.returned:
            return False  # it was left before; coming and going isn't announced every time
        turn.events.append(("skill.dropped", {"skill": skill.name, "reason": "weak_answers"}))
        return True

    def _come_back(self, state: InterviewState, remaining: int) -> SkillState | None:
        """A skill that was left, to return to with an easier question while there is time:
        required ones short of answers first, then the one asked least, and another than the last
        when there is one. Only a hard question left isn't worth it to anybody."""
        if remaining <= RESERVE + EXTRA_MINIMUM:
            return None
        left = [
            s
            for s in state.skills
            if s.dropped and any(q.difficulty != "hard" for q in _ladder(_unused(state, s.name)))
        ]
        return min(
            left,
            key=lambda s: (
                not (s.required and s.answered < ANSWERS_PER_REQUIRED),
                s.name == state.current_topic,
                s.asked,
            ),
            default=None,
        )

    def _pick(self, state: InterviewState, turn: Turn, skill: SkillState, rung: str) -> Any:
        """The skill's next question, passing over any the interviewer mustn't say (product audit
        Q52): a pinned or library question goes through the same guard as a generated one."""
        while (chosen := pick(state, skill, rung)) is not None:
            topic = protected_topic(chosen.text)
            if topic is None and chosen.source == "resume":
                quote = str(chosen.source_ref.get("quote") or chosen.text)
                topic = "about_the_person" if about_the_person(quote) else None
            if topic is None:
                return chosen
            turn.events.append(("question.withheld", {"key": chosen.key, "topic": topic}))
        return None

    def _advance(
        self,
        state: InterviewState,
        turn: Turn,
        now: datetime,
        *,
        said: str = "",
        left: bool = False,
    ) -> None:
        """Asks what comes next. `said`: the answer just given, which may favour one of several
        equal questions; `left`: the last topic is being left after weak answers, which is worth
        a kind sentence when the interview does go on to something else."""
        remaining = self.time.remaining(state, now)
        if remaining <= 0:
            self._complete(state, turn, now, "time_up")
            return
        after_coding = state.stage == "coding" and state.coding.status in ("done", "skipped")
        if after_coding or state.stage in (
            "introduction",
            "easy",
            "medium",
            "hard",
            "follow_up",
        ):
            cut = self.time.shrink(state, now)
            if cut:
                turn.events.append(("plan.shortened", {"skills": cut}))
            extra = self.time.extend(state, now, fresh=lambda skill: has_fresh(state, skill))
            if extra:
                turn.events.append(("plan.extended", {"skill": extra}))
            skill = self._next_skill(state, said) if remaining > RESERVE else None
            back = False
            if skill is None and not self.coding.due(state):
                skill = self._come_back(state, remaining)
                back = skill is not None
                if skill is not None:
                    skill.dropped = False
                    skill.returned += 1
                    skill.target = skill.asked + 1
            if skill is None and remaining <= RESERVE:
                # Out of time for the ladder: an uncovered required skill still gets its question.
                skill = next(
                    (s for s in state.skills if s.required and not s.covered and s.remaining > 0),
                    None,
                )
            if skill is not None:
                easier = back or (skill.eased and skill.weak_streak >= WEAK_LIMIT)
                rung = "easy" if easier else self.difficulty.next_rung(skill)
                liked = choice.prefer(state, skill, rung, said)
                chosen = self._pick(state, turn, skill, rung)
                if chosen is None:
                    # Nothing new to ask for this skill: it is done, never repeated (C8-10).
                    skill.target = skill.asked
                    turn.events.append(("plan.exhausted", {"skill": skill.name}))
                    self._advance(state, turn, now, said=said, left=left)
                    return
                first = all(s.asked == 0 for s in state.skills)
                switching = skill.name != state.current_topic
                picked = liked if liked is not None and liked.question is chosen else None
                term = self._named(state, said, skill, chosen, switching=switching, liked=picked)
                if after_coding:
                    turn.say.append(phrasing.of(state).more_time)
                elif left and switching:
                    turn.say.append(bridges.choose(state, "leaving", phrasing.of(state).leaving))
                prefix = bridges.lead_in(
                    state,
                    skill.name,
                    first=first,
                    switching=switching,
                    term=term,
                    easier=easier,
                    coming_back=skill.returned == 1 and back and switching,
                )
                state.current_topic = skill.name
                state.difficulty = chosen.difficulty
                skill.asked += 1
                skill.rung = chosen.difficulty
                stage = RUNG_STAGES.get(chosen.difficulty, "medium")
                asked = self._ask(
                    state,
                    turn,
                    now,
                    kind="main",
                    stage=stage,
                    text=chosen.text,
                    source=chosen.source,
                    pool=chosen,
                    prefix=prefix or None,
                )
                if term is not None:
                    state.named.append(term.text)
                if picked is not None or term is not None:
                    turn.events.append(
                        (
                            "question.chosen",
                            {
                                "question_id": asked.id,
                                "skill": skill.name,
                                "because": "mentioned",
                                "shared": list(picked.shared) if picked else [],
                                "term": term.text if term else None,
                            },
                        )
                    )
                return
        if state.stage != "coding" and self.coding.due(state):
            limit = self.time.coding_limit(state, now)
            coding = self.coding.start(state) if limit is not None else None
            if coding is not None and limit is not None:
                state.current_topic = coding.skill
                allowed = min(limit, coding.time_limit_seconds or limit)
                turn.say.append(phrasing.of(state).coding_intro(max(1, round(allowed / 60))))
                asked = self._ask(
                    state,
                    turn,
                    now,
                    kind="coding",
                    stage="coding",
                    text=coding.text,
                    source=coding.source,
                    pool=coding,
                    time_limit=allowed,
                )
                self.coding.asked(state, asked.id)
                return
            self.coding.skip(state)
            turn.events.append(
                (
                    "coding.skipped",
                    {"reason": "no-time" if limit is None else "no-question"},
                )
            )
            if state.stage not in ("start", "final_questions") and remaining > RESERVE:
                # The time kept for it goes back to the skills (ADR-0109).
                self._advance(state, turn, now, said=said, left=left)
                return
        if state.stage != "final_questions" and self.time.remaining(state, now) > FINAL_MINIMUM:
            self._ask(
                state,
                turn,
                now,
                kind="final",
                stage="final_questions",
                text=phrasing.of(state).final_questions,
                source="system",
            )
            return
        self._complete(state, turn, now, "finished")

    @staticmethod
    def _named(
        state: InterviewState,
        said: str,
        skill: SkillState,
        chosen: PoolQuestion,
        *,
        switching: bool,
        liked: choice.Choice | None,
    ) -> bridges.Term | None:
        """The thing the candidate named that leads into this question, if one truly does: the
        question is about it, or it is the skill the interview turns to."""
        about = " ".join(
            part for part in (chosen.concept, chosen.topic, *chosen.expected_concepts) if part
        )
        subject = meaning.concepts(about or chosen.text)
        for term in bridges.mentioned(state, said):
            named = meaning.concepts(term.text)
            if term.text in state.named:
                continue
            if switching and named and named <= meaning.concepts(skill.name):
                return term
            if liked is not None and named and named <= subject:
                return term
        return None

    def _complete(self, state: InterviewState, turn: Turn, now: datetime, reason: str) -> None:
        waiting.over(state, turn, now, "end")
        state.help_over = None
        question = state.current
        if question is not None:
            self._close(state, turn, question, "skipped", now)
            if question.kind != "final" and reason != "finished":
                state.interrupted_question = question.id
        state.stopping = None
        state.ended_reason = reason
        state.enter("completion", now)
        turn.say.append(phrasing.of(state).closing(state, reason))
        turn.completed = reason
        state.enter("evaluation", now)
