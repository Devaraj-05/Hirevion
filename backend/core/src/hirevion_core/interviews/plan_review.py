"""A recruiter's review of an interview's questions before it happens (C9, Q64; ADR-0108).

They read every question with where it comes from and why it is there, and may reword, replace,
remove, add, reorder and approve them until the interview starts. The rules:

- `items` is always what will be asked; `edits` says what a person changed, with the item before
  and after, and the audit chain says who.
- Every change names the plan version it was made against. If someone else changed the questions
  meanwhile (or the plan was written again) it is refused, never merged.
- A person's wording passes the same quality gate as the AI's, as advice: they are told what is
  wrong with it and may keep it. Only a question about something a hiring decision may not use is
  refused.
- AI calls (the critic, the likeness check, a replacement) happen before the plan is locked, so a
  slow model never holds the interview up.

With the organisation's `plan_approval` on, approving also sends the invitation that was waiting
for it. A candidate who has been invited is never stopped by any of this.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.ai import AiServices
from hirevion_core.ai.types import AiContext, AiError
from hirevion_core.coding.kits import want_for_item
from hirevion_core.coding.languages import supported
from hirevion_core.engine.context import LibraryQuestion, library_question
from hirevion_core.engine.guardrails import safe_statement
from hirevion_core.engine.planner import concept_key, said
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_languages import pack_for
from hirevion_core.interviews import assignment
from hirevion_core.interviews.lifecycle import By, record_event
from hirevion_core.interviews.plan import (
    CROSS_SKILL_MAX,
    QUESTION_TYPES,
    RUNGS,
    SAME_SKILL_MAX,
    PlanOwner,
    _Draft,
    _inputs,
    coding_item,
    cosine,
    dropped_items,
    item,
    next_number,
    one_more,
    queue_plan,
)
from hirevion_core.interviews.quality import (
    PROMPT_VERSION,
    Asked,
    Problem,
    criticise,
    problem,
    rule_problems,
    statement_problems,
)
from hirevion_core.models import (
    Interview,
    InterviewEvent,
    InterviewQuestionPlan,
    Question,
    QuestionVersion,
)
from hirevion_core.models.interview_session import PlanEdit

log = logging.getLogger(__name__)

EDITABLE = ("scheduled", "invited", "expired")
"""An interview that hasn't started: its questions may still change."""
MAX_ITEMS = 100
TEXT_MIN, TEXT_MAX = 10, 1000
CODING_TEXT_MAX = 4000
REWRITTEN_BELOW = 0.6
"""Less alike than this, the new wording is another question: what the old one expected as an
answer, and its follow-ups, no longer belong to it."""

Approval = Literal["not_needed", "waiting", "approved", "changed"]


def approval_state(
    interview: Interview, version: int | None, approved_version: int | None, *, required: bool
) -> Approval:
    """Where the approval of a plan at `version` stands. A top-up while the interview runs is the
    engine's doing, so it doesn't undo one."""
    if approved_version is not None:
        if approved_version == version or interview.status not in EDITABLE:
            return "approved"
        return "changed"
    return "waiting" if required and interview.status in EDITABLE else "not_needed"


def invitation_waits(interview: Interview, approval: Approval, *, required: bool) -> bool:
    """Whether the first invitation can't be sent until the questions are approved."""
    return (
        required
        and interview.invited_at is None
        and interview.status in EDITABLE
        and approval != "approved"
    )


def reason(entry: Mapping[str, Any]) -> tuple[str, str]:
    """Why a question is in the plan: a code, and a sentence for the recruiter."""
    ref = entry.get("source_ref") or {}
    skill, level = entry.get("skill"), entry.get("difficulty")
    if ref.get("from") == "recruiter":
        return "recruiter", "Written by a recruiter for this interview"
    if entry.get("type") == "coding":
        borrowed = [*ref.get("resume_projects", []), *ref.get("resume_skills", [])]
        if borrowed:
            return "coding_background", (
                "The coding task for this job, in a setting the candidate's resume mentions"
            )
        return "coding", "The coding task, written for this job"
    if ref.get("top_up"):
        return "top_up", f"Added while the interview ran, to go on with {skill}"
    if "template" in ref:
        return "stand_in", (
            f"A general question: none of the written ones for {skill} passed the checks"
        )
    if entry.get("source") == "library":
        return "library", f"An approved question from your library for {skill} at {level} level"
    if entry.get("source") == "resume":
        return "resume", "Asks about something the candidate's resume says"
    return "job", f"Written for this job: {skill} at {level} level"


# Reading what a change is worked out from


@dataclass(slots=True)
class Desk:
    """The interview's questions and what the AI needs to judge or write one: read in a short
    transaction, used outside it."""

    owner: PlanOwner
    draft: _Draft

    @property
    def items(self) -> list[dict[str, Any]]:
        return self.draft.existing

    @property
    def skills(self) -> list[str]:
        return [share.name for share in self.draft.inputs.shares]

    def skill(self, name: str) -> str:
        """The interview's own spelling of `name`; refused when it isn't one of its skills."""
        found = next((s for s in self.skills if s.casefold() == name.strip().casefold()), None)
        if found is None:
            raise Invalid(
                "unknown-skill",
                f"Choose one of this interview's skills: {', '.join(self.skills)}",
                field="skill",
            )
        return found

    def entry(self, key: str) -> dict[str, Any]:
        return _entry(self.items, key)


def _entry(items: Sequence[dict[str, Any]], key: str) -> dict[str, Any]:
    found = next((entry for entry in items if entry["key"] == key), None)
    if found is None:
        raise NotFound("question-not-found", "That question isn't in this interview")
    return found


def _require_open(
    interview: Interview, plan: InterviewQuestionPlan | None, version: int
) -> InterviewQuestionPlan:
    if interview.status not in EDITABLE:
        raise Conflict(
            "questions-locked", "The questions can only be changed before the interview starts"
        )
    if plan is None or plan.status == "pending":
        raise Conflict("plan-not-ready", "The questions are still being prepared")
    if plan.status == "failed":
        raise Conflict("plan-failed", "The questions couldn't be prepared: ask for them again")
    if plan.version != version:
        raise Conflict(
            "plan-changed", "Someone changed these questions since you opened them: look again"
        )
    return plan


async def open_desk(session: AsyncSession, interview: Interview, version: int) -> Desk:
    plan = _require_open(interview, await session.get(InterviewQuestionPlan, interview.id), version)
    return Desk(
        PlanOwner(interview.id, interview.organization_id),
        _Draft(
            inputs=await _inputs(session, interview),
            existing=list(plan.items),
            asked=[],
            base_version=plan.version,
            dropped=dropped_items(plan),
        ),
    )


# Judging a person's wording


@dataclass(frozen=True, slots=True)
class Wording:
    """A question as a recruiter wants it asked."""

    text: str
    skill: str
    difficulty: str
    type: str = "technical"
    concept: str | None = None
    expected_concepts: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class Judgement:
    """What the gate says about a wording: advice, shown with the question."""

    warnings: tuple[Problem, ...] = ()
    checked: Literal["full", "rules"] = "rules"
    """`rules`: the AI couldn't be asked, so only the plain rules looked at it."""


def _clean_text(text: str, *, coding: bool) -> str:
    plain = text.strip() if coding else " ".join(text.split())
    limit = CODING_TEXT_MAX if coding else TEXT_MAX
    if any(ord(char) < 32 and char not in "\n\t" for char in plain):
        raise Invalid("invalid-characters", "Remove the control characters", field="text")
    if not TEXT_MIN <= len(plain) <= limit:
        raise Invalid(
            "invalid-text", f"Write the question in {TEXT_MIN} to {limit} characters", field="text"
        )
    return plain


def _rules(desk: Desk, wording: Wording) -> list[Problem]:
    if wording.type == "coding":
        found = statement_problems(wording.text)
        if safe_statement(wording.text) is None and not found:
            found.append(
                problem(
                    "unsayable",
                    message="It holds formatting or instructions that a candidate can't be shown",
                )
            )
        return found
    return rule_problems(
        wording.text,
        skill=wording.skill,
        concepts=wording.expected_concepts,
        other_skills=desk.skills,
        concept=wording.concept or "",
    )


def _repeats(other: str) -> Problem:
    shown = other if len(other) <= 120 else f"{other[:117]}..."
    return problem("duplicate", message=f'It asks what this question already asks: "{shown}"')


def _others(desk: Desk, besides: str | None) -> list[tuple[str, str, str | None]]:
    """Every other question of the interview: its skill, text and concept."""
    pinned = [(q.skill_name, q.text, None) for q in desk.draft.inputs.context.pinned]
    return pinned + [
        (str(e["skill"]), str(e["text"]), e.get("concept"))
        for e in desk.items
        if e["key"] != besides
    ]


async def _alike(ai: AiServices, desk: Desk, wording: Wording, besides: str | None) -> str | None:
    """The question of the interview that means the same as `wording`, if any."""
    others = _others(desk, besides)
    if not others:
        return None
    context = AiContext(
        organization_id=desk.owner.organization_id,
        purpose="questions.plan_similarity",  # as plan.py: the same comparison
        prompt_version=PROMPT_VERSION,
        input_refs={"interview_id": str(desk.owner.id)},
    )
    texts = [wording.text, *(text for _, text, _ in others)]
    first, *rest = (await ai.embeddings.embed(context, texts)).vectors
    for (skill, text, _), vector in zip(others, rest, strict=True):
        same = skill.casefold() == wording.skill.casefold()
        if cosine(first, vector) >= (SAME_SKILL_MAX if same else CROSS_SKILL_MAX):
            return text
    return None


async def judge(
    ai: AiServices | None, desk: Desk, wording: Wording, *, besides: str | None = None
) -> Judgement:
    """The gate's advice on a person's wording. Refused only when it asks about something a
    hiring decision may not use; without the AI the rules judge alone."""
    problems = _rules(desk, wording)
    _refuse_protected(problems)
    concept = concept_key(wording.concept)
    repeated = next(
        (
            text
            for _, text, other in _others(desk, besides)
            if said(text) == said(wording.text) or (concept and concept_key(other) == concept)
        ),
        None,
    )
    checked: Literal["full", "rules"] = "rules"
    if ai is not None:
        if wording.type != "coding":
            [verdict] = await criticise(
                ai.llm,
                desk.owner.organization_id,
                {"interview_id": str(desk.owner.id)},
                desk.draft.inputs.context.job.title,
                [Asked(wording.text, wording.skill, wording.difficulty, wording.expected_concepts)],
                desk.draft.inputs.context.language,
            )
            if verdict is not None:
                checked = "full"
                _refuse_protected(verdict)
                known = {p.code for p in problems}
                problems += [p for p in verdict if p.code not in known]
        if repeated is None:
            try:
                repeated = await _alike(ai, desk, wording, besides)
            except AiError as error:
                log.warning("The likeness of an edited question couldn't be checked: %s", error)
    if repeated is not None:
        problems.append(_repeats(repeated))
    return Judgement(tuple(problems), checked)


def _refuse_protected(problems: Sequence[Problem]) -> None:
    found = next((p for p in problems if p.code == "protected"), None)
    if found is not None:
        raise Invalid("question-not-allowed", found.message, field="text")


# Changing


async def _claim(
    session: AsyncSession, interview: Interview, version: int
) -> InterviewQuestionPlan:
    """The plan, held for the change. `interview` is already locked by the caller, so it can't
    start meanwhile."""
    plan = await session.get(
        InterviewQuestionPlan, interview.id, with_for_update=True, populate_existing=True
    )
    return _require_open(interview, plan, version)


async def _save(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    plan: InterviewQuestionPlan,
    items: list[dict[str, Any]],
    action: str,
    *,
    edit: PlanEdit | None = None,
    details: Mapping[str, object] | None = None,
) -> InterviewQuestionPlan:
    plan.items = items
    if edit is not None:
        plan.edits = [*(plan.edits or []), edit]
    plan.version += 1
    await session.flush()
    for entry in items:
        # A coding question in new words needs its own tests; the same words keep theirs.
        await want_for_item(session, interview.organization_id, entry)
    held_in = pack_for(interview.locale)
    if not all(held_in.written_in(str(entry["text"])) for entry in items):
        await queue_plan(session, interview, action="translate")  # ADR-0161
    await record(
        session,
        actor,
        f"interview_questions.{action}",
        "interview",
        interview.id,
        details={"version": plan.version, **(details or {})},
    )
    return plan


def _edit(
    actor: Actor,
    action: Literal["edited", "replaced", "removed", "added"],
    key: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> PlanEdit:
    return PlanEdit(
        key=key,
        action=action,
        by=str(actor.user_id),
        at=datetime.now(UTC).isoformat(),
        before=before,
        after=after,
    )


def _about(entry: Mapping[str, Any], key: str) -> dict[str, object]:
    """What the audit chain keeps: which question, never its words (they may quote a resume)."""
    return {"key": key, "skill": entry["skill"], "difficulty": entry["difficulty"]}


def _marked(entry: dict[str, Any], judgement: Judgement) -> dict[str, Any]:
    warnings = [{"code": w.code, "message": w.message} for w in judgement.warnings]
    return {**entry, "checked": judgement.checked, "warnings": warnings}


@dataclass(frozen=True, slots=True)
class Change:
    """A recruiter's change to one question; None leaves a part as it is."""

    text: str | None = None
    expected_concepts: Sequence[str] | None = None
    follow_ups: Mapping[str, str] | None = None
    """What to ask next, by "strong", "partial" and "weak"; one left out has none."""


def _concepts(concepts: Sequence[str]) -> list[str]:
    return [plain for c in concepts if (plain := " ".join(c.split())[:200])][:20]


def _follow_up_rules(follow_ups: Mapping[str, str]) -> list[dict[str, Any]]:
    """A person's own follow-ups: kept as written, less any about a protected topic."""
    rules: list[dict[str, Any]] = []
    for when in ("strong", "partial", "weak"):
        prompt = " ".join((follow_ups.get(when) or "").split())[:500]
        if not prompt:
            continue
        if statement_problems(prompt):
            raise Invalid(
                "question-not-allowed",
                "A follow-up asks about something that can't be asked in an interview",
                field="follow_ups",
            )
        rules.append({"when": when, "prompt": prompt})
    return rules


def _rewritten(before: str, after: str) -> bool:
    old, new = before.casefold().split(), after.casefold().split()
    return SequenceMatcher(None, old, new).ratio() < REWRITTEN_BELOW


def changed(entry: dict[str, Any], change: Change) -> dict[str, Any]:
    """`entry` with `change`: the same question in other words keeps what it expects as an
    answer; another question under the same key doesn't."""
    coding = entry.get("type") == "coding"
    after = dict(entry)
    if change.text is not None:
        after["text"] = _clean_text(change.text, coding=coding)
        if not coding and _rewritten(str(entry["text"]), after["text"]):
            after |= {
                "concept": None,
                "expected_concepts": [],
                "rubric": [],
                "follow_up_rules": [],
                "source": "generated",
                "source_ref": {"from": "recruiter", "plan": True, "concept": None},
            }
            if after["type"] in ("resume_based", "project_based"):
                after["type"] = "technical"
    if change.expected_concepts is not None:
        after["expected_concepts"] = _concepts(change.expected_concepts)
    if change.follow_ups is not None:
        after["follow_up_rules"] = _follow_up_rules(change.follow_ups)
    if change.text is not None or change.follow_ups is not None:
        # These are the words now: what they were translated from no longer is (ADR-0161).
        ref = dict(after["source_ref"] or {})
        ref.pop("original_text", None)
        ref.pop("original_follow_ups", None)
        after["source_ref"] = ref
    return after


def wording_of(entry: Mapping[str, Any]) -> Wording:
    return Wording(
        text=str(entry["text"]),
        skill=str(entry["skill"]),
        difficulty=str(entry["difficulty"]),
        type=str(entry["type"]),
        concept=entry.get("concept"),
        expected_concepts=list(entry.get("expected_concepts") or []),
    )


async def judge_change(
    ai: AiServices | None, desk: Desk, key: str, change: Change
) -> Judgement | None:
    """The gate's advice on question `key` with `change`; None when neither its words nor what it
    expects changed, so the advice it has still stands."""
    before = desk.entry(key)
    after = changed(before, change)
    if (after["text"], after["expected_concepts"]) == (before["text"], before["expected_concepts"]):
        return None
    judgement = await judge(ai, desk, wording_of(after), besides=key)
    if before["expected_concepts"] and not after["expected_concepts"]:
        lost = problem("no_expected_points")
        return Judgement((*judgement.warnings, lost), judgement.checked)
    return judgement


async def edit(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    key: str,
    change: Change,
    judgement: Judgement | None,
) -> InterviewQuestionPlan:
    """Saves a new wording (and what a strong answer covers, and the follow-ups)."""
    plan = await _claim(session, interview, version)
    before = _entry(plan.items, key)
    after = changed(before, change)
    if after == before:
        return plan
    if judgement is not None:
        after = _marked(after, judgement)
    after = {**after, "edited": True}
    return await _save(
        session,
        actor,
        interview,
        plan,
        [after if entry["key"] == key else entry for entry in plan.items],
        "edited",
        edit=_edit(actor, "edited", key, before, after),
        details=_about(after, key),
    )


async def replace(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    key: str,
    new: dict[str, Any],
    desk: Desk,
    judgement: Judgement | None = None,
) -> InterviewQuestionPlan:
    """Puts `new` where the question `key` was: from `another` (the gate already passed it), or
    from `from_library` with `judge_library`'s advice."""
    plan = await _claim(session, interview, version)
    before = _entry(plan.items, key)
    if judgement is not None:
        new = _marked(new, judgement)
    items = [new if entry["key"] == key else entry for entry in plan.items]
    _require_covered(desk, items, before)
    return await _save(
        session,
        actor,
        interview,
        plan,
        items,
        "replaced",
        edit=_edit(actor, "replaced", key, before, new),
        details={**_about(before, key), "with": new["key"], "source": new["source"]},
    )


async def remove(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    key: str,
    desk: Desk,
) -> InterviewQuestionPlan:
    plan = await _claim(session, interview, version)
    before = _entry(plan.items, key)
    items = [entry for entry in plan.items if entry["key"] != key]
    if before["type"] == "coding":
        raise Invalid(
            "coding-question-needed",
            "This interview has a coding question: reword or replace it instead",
        )
    _require_covered(desk, items, before)
    return await _save(
        session,
        actor,
        interview,
        plan,
        items,
        "removed",
        edit=_edit(actor, "removed", key, before, None),
        details=_about(before, key),
    )


def _require_covered(desk: Desk, items: Sequence[dict[str, Any]], gone: Mapping[str, Any]) -> None:
    """A required skill keeps at least one question: without any it couldn't be scored."""
    folded = str(gone["skill"]).casefold()
    if not any(s.required and s.name.casefold() == folded for s in desk.draft.inputs.shares):
        return
    left = [e for e in items if e["type"] != "coding" and str(e["skill"]).casefold() == folded]
    pinned = [
        q
        for q in desk.draft.inputs.context.pinned
        if q.type != "coding" and q.skill_name.casefold() == folded
    ]
    if gone["type"] != "coding" and not left and not pinned:
        raise Invalid(
            "last-question",
            f"{gone['skill']} is required for this job: keep at least one question on it",
        )


@dataclass(frozen=True, slots=True)
class NewQuestion:
    """A question a recruiter writes themselves."""

    skill: str
    difficulty: str
    text: str
    type: str = "technical"
    expected_concepts: Sequence[str] = ()
    follow_ups: Mapping[str, str] = field(default_factory=dict)


def written(desk: Desk, question: NewQuestion) -> dict[str, Any]:
    """The plan item for a recruiter's own question, checked for form."""
    if question.difficulty not in RUNGS:
        raise Invalid("invalid-difficulty", "Choose easy, medium or hard", field="difficulty")
    if question.type not in QUESTION_TYPES - {"resume_based", "project_based"}:
        raise Invalid(
            "invalid-type",
            "Choose a spoken question's type: coding is decided when scheduling",
            field="type",
        )
    return item(
        f"plan:{next_number([*desk.items, *desk.draft.dropped])}",
        skill=desk.skill(question.skill),
        difficulty=question.difficulty,
        type=question.type,
        text=_clean_text(question.text, coding=False),
        concept=None,
        expected_concepts=_concepts(question.expected_concepts),
        source="generated",
        source_ref={"from": "recruiter"},
        follow_up_rules=_follow_up_rules(question.follow_ups),
    )


async def add(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    new: dict[str, Any],
    judgement: Judgement,
) -> InterviewQuestionPlan:
    """Adds `new` (from `written` or `from_library`) at the end of the plan."""
    plan = await _claim(session, interview, version)
    if len(plan.items) >= MAX_ITEMS:
        raise Invalid("too-many-questions", f"An interview holds up to {MAX_ITEMS} questions")
    new = {**_marked(new, judgement), "added": True}
    return await _save(
        session,
        actor,
        interview,
        plan,
        [*plan.items, new],
        "added",
        edit=_edit(actor, "added", new["key"], None, new),
        details={**_about(new, new["key"]), "source": new["source"]},
    )


async def reorder(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    skill: str,
    keys: Sequence[str],
) -> InterviewQuestionPlan:
    """Puts one skill's questions in the order of `keys`. The interviewer still moves between
    levels with the answers; within a level it takes them in this order."""
    plan = await _claim(session, interview, version)
    mine = [e for e in plan.items if str(e["skill"]).casefold() == skill.strip().casefold()]
    if not mine or sorted(e["key"] for e in mine) != sorted(keys):
        raise Invalid(
            "invalid-order", "List each of the skill's questions exactly once", field="keys"
        )
    by_key = {entry["key"]: entry for entry in mine}
    ordered = iter([by_key[key] for key in keys])
    items = [next(ordered) if entry["key"] in by_key else entry for entry in plan.items]
    if items == plan.items:
        return plan
    return await _save(
        session,
        actor,
        interview,
        plan,
        items,
        "reordered",
        details={"skill": mine[0]["skill"]},
    )


async def judge_library(
    ai: AiServices | None, desk: Desk, new: dict[str, Any], *, instead_of: str | None = None
) -> Judgement:
    """A person already approved a library question's wording: only whether it repeats another
    question, or asks what may never be asked, is looked at."""
    judgement = await judge(None, desk, wording_of(new), besides=instead_of)
    repeats = [p for p in judgement.warnings if p.code == "duplicate"]
    if not repeats and ai is not None:
        try:
            alike = await _alike(ai, desk, wording_of(new), instead_of)
        except AiError as error:
            log.warning("The likeness of a library question couldn't be checked: %s", error)
            alike = None
        repeats = [_repeats(alike)] if alike is not None else []
    return Judgement(tuple(repeats), "rules")


# Another question in its place


async def another(ai: AiServices, desk: Desk, key: str) -> dict[str, Any]:
    """One new AI question of the same skill and level as `key`, through the whole gate."""
    before = desk.entry(key)
    if before["type"] == "coding":
        turned_down = [
            str(e["text"]) for e in [before, *desk.draft.dropped] if e["type"] == "coding"
        ]
        found = await coding_item(
            ai,
            desk.owner,
            desk.draft.inputs,
            next_number([*desk.items, *desk.draft.dropped]),
            instead_of=turned_down,
        )
    else:
        found = await one_more(
            ai, desk.owner, desk.draft, str(before["skill"]), str(before["difficulty"])
        )
    if found is None:
        raise Conflict(
            "no-replacement", "The AI wrote nothing that passed the checks: try again, or write one"
        )
    return found


async def from_library(
    session: AsyncSession, desk: Desk, question_id: UUID, *, instead_of: str | None = None
) -> dict[str, Any]:
    """An approved library question on one of the interview's skills, as a plan item. In place of
    the coding question only another one in the interview's languages will do."""
    row = await session.scalar(
        select(QuestionVersion)
        .join(
            Question,
            (Question.id == QuestionVersion.question_id)
            & (Question.current_version == QuestionVersion.version),
        )
        .where(Question.id == question_id, Question.status == "approved")
    )
    if row is None:
        raise Invalid(
            "question-not-usable",
            "Choose an approved question from the library",
            field="library_question_id",
        )
    question = library_question(row)
    coding = instead_of is not None and desk.entry(instead_of)["type"] == "coding"
    if (question.type == "coding") is not coding:
        raise Invalid(
            "invalid-type",
            "Choose a coding question" if coding else "Choose a spoken question",
            field="library_question_id",
        )
    languages = _languages(desk, question) if coding else []
    skill = desk.skill(question.skill_name)
    new = item(
        f"q:{question.question_id}:{question.version}",
        skill=skill,
        difficulty=question.difficulty,
        type=question.type,
        text=question.text,
        concept=None,
        expected_concepts=question.expected_concepts,
        source="library",
        source_ref={"question_id": str(question.question_id), "version": question.version},
        rubric=question.rubric,
        time_limit_seconds=question.time_limit_seconds,
        languages=languages,
        follow_up_rules=question.follow_up_rules,
    )
    pinned = {q.question_id for q in desk.draft.inputs.context.pinned}
    if question.question_id in pinned or any(e["key"] == new["key"] for e in desk.items):
        raise Invalid(
            "already-in-interview",
            "This interview already asks that question",
            field="library_question_id",
        )
    return new


def _languages(desk: Desk, question: LibraryQuestion) -> list[str]:
    chosen = supported(desk.draft.inputs.context.coding.get("languages") or [])
    own = supported((question.coding or {}).get("languages") or [])
    both = [lang for lang in own if lang in chosen] if chosen else own
    if not both:
        raise Invalid(
            "invalid-language",
            "That question can't be answered in this interview's languages",
            field="library_question_id",
        )
    return both


# Approving


async def approve(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    version: int,
    *,
    settings: IdentitySettings,
) -> InterviewQuestionPlan:
    """Says these questions, as they stand, are the ones to ask. An invitation that was waiting
    for it goes out now."""
    plan = await _claim(session, interview, version)
    if plan.approved_version != plan.version:
        plan.approved_by = actor.user_id
        plan.approved_at = datetime.now(UTC)
        plan.approved_version = plan.version
        await session.flush()
        await record_event(
            session,
            interview,
            "questions.approved",
            By.user(actor),
            from_status=interview.status,
            details={"version": plan.version, "questions": len(plan.items)},
        )
    held = await session.scalar(
        select(
            exists().where(
                InterviewEvent.interview_id == interview.id,
                InterviewEvent.action == assignment.HELD,
            )
        )
    )
    if held and interview.status == "scheduled" and interview.invited_at is None:
        await assignment.invite(session, actor, interview, settings=settings)
    return plan


async def ask_again(session: AsyncSession, actor: Actor, interview: Interview) -> None:
    """Asks the worker once more for questions it couldn't prepare."""
    plan = await session.get(InterviewQuestionPlan, interview.id, populate_existing=True)
    if interview.status not in ("scheduled", "invited"):
        raise Conflict("questions-locked", "Only an interview still to come has questions prepared")
    if plan is not None and plan.status != "failed":
        raise Conflict("plan-not-failed", "The questions are ready or being prepared")
    await queue_plan(session, interview)
    await record(
        session, actor, "interview_questions.asked_again", "interview", interview.id, details={}
    )
