"""Writing an interview's questions through the quality gate (C9: Q1, Q8, Q9, Q12, Q53; ADR-0108),
without a database: refused questions are replaced within a budget and counted, follow-ups are
kept, and the coding question gets languages that suit it, starter code from one signature and
at most a setting from the resume."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.ai.mock import RESPONDERS, MockEmbeddings
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.engine.context import LibraryQuestion
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.interviews import plan as plans
from hirevion_core.interviews.background import coding_background, names_someone, private_names
from hirevion_core.interviews.plan import (
    CODING_PURPOSE,
    PURPOSE,
    PlanOwner,
    coding_item,
    compose,
    inputs_from,
)
from hirevion_core.interviews.quality import PURPOSE as CRITIC
from hirevion_core.observability import Signals

from .engine.factory import PROFILE, library, make_context

OWNER = PlanOwner(uuid4(), uuid4())
JOB = "Title: Backend Engineer\nRequired skill: Python\nRequired skill: PostgreSQL"
Reply = Callable[[Sequence[ChatMessage]], Any]


class Desk:
    """The mock AI with what it was asked."""

    def __init__(self, **scripted: Reply | dict[str, Any]) -> None:
        settings = AiSettings(profile="mock")  # type: ignore[call-arg]
        self.llm, self.recorder = offline_llm(settings)
        self.asked: list[tuple[str, str]] = []
        for purpose in (PURPOSE, CRITIC, CODING_PURPOSE):
            self.llm.scripted[purpose] = self._heard(
                purpose, scripted.get(purpose.split(".")[1], RESPONDERS[purpose])
            )
        embeddings = MockEmbeddings(self.recorder, settings)
        self.ai: Any = type("Services", (), {"llm": self.llm, "embeddings": embeddings})()

    def _heard(self, purpose: str, reply: Any) -> Reply:
        def answer(messages: Sequence[ChatMessage]) -> Any:
            self.asked.append((purpose, messages[-1]["content"]))
            return reply(messages) if callable(reply) else reply

        return answer

    def calls(self, purpose: str) -> list[str]:
        return [body for asked, body in self.asked if asked == purpose]


def draft(**context: Any) -> plans._Draft:
    built = make_context(questions=[], minutes=20, **context)
    # The taxonomy puts FastAPI next to Python (`jobs.taxonomy.relations`).
    inputs = inputs_from(built, JOB, seed=1, adjacent=["FastAPI"], people=["Asha Verma"])
    return plans._Draft(inputs, existing=[], asked=[], base_version=0)


def ai_items(items: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [i for i in items if i["checked"] is not None]


async def test_every_ai_question_passes_the_rules_and_the_critic_and_keeps_follow_ups() -> None:
    desk = Desk()
    composed = await compose(desk.ai, OWNER, draft(profile=PROFILE))
    written = ai_items(composed.items)
    assert written and all(i["checked"] == "full" for i in written)
    assert all([r["when"] for r in i["follow_up_rules"]] == ["strong", "partial", "weak"]
               for i in written)  # fmt: skip
    assert len(desk.calls(CRITIC)) == 1  # one call for the lot, whatever the skills
    report = composed.report
    assert (report.refused, report.rounds, report.unchecked) == (0, 0, 0)
    assert report.kept == report.written == len(written)
    # The fixed resume question has follow-ups that suit any project.
    [resume] = [i for i in composed.items if i["source"] == "resume"]
    assert len(resume["follow_up_rules"]) == 3 and resume["checked"] is None


def _refuse_first(*numbers: int) -> Reply:
    """A critic that refuses `numbers` in its first call and nothing after."""
    calls = 0

    def judge(messages: Sequence[ChatMessage]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        count = len(re.findall(r'^\s*"number": \d+', messages[-1]["content"], re.MULTILINE))
        return {
            "verdicts": [
                {
                    "number": n,
                    "problems": ["wrong_level"] if calls == 1 and n in numbers else [],
                    "reason": "Too easy" if calls == 1 and n in numbers else "",
                }
                for n in range(1, count + 1)
            ]
        }

    return judge


async def test_a_refused_question_is_replaced_and_the_model_told_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counted: list[tuple[str, int]] = []
    monkeypatch.setattr(
        Signals, "question_rejected", lambda _self, reason, n=1: counted.append((reason, n))
    )
    whole = len(ai_items((await compose(Desk().ai, OWNER, draft())).items))
    desk = Desk(critic=_refuse_first(1, 2))
    composed = await compose(desk.ai, OWNER, draft())
    assert len(ai_items(composed.items)) == whole  # both slots were filled again
    assert composed.report.rounds == 1 and dict(composed.report.turned_away) == {"wrong_level": 2}
    assert counted == [("wrong_level", 2)]
    again = [body for body in desk.calls(PURPOSE) if "<turned_away>" in body]
    assert len(again) == 1 and "clearly easier or harder than its level" in again[0]
    keys = [i["key"] for i in composed.items]
    assert len(set(keys)) == len(keys)


async def test_replacements_stop_at_the_budget() -> None:
    def closed(messages: Sequence[ChatMessage]) -> Any:
        reply = RESPONDERS[PURPOSE](messages)
        for question in reply["questions"]:
            question["text"] = question["text"].replace("how would you", "would you ever")
        return reply

    desk = Desk(plan=closed)
    composed = await compose(desk.ai, OWNER, draft())
    assert ai_items(composed.items) == []
    assert composed.report.rounds == plans.MAX_TOP_UPS
    assert composed.report.turned_away["yes_no"] == composed.report.written > 0
    # The required skills still have something to ask: the generic question stands in.
    assert {i["skill"] for i in composed.items} >= {"Python", "PostgreSQL"}
    # A running interview asks again once, not twice: its candidate is waiting.
    late = await compose(desk.ai, OWNER, draft(), top_up=True)
    assert late.report.rounds == 1 and late.items == []


async def test_questions_stay_on_the_rules_alone_when_the_critic_says_nothing() -> None:
    desk = Desk(critic={"verdicts": []})
    composed = await compose(desk.ai, OWNER, draft())
    written = ai_items(composed.items)
    assert written and all(i["checked"] == "rules" for i in written)
    assert composed.report.unchecked == len(written)


async def test_a_question_that_means_what_another_does_is_replaced() -> None:
    desk = Desk()
    seen: list[str] = []

    def vectors(texts: list[str]) -> list[list[float]]:
        """The first two AI questions mean the same; every other is its own direction."""
        out = []
        for text in texts:
            if text not in seen:
                seen.append(text)
            at = max(1, seen.index(text)) - 1
            out.append([1.0 if n == at else 0.0 for n in range(200)])
        return out

    desk.ai.embeddings.scripted[plans.SIMILARITY_PURPOSE] = vectors
    composed = await compose(desk.ai, OWNER, draft())
    assert dict(composed.report.turned_away) == {"duplicate": 1}
    assert composed.report.rounds == 1


async def test_a_question_a_recruiter_removed_is_never_written_again() -> None:
    desk = Desk()
    first = await compose(desk.ai, OWNER, draft())
    removed = ai_items(first.items)[0]
    second = Desk(plan={"questions": [
        {**_as_reply(removed), "text": removed["text"]},
        {**_as_reply(removed), "text": "In Python, how would you keep a slow parser responsive?"},
    ]})  # fmt: skip
    given = draft()
    given.dropped = [removed]
    composed = await compose(second.ai, OWNER, given, top_up=True)
    assert composed.items == []
    assert set(composed.report.turned_away) == {"duplicate"}
    assert removed["text"] in second.calls(PURPOSE)[0]


def _as_reply(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "concept": entry["concept"],
        "difficulty": entry["difficulty"],
        "type": entry["type"],
        "expected_concepts": [],
    }


async def test_library_questions_keep_their_rules_and_skip_the_gate() -> None:
    rules = [{"when": "strong", "prompt": "And if the pool is exhausted?"}]
    approved = library("Python", "easy", "What is a connection pool for?", rules=rules)
    given = draft()
    given.inputs.context = replace(given.inputs.context, library=[approved])
    composed = await compose(Desk().ai, OWNER, given)
    [kept] = [i for i in composed.items if i["source"] == "library"]
    assert kept["follow_up_rules"] == rules and kept["checked"] is None


# --- The coding question the plan writes (C8-11, C9) ---------------------------------------------

SIGNATURE = {
    "function": "merge_intervals",
    "parameters": [{"name": "rows", "type": "list<list<int>>"}],
    "returns": "list<list<int>>",
}
TASK: dict[str, Any] = {
    "text": "Write merge_intervals(rows) that merges overlapping [start, end] pairs. "
    "Example: [[1, 3], [2, 6], [8, 9]] gives [[1, 6], [8, 9]].",
    "kind": "function",
    "skill": "Python",
    "concept": "Merging intervals",
    "expected_concepts": ["sort by start", "one pass"],
    "signature": SIGNATURE,
}
ALL_BUT_SQL = ["python", "javascript", "typescript", "java", "csharp", "cpp", "go"]


def coding(languages: Sequence[str] = ("python",), **context: Any) -> plans._Inputs:
    chosen = {
        "enabled": True,
        "languages": list(languages),
        "minutes": 15,
        "difficulty": "medium",
    }
    return draft(coding=chosen, **context).inputs


async def test_a_coding_question_that_cant_be_written_leaves_the_plan_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The provider failing (or an over-long answer) costs the coding question, never the plan."""
    desk = Desk()

    async def down(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("provider down")

    monkeypatch.setattr(desk.llm, "complete", down)
    assert await coding_item(desk.ai, OWNER, coding(), 7) is None


async def test_the_starter_code_is_the_same_task_in_every_language_offered() -> None:
    desk = Desk(plan_coding=TASK)
    written = await coding_item(desk.ai, OWNER, coding([*ALL_BUT_SQL, "sql"]), 7)
    assert written is not None
    assert written["languages"] == ALL_BUT_SQL  # a function isn't answered in SQL
    code = written["source_ref"]["starter_code"]
    assert list(code) == ALL_BUT_SQL
    assert "def merge_intervals(rows: list[list[int]]) -> list[list[int]]:" in code["python"]
    assert all(re.search("merge_?intervals", text, re.IGNORECASE) for text in code.values())
    assert written["time_limit_seconds"] == 900 and written["difficulty"] == "medium"


async def test_a_query_is_offered_in_sql_alone() -> None:
    query = {
        **TASK,
        "text": "Write one query that lists each customer with more than two orders this month.",
        "kind": "query",
        "skill": "PostgreSQL",
        "signature": None,
        "tables": [{"name": "orders", "fields": [{"name": "customer_id", "type": "int"}]}],
    }
    written = await coding_item(Desk(plan_coding=query).ai, OWNER, coding(["python", "sql"]), 7)
    assert written is not None and written["languages"] == ["sql"]
    assert "orders" in written["source_ref"]["starter_code"]["sql"]
    # A query when SQL wasn't chosen can't be answered at all, so it isn't used.
    assert await coding_item(Desk(plan_coding=query).ai, OWNER, coding(["java"]), 7) is None


async def test_a_signature_that_cant_be_written_out_costs_only_the_starter() -> None:
    odd = {**TASK, "signature": {**SIGNATURE, "returns": "tree<int>"}}
    written = await coding_item(Desk(plan_coding=odd).ai, OWNER, coding(), 7)
    assert written is not None and written["source_ref"]["starter_code"] == {}


async def test_a_library_coding_question_without_languages_doesnt_stand_in() -> None:
    """The pool leaves out a library coding question in none of the chosen languages, so the plan
    mustn't count it as the coding question either."""
    bare: LibraryQuestion = library(
        "Python", "medium", "Write a function that merges two sorted lists?", type="coding"
    )
    inputs = coding()
    inputs.context = replace(inputs.context, library=[bare])
    assert await coding_item(Desk(plan_coding=TASK).ai, OWNER, inputs, 7) is not None
    ready = replace(bare, coding={"languages": ["python"]})
    inputs.context = replace(inputs.context, library=[ready])
    assert await coding_item(Desk(plan_coding=TASK).ai, OWNER, inputs, 7) is None


# --- A setting from the resume (Q8) --------------------------------------------------------------


async def test_the_setting_may_come_from_the_resume_and_the_level_never_does() -> None:
    desk = Desk(plan_coding=TASK)
    written = await coding_item(desk.ai, OWNER, coding(profile=PROFILE), 7)
    assert written is not None
    [sent] = desk.calls(CODING_PURPOSE)
    assert "<background>" in sent and "Payments gateway" in sent
    assert "<level>\nmedium\n</level>" in sent and "Globex" not in sent
    ref = written["source_ref"]
    assert ref["from"] == "jd+resume" and len(ref["resume_projects"]) == 1
    assert written["difficulty"] == "medium"

    # The template leaves the resume out: so does the task.
    desk = Desk(plan_coding=TASK)
    without = await coding_item(desk.ai, OWNER, coding(profile=PROFILE, use_resume=False), 7)
    assert without is not None and without["source_ref"]["from"] == "jd"
    assert "<background>" not in desk.calls(CODING_PURPOSE)[0]


async def test_a_task_that_names_an_employer_is_written_again_from_the_job_alone() -> None:
    def tells(messages: Sequence[ChatMessage]) -> dict[str, Any]:
        if "<background>" not in messages[-1]["content"]:
            return TASK
        return {**TASK, "text": "Globex Labs keeps payments as pairs. " + TASK["text"]}

    desk = Desk(plan_coding=tells)
    written = await coding_item(desk.ai, OWNER, coding(profile=PROFILE), 7)
    assert written is not None and "Globex" not in written["text"]
    assert written["source_ref"]["from"] == "jd" and len(desk.calls(CODING_PURPOSE)) == 2


def test_only_what_fits_the_job_is_borrowed_and_nobody_is_named() -> None:
    profile = {
        "positions": [{"title": "Engineer", "company": "Globex Technologies Pvt Ltd"}],
        "education": [{"institution": "Northfield College"}],
        "skills": [{"name": n} for n in ("Cooking", "Postgres", "MySQL", "Python", "Redis")],
        "projects": [
            {"name": "Wedding site", "description": "A photo gallery in PHP."},
            {
                "name": "Globex ledger",
                "description": "Python service on PostgreSQL. Ask asha@example.com, 98765 43210.",
            },
        ],
    }
    names = private_names(profile, ["Asha Verma"])
    assert {"Asha", "Verma", "Globex", "Northfield College"} <= set(names)
    found = coding_background(
        profile, job_skills=["Python", "PostgreSQL"], adjacent=["MySQL"], names=names
    )
    assert found.skills == ("Postgres", "Python")  # what the job asks for before what is near it
    [ledger] = found.projects
    assert "Globex" not in ledger and "example.com" not in ledger and "98765" not in ledger
    assert not coding_background(profile, job_skills=["Kubernetes"], names=names)
    assert names_someone("Write a ledger for globex.", names)
    # A word the job itself uses is the job's, not the candidate's employer's.
    assert not names_someone("Read a Globex table.", names, allowed="Work on our Globex tables")


def test_an_employer_is_known_by_its_own_word_but_never_by_an_ordinary_one() -> None:
    employers = ["Lumenport Labs", "Corvane Systems", "Data Systems", "Cloud Technologies Pvt Ltd"]
    names = private_names({"positions": [{"company": name} for name in employers]})
    assert {"Lumenport", "Corvane", "Data Systems", "Cloud Technologies Pvt Ltd"} <= set(names)
    assert names_someone("Sum the orders of Lumenport per day.", names)
    assert not names_someone("Write a function that cleans data for a cloud report.", names)
