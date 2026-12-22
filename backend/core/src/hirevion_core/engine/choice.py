"""Which of the questions that would do comes next (ADR-0106; product audit Q3): the one closest to
what the candidate just said. A preference, never a rule. The skill, the coverage and the
difficulty are settled first; only between questions that are equal in all of them does it count.
The same words always lead to the same question, and the reason is recorded in the event.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from hirevion_core.engine import meaning
from hirevion_core.engine.planner import _ladder, _unused
from hirevion_core.engine.state import RUNGS, InterviewState, PoolQuestion, SkillState


@dataclass(frozen=True, slots=True)
class Choice:
    question: PoolQuestion
    shared: tuple[str, ...]
    """What the answer and the question have in common."""


def distance(question: PoolQuestion, rung: str) -> tuple[int, int]:
    """How far a question is from the wanted difficulty, as the planner counts it."""
    wanted = RUNGS.index(rung) if rung in RUNGS else 1
    at = RUNGS.index(question.difficulty) if question.difficulty in RUNGS else 1
    return abs(at - wanted), -at


def _about(question: PoolQuestion) -> list[str]:
    """What a question is about: its concept first; its wording only when it has none, because
    the words of a question are mostly the words of any question."""
    named = [t for t in (question.concept, question.topic) if t]
    return [*named, *question.expected_concepts] or [question.text]


def prefer(state: InterviewState, skill: SkillState, rung: str, text: str) -> Choice | None:
    """Puts the best of the equally suitable questions first in the pool, which is where the
    planner looks, and says why; None when what was said favours none of them. A pinned question
    or a resume question that opens the skill still comes before any of these."""
    unused = _unused(state, skill.name)
    if any(q.source == "pinned" for q in unused):
        return None
    if skill.asked == 0 and any(q.source == "resume" for q in unused):
        return None
    ladder = _ladder(unused)
    if not text.strip() or not ladder:
        return None
    nearest = min(distance(q, rung) for q in ladder)
    equal = [q for q in ladder if distance(q, rung) == nearest]
    common = meaning.concepts(skill.name)  # every question on the skill has that
    best: tuple[int, PoolQuestion, frozenset[str]] | None = None
    for question in equal:
        shared = meaning.overlap(text, _about(question)) - common
        if shared and (best is None or len(shared) > best[0]):
            best = (len(shared), question, shared)
    if best is None:
        return None
    state.pool.remove(best[1])
    state.pool.insert(0, best[1])
    return Choice(best[1], tuple(sorted(best[2])))


def next_skill(state: InterviewState, text: str, left: Sequence[SkillState]) -> SkillState | None:
    """Of the skills with questions left, the next to ask about: required ones not yet covered
    come before any other; among equals, one the candidate just named."""
    if not left:
        return None
    first = [s for s in left if s.required and not s.covered and s.asked == 0]
    group = first or list(left)
    said = meaning.concepts(text)
    for skill in group:
        named = meaning.concepts(skill.name)
        if named and named <= said:
            return skill
    return group[0]
