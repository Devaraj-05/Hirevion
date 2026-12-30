"""FollowUpGenerator (PRD §38): what to ask after an answer.

- strong → go deeper: the question's `strong` rule, or, after at most every other full answer to
  a medium or hard question, one more question about a thing the candidate said themselves: why
  it, what it costs, how it fails, how it grows (ADR-0109). The next question climbs a rung;
- partial → a targeted follow-up (the `partial` rule, or a question on the missing concepts);
- weak → a clarification (the `weak` rule, or a simpler way in);
- repeated weak answers → no follow-up: the orchestrator moves to another skill.

The decision is deterministic (`decide`). Only a targeted or deeper follow-up with no rule asks
the fast model to phrase it (`interview.follow_up`), and its text must pass the output guard; the
template is used otherwise.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import AiContext, AiError, ChatMessage, LLMService
from hirevion_core.engine import meaning, phrasing
from hirevion_core.engine.breaker import Breaker
from hirevion_core.engine.bridges import Term, mentioned
from hirevion_core.engine.guardrails import safe_question, speakable
from hirevion_core.engine.planner import concept_key
from hirevion_core.engine.state import AskedQuestion, InterviewState
from hirevion_core.interview_languages import DEFAULT, pack_for

log = logging.getLogger(__name__)

PROMPT_VERSION = "interview-follow-up-v1"
DEEPER_PROMPT_VERSION = "interview-deeper-v1"
PURPOSE = "interview.follow_up"
BUDGET_SECONDS = 3.0
WEAK_STREAK = 2
DEEPER_EVERY = 2
"""At most one in this many full answers gets a deeper follow-up: after each of them, the interview
would be an interrogation and cover half as much."""
DEEPER_RUNGS = frozenset({"medium", "hard"})
Angle = Literal["why", "trade_off", "failure", "scale"]
ANGLES: tuple[Angle, ...] = ("why", "trade_off", "failure", "scale")
_PROMPTS = {
    version: (files("hirevion_core.engine") / "prompts" / f"{version}.md").read_text(
        encoding="utf-8"
    )
    for version in (PROMPT_VERSION, DEEPER_PROMPT_VERSION)
}


class FollowUpText(BaseModel):
    question: str = Field(max_length=600)


@dataclass(frozen=True, slots=True)
class FollowUpPlan:
    kind: Literal["deeper", "targeted", "clarify"]
    text: str
    """The rule's prompt or the template: what's said when no model phrasing is used."""
    rule: bool
    missing: Sequence[str] = field(default_factory=tuple)
    angle: Angle | None = None
    """For a deeper one: what it asks about the thing they named."""
    term: str | None = None
    """What the candidate named that it starts from."""
    avoid: Sequence[str] = field(default_factory=tuple)
    """What the interview's other questions are about."""

    @property
    def ask_model(self) -> bool:
        return self.kind in ("targeted", "deeper") and not self.rule


def _free(state: InterviewState, question: AskedQuestion, missing: Sequence[str]) -> list[str]:
    """The missing concepts no other question covers: not another pool question's concept (asked
    or still to come), nor in the words of a question already asked. A follow-up on one of them
    would repeat a question, or ask one before its turn (C8-10)."""
    others = [q for q in state.pool if q.text != question.text]
    covered = {key for q in others if (key := concept_key(q.concept))}
    asked_text = " ".join(f" {concept_key(q.text) or ''} " for q in others if q.used)
    return [
        concept
        for concept in missing
        if (key := concept_key(concept)) and key not in covered and f" {key} " not in asked_text
    ]


def _others(state: InterviewState, question: AskedQuestion) -> list[str]:
    """What the interview's other questions are about, asked or still to come."""
    return [q.concept or q.topic or q.text for q in state.pool if q.text != question.text]


def _own_term(state: InterviewState, question: AskedQuestion, answer: str) -> Term | None:
    """The first thing the candidate named that no other question is about, that the question
    itself didn't hand them and that wasn't picked up before; None when there is none."""
    given = meaning.concepts(question.text)
    if question.skill:
        given |= meaning.concepts(question.skill)
    taken: set[str] = set()
    skills = [s.name for s in state.skills if s.name != question.skill]
    for other in [*skills, *_others(state, question)]:
        taken |= meaning.concepts(other)
    for term in mentioned(state, answer):
        wanted = meaning.concepts(term.text)
        new = term.text not in state.named
        if new and wanted and not wanted & taken and not wanted <= given:
            return term
    return None


def _angle(state: InterviewState, seed: int, term: Term | None) -> Angle | None:
    """The angles take turns. Only a part of a running system is asked how it grows, and only
    once: "ten times the load" twice in an interview is the same question again."""
    grown = "scale" in state.deeper or any("times" in q.text for q in state.pool if q.used)
    choices = [a for a in ANGLES if a != "scale" or (term is not None and term.system)]
    if grown:
        choices = [a for a in choices if a != "scale"]
    if term is None:  # asked in general words, so each of them once
        choices = [a for a in choices if f"open:{a}" not in state.deeper]
    return choices[seed % len(choices)] if choices else None


def _rule(question: AskedQuestion, when: str) -> str | None:
    for rule in question.follow_up_rules:
        prompt = str(rule.get("prompt") or "").strip()
        # A recruiter wrote it, but the interviewer says it: the same guard applies (ADR-0109).
        if rule.get("when") == when and prompt and speakable(prompt):
            return prompt
    return None


def _mock_follow_up(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    request = json.loads(messages[-1]["content"])
    say = pack_for(request.get("language")).phrases
    if request.get("angle"):
        return {"question": say.deeper(str(request["angle"]), 0, request.get("term"))}
    return {"question": say.partial_follow_up(request.get("missing_concepts") or [], 0)}


respond_with(PURPOSE, _mock_follow_up)


class FollowUpGenerator:
    def __init__(
        self,
        llm: LLMService | None = None,
        budget_seconds: float = BUDGET_SECONDS,
        breaker: Breaker | None = None,
    ) -> None:
        self._llm = llm
        self._budget = budget_seconds
        self._breaker = breaker or Breaker()

    def decide(
        self,
        state: InterviewState,
        question: AskedQuestion,
        quality: str,
        missing: Sequence[str],
        *,
        time_ok: bool,
        answer: str = "",
    ) -> FollowUpPlan | None:
        """The follow-up `question`'s answer calls for, or None. At most one per main question,
        only with adaptive follow-ups on and the time to spare. `answer`: what the candidate
        said, so the follow-up can start from it."""
        if not state.adaptive_follow_ups or question.kind != "main" or not time_ok:
            return None
        if question.follow_ups >= 1:
            return None
        seed = state.seed + question.position
        if quality == "strong":
            rule = _rule(question, "strong")
            return (
                FollowUpPlan("deeper", rule, True)
                if rule
                else self._deeper(state, question, answer, seed)
            )
        if quality == "partial":
            rule = _rule(question, "partial")
            if rule:
                return FollowUpPlan("targeted", rule, True, tuple(missing))
            free = _free(state, question, missing)
            if missing and not free:
                return None  # what's missing is another question's: it comes there
            term = _own_term(state, question, answer) if free else None
            named = term.text if term else None
            return FollowUpPlan(
                "targeted",
                phrasing.of(state).partial_follow_up(free, seed, named),
                False,
                tuple(free),
                term=named,
            )
        if quality == "weak":
            skill = state.skill(question.skill)
            if skill is not None and skill.weak_streak + 1 >= WEAK_STREAK:
                return None
            rule = _rule(question, "weak")
            if rule:
                return FollowUpPlan("clarify", rule, True)
            # One smaller question on a concept nothing else covers; none rather than a rephrase.
            free = _free(state, question, missing)  # never what the answer already covered
            if not free:
                return None
            smaller = phrasing.of(state).clarification(free[0], seed)
            return FollowUpPlan("clarify", smaller, False, (free[0],))
        return None

    def _deeper(
        self, state: InterviewState, question: AskedQuestion, answer: str, seed: int
    ) -> FollowUpPlan | None:
        """One step further into what the candidate said, after some of their full answers."""
        if question.difficulty not in DEEPER_RUNGS or not answer.strip():
            return None
        if state.deeper and state.since_deeper + 1 < DEEPER_EVERY:
            return None
        term = _own_term(state, question, answer)
        angle = _angle(state, seed, term)
        if angle is None:
            return None
        named = term.text if term else None
        return FollowUpPlan(
            "deeper",
            phrasing.of(state).deeper(angle, seed, named),
            False,
            angle=angle,
            term=named,
            avoid=tuple(dict.fromkeys(_others(state, question))),
        )

    async def phrase(
        self,
        organization_id: UUID,
        interview_id: UUID,
        question: AskedQuestion,
        answer: str,
        plan: FollowUpPlan,
        within: float | None = None,
        language: str | None = None,
    ) -> str:
        """The follow-up's wording: the model's when it asks for one, it passes the guard, and
        it comes `within` the seconds there are."""
        budget = self._budget if within is None else min(self._budget, within)
        if not plan.ask_model or self._llm is None or not self._breaker.allows():
            return plan.text
        version = DEEPER_PROMPT_VERSION if plan.kind == "deeper" else PROMPT_VERSION
        context = AiContext(
            organization_id=organization_id,
            purpose=PURPOSE,
            prompt_version=version,
            input_refs={"interview_id": str(interview_id), "question_id": question.id},
        )
        fields: dict[str, Any] = {
            "question": question.text,
            "answer": answer[:4000],
            "skill": question.skill,
        }
        if plan.kind == "deeper":
            fields |= {
                "angle": plan.angle,
                "term": plan.term,
                "other_questions": list(plan.avoid)[:20],
            }
        else:
            fields["missing_concepts"] = list(plan.missing)[:5]
        pack = pack_for(language)
        if pack.code != DEFAULT:
            fields["language"] = pack.code
        request = json.dumps(fields, ensure_ascii=False)
        messages: list[ChatMessage] = [
            {"role": "system", "content": _PROMPTS[version] + pack.prompts.follow_up},
            {"role": "user", "content": request},
        ]
        try:
            result = await asyncio.wait_for(
                self._llm.complete(context, messages, FollowUpText, tier="fast"), budget
            )
        except (AiError, TimeoutError) as error:
            log.warning("Follow-up phrasing fell back to the template: %s", error)
            self._breaker.failed()
            return plan.text
        self._breaker.succeeded()
        text = safe_question(result.value.question)
        if text is None or repeats(text, plan) or not pack.written_in(text):
            return plan.text
        return text


def repeats(text: str, plan: FollowUpPlan) -> bool:
    """Whether a model's deeper question wandered into what another question is about: all of
    that question's meaning, beyond the term it was told to start from."""
    if plan.kind != "deeper":
        return False
    said = meaning.concepts(text) - meaning.concepts(plan.term or "")
    return any((other := meaning.concepts(topic)) and other <= said for topic in plan.avoid)
