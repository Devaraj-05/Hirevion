"""What a coding question is judged with: its accepted approaches and its tests (C9, Q13 and Q79;
ADR-0142).

The AI writes them once for a question's exact words. Nothing it writes is believed: every
approach's solution is run in the sandbox and must pass every test, and the solutions must agree
with each other on inputs made from recipes. A kit that fails is written again, with what was
wrong, and after that it waits for a person. Only a `ready` kit is ever used; a question without
one is still asked, and its answer is judged by reading.

A recruiter can change a kit. It is then checked in the same way before it is used again.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ai.mock import respond_with
from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.coding.cases import (
    BadCase,
    check_args,
    check_rows,
    digest,
    expand,
    is_long,
    is_recipe,
    same,
)
from hirevion_core.coding.languages import is_query, supported
from hirevion_core.coding.sandbox.jobs import CASE_MS_DEFAULT, CASE_MS_MAX, Job, RunResult
from hirevion_core.coding.sandbox.queue import TESTS_WAIT, CodeRunner
from hirevion_core.coding.starters import BadSignature, Record, Signature, function_name, plan_of
from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.models import CodingKit
from hirevion_core.outbox import publish_event

log = logging.getLogger(__name__)

PURPOSE = "interview.coding_kit"
PROMPT_VERSION = "coding-kit-v1"
TOPIC = "coding.kits"
TRIES = 3
"""How often the AI writes a kit before a person has to."""
SHIFTS = 5
"""How many different inputs one recipe of `random_inputs` gives."""
SLOWEST_MS = 5_000
"""An accepted approach that takes longer than this on a test is too slow for an interview."""
_PROMPT = (files("hirevion_core.interviews") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)
CaseKind = Literal["visible", "hidden", "edge", "large"]


class RunnerAway(Exception):
    """The kit can't be checked now; the event is kept and tried again."""


class Approach(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    how: str = Field(min_length=1, max_length=1_500)
    time: str = Field(min_length=1, max_length=60)
    space: str = Field(min_length=1, max_length=60)
    key_ideas: list[str] = Field(default_factory=list, max_length=8)
    mistakes: list[str] = Field(default_factory=list, max_length=8)
    solution: str = Field(min_length=1, max_length=20_000)
    """Python for a function, SQLite for a query."""


class KitCase(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: CaseKind
    args: list[Any]
    expected: Any = None
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    """A long right answer's digest; `expected` is then empty."""
    known: bool = True
    """False: the approaches work the answer out when the kit is checked."""


class KitContent(BaseModel):
    signature: Signature | None = None
    tables: list[Record] = Field(default_factory=list, max_length=4)
    any_order: bool = False
    approaches: list[Approach] = Field(min_length=1, max_length=4)
    cases: list[KitCase] = Field(min_length=1, max_length=30)
    random_inputs: list[list[Any]] = Field(default_factory=list, max_length=5)
    case_ms: int = Field(default=CASE_MS_DEFAULT, ge=100, le=CASE_MS_MAX)
    """How long one test may take, from the slowest accepted approach."""


# What the AI writes (JSON inside strings: a schema can't say "any value")


class WrittenCase(BaseModel):
    name: str = Field(max_length=160)
    kind: CaseKind
    args: str = Field(max_length=20_000)
    expected: str = Field("", max_length=20_000)


class WrittenKit(BaseModel):
    signature: Signature | None = None
    tables: list[Record] = Field(default_factory=list, max_length=4)
    any_order: bool = False
    approaches: list[Approach] = Field(default_factory=list, max_length=4)
    cases: list[WrittenCase] = Field(default_factory=list, max_length=24)
    random_inputs: list[str] = Field(default_factory=list, max_length=5)


# Finding and asking for one


def text_key(text: str) -> str:
    """A question's words, whatever their spacing and case."""
    return hashlib.sha256(" ".join(text.split()).casefold().encode("utf-8")).hexdigest()


async def kit_for(session: AsyncSession, text: str) -> CodingKit | None:
    return await session.scalar(select(CodingKit).where(CodingKit.text_sha256 == text_key(text)))


async def ready_kit(session: AsyncSession, text: str) -> tuple[CodingKit, KitContent] | None:
    """The question's kit, only when it has passed its checks."""
    kit = await kit_for(session, text)
    if kit is None or kit.status != "ready" or kit.content is None:
        return None
    return kit, KitContent.model_validate(kit.content)


async def want_kit(
    session: AsyncSession,
    organization_id: UUID,
    text: str,
    *,
    skill: str | None = None,
    level: str | None = None,
    languages: Sequence[str] = (),
    signature: Mapping[str, Any] | None = None,
    tables: Sequence[Mapping[str, Any]] = (),
    starter_code: Mapping[str, str] | None = None,
    concepts: Sequence[str] = (),
) -> bool:
    """Asks the worker for a question's kit, once for the same words; True when it was new. Goes
    with the caller's transaction."""
    offered = supported(languages) or ["python"]
    question = {
        "skill": skill,
        "level": level,
        "languages": offered,
        "query": offered == ["sql"] or is_query(text, skill),
        "signature": dict(signature) if signature else None,
        "tables": [dict(table) for table in tables],
        "starter_code": {
            k: str(v)[:4_000] for k, v in (starter_code or {}).items() if k in offered
        },
        "concepts": [str(c)[:200] for c in concepts][:8],
    }
    kit_id = await session.scalar(
        insert(CodingKit)
        .values(
            id=uuid7(),
            organization_id=organization_id,
            text_sha256=text_key(text),
            text=text,
            question=question,
        )
        .on_conflict_do_nothing(index_elements=["organization_id", "text_sha256"])
        .returning(CodingKit.id)
    )
    if kit_id is None:
        return False
    await ask_for(session, organization_id, kit_id)
    return True


async def ask_for(session: AsyncSession, organization_id: UUID, kit_id: UUID) -> None:
    await publish_event(session, organization_id, TOPIC, {"kit_id": str(kit_id)}, key=str(kit_id))


async def want_for_item(
    session: AsyncSession, organization_id: UUID, item: Mapping[str, Any]
) -> bool:
    """The same for a question of an interview's plan."""
    if item.get("type") != "coding":
        return False
    ref = item.get("source_ref") or {}
    return await want_kit(
        session,
        organization_id,
        str(item["text"]),
        skill=item.get("skill"),
        level=item.get("difficulty"),
        languages=item.get("languages") or [],
        signature=ref.get("signature"),
        tables=ref.get("tables") or [],
        starter_code=ref.get("starter_code"),
        concepts=item.get("expected_concepts") or [],
    )


# Checking


def _has_name(code: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(name)}\b", code) is not None


def faults(content: KitContent, question: Mapping[str, Any]) -> list[str]:
    """What is wrong with a kit before anything is run."""
    found: list[str] = []
    query = bool(question.get("query"))
    if query:
        if not content.tables:
            return ["A query needs its tables"]
    elif content.signature is None:
        return ["A function needs its signature"]
    else:
        try:
            plan = plan_of(content.signature)
        except BadSignature as error:
            return [f"The signature can't be used: {error}"]
        if plan.returns.kind == "none" and not plan.parameters:
            return ["The function returns nothing and is given nothing"]
        for language, code in (question.get("starter_code") or {}).items():
            name = function_name(plan, language)
            if language != "sql" and code.strip() and not _has_name(code, name):
                found.append(f"The starter code in {language} has no function named {name}")
    kinds = [case.kind for case in content.cases]
    for kind, least in (("visible", 1), ("hidden", 2), ("edge", 1)):
        if kinds.count(kind) < least:  # type: ignore[arg-type]
            found.append(f"There should be at least {least} {kind} test{'s' if least > 1 else ''}")
    seen: set[str] = set()
    for case in content.cases:
        key = json.dumps(case.args, sort_keys=True)
        if key in seen:
            found.append(f"The test “{case.name}” is there twice")
        seen.add(key)
        if case.kind == "visible" and is_recipe(case.args):
            found.append(f"The example “{case.name}” has to be written out")
    for name, args in [
        *((f"The test “{case.name}”", case.args) for case in content.cases),
        *((f"Random input {n}", args) for n, args in enumerate(content.random_inputs, start=1)),
    ]:
        try:
            made = expand(args)
            if content.signature is not None and not query:
                check_args(made, content.signature)
            else:
                check_rows(made, content.tables)
        except (BadCase, KeyError, TypeError, ValueError) as error:
            found.append(f"{name}: {error}")
    told = [case for case in content.cases if case.known]
    if len(told) > 2 and all(same(case.expected, told[0].expected) for case in told):
        found.append("Every test expects the same result, so code that always returns it passes")
    return found


def job_for(
    content: KitContent,
    *,
    language: str,
    code: str,
    cases: Sequence[KitCase],
    urgent: bool = False,
) -> Job:
    """A run of `code` on `cases`. The expected answers stay here."""
    return Job(
        id=uuid4().hex,
        language=language,
        code=code,
        signature=content.signature if language != "sql" else None,
        tables=content.tables,
        cases=[case.args for case in cases],
        case_ms=content.case_ms,
        urgent=urgent,
    )


def right(case: KitCase, value: Any, *, any_order: bool) -> bool:
    if case.expected_sha256 is not None:
        return digest(value, any_order=any_order) == case.expected_sha256
    return same(value, case.expected, any_order=any_order)


def _shown(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 120 else f"{text[:117]}..."


async def _solve(
    runner: CodeRunner, content: KitContent, approach: Approach, *, query: bool
) -> tuple[RunResult, int]:
    """An approach's solution on every test and every random input."""
    extra = [(args, shift) for args in content.random_inputs for shift in range(1, SHIFTS + 1)][
        : 60 - len(content.cases)
    ]
    job = Job(
        id=uuid4().hex,
        language="sql" if query else "python",
        code=approach.solution,
        signature=None if query else content.signature,
        tables=content.tables,
        cases=[*(case.args for case in content.cases), *(args for args, _ in extra)],
        shifts=[*(0 for _ in content.cases), *(shift for _, shift in extra)],
        case_ms=CASE_MS_MAX,
    )
    return await runner.run(job, wait=TESTS_WAIT), len(extra)


async def check(
    runner: CodeRunner, content: KitContent, question: Mapping[str, Any]
) -> tuple[KitContent, list[str]]:
    """The kit with its long answers and its time limit worked out, and what is wrong with it.
    Raises `RunnerAway` when the sandbox can't be reached: an unchecked kit is never used."""
    found = faults(content, question)
    if found:
        return content, found
    query = bool(question.get("query"))
    cases = [case.model_copy() for case in content.cases]
    agreed: list[Any] | None = None
    slowest = 0
    for approach in content.approaches:
        result, _ = await _solve(runner, content, approach, query=query)
        if result.status == "not_run":
            raise RunnerAway(result.reason)
        if result.status == "compile_error":
            found.append(f"“{approach.name}” doesn't run: {result.error[:200]}")
            continue
        for case, got in zip(cases, result.cases, strict=False):
            if got.status != "ok":
                why = got.error or got.status.replace("_", " ")
                found.append(f"“{approach.name}” fails the test “{case.name}”: {why[:200]}")
                continue
            slowest = max(slowest, got.ms or 0)
            if (got.ms or 0) > SLOWEST_MS:
                found.append(f"“{approach.name}” is too slow on the test “{case.name}”")
            if not case.known:
                # The first solution answers it; the others have to say the same.
                case.known = True
                if is_long(got.value):
                    case.expected_sha256 = digest(got.value, any_order=content.any_order)
                    case.expected = None
                else:
                    case.expected = got.value
            elif not right(case, got.value, any_order=content.any_order):
                wanted = "" if case.expected_sha256 else f", not {_shown(case.expected)}"
                found.append(
                    f"“{approach.name}” gives {_shown(got.value)} for the test "
                    f"“{case.name}”{wanted}"
                )
        extra = [got.value if got.status == "ok" else got for got in result.cases[len(cases) :]]
        if any(got.status != "ok" for got in result.cases[len(cases) :]):
            found.append(f"“{approach.name}” fails on a random input")
        elif agreed is None:
            agreed = extra
        elif not all(
            same(a, b, any_order=content.any_order) for a, b in zip(agreed, extra, strict=True)
        ):
            found.append(f"“{approach.name}” and the first approach disagree on a random input")
    limit = min(CASE_MS_MAX, max(CASE_MS_DEFAULT, slowest * 3 + 1_000))
    return content.model_copy(update={"cases": cases, "case_ms": limit}), found[:12]


# Writing


def _message(text: str, question: Mapping[str, Any], problems: Sequence[str]) -> str:
    from hirevion_core.interviews.generation import prompt_block

    parts = [
        prompt_block("question", text),
        prompt_block("kind", "query" if question.get("query") else "function"),
        prompt_block("skill", str(question.get("skill") or "")),
        prompt_block("level", str(question.get("level") or "medium")),
        prompt_block("languages", ", ".join(question.get("languages") or [])),
    ]
    if question.get("signature"):
        parts.append(prompt_block("signature", json.dumps(question["signature"])))
    if question.get("tables"):
        parts.append(prompt_block("tables", json.dumps(question["tables"])))
    for language, code in (question.get("starter_code") or {}).items():
        parts.append(prompt_block("starter", f"{language}:\n{code}"))
    if question.get("concepts"):
        parts.append(prompt_block("expected", "\n".join(question["concepts"])))
    if problems:
        parts.append(prompt_block("problems", "\n".join(f"- {item}" for item in problems)))
    return "\n\n".join(parts)


def content_of(written: WrittenKit, question: Mapping[str, Any]) -> KitContent:
    """The AI's kit as it is stored. What the question already fixed wins over what the AI says.
    Raises ValueError with what can't be read."""
    cases = []
    for case in written.cases:
        try:
            args = json.loads(case.args)
            known = bool(case.expected.strip())
            expected = json.loads(case.expected) if known else None
        except ValueError as error:
            raise ValueError(f"The test “{case.name}” isn't JSON: {error}") from error
        if not isinstance(args, list):
            raise ValueError(f"The arguments of the test “{case.name}” aren't a list")
        cases.append(
            KitCase(name=case.name, kind=case.kind, args=args, expected=expected, known=known)
        )
    try:
        random_inputs = [json.loads(text) for text in written.random_inputs]
        return KitContent(
            signature=None
            if question.get("query")
            else Signature.model_validate(question["signature"])
            if question.get("signature")
            else written.signature,
            tables=[Record.model_validate(table) for table in question.get("tables") or []]
            or written.tables,
            any_order=written.any_order,
            approaches=written.approaches,
            cases=cases,
            random_inputs=random_inputs,
        )
    except ValidationError as error:
        first = error.errors()[0]
        raise ValueError(f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}") from error
    except ValueError as error:
        raise ValueError(f"A random input isn't JSON: {error}") from error


async def write(
    llm: LLMService,
    runner: CodeRunner,
    organization_id: UUID,
    kit_id: UUID,
    text: str,
    question: Mapping[str, Any],
) -> tuple[KitContent | None, list[str], str | None]:
    """A kit from the AI that passed its checks, or the last one with what is wrong with it."""
    content: KitContent | None = None
    problems: list[str] = []
    model: str | None = None
    for _ in range(TRIES):
        messages: list[ChatMessage] = [
            {"role": "system", "content": _PROMPT},
            {"role": "user", "content": _message(text, question, problems)},
        ]
        context = AiContext(
            organization_id=organization_id,
            purpose=PURPOSE,
            prompt_version=PROMPT_VERSION,
            input_refs={"kit_id": str(kit_id)},
        )
        result = await llm.complete(context, messages, WrittenKit, tier="strong")
        model = result.model
        try:
            content, problems = await check(runner, content_of(result.value, question), question)
        except ValueError as error:
            problems = [str(error)[:300]]
        if not problems:
            return content, [], model
        log.info("A coding kit failed its checks: %d problems", len(problems))
    return content, problems, model


async def handle_kit_event(
    db: Database,
    llm: LLMService,
    runner: CodeRunner,
    organization_id: UUID,
    payload: dict[str, Any],
) -> None:
    """Writes a question's kit, or checks one a person changed. No transaction is open during
    the AI's and the sandbox's work."""
    kit_id = UUID(str(payload["kit_id"]))
    async with db.tenant(organization_id) as session:
        kit = await session.get(CodingKit, kit_id)
        if kit is None or kit.status not in ("wanted", "checking"):
            return
        text, question, version = kit.text, dict(kit.question), kit.version
        given = KitContent.model_validate(kit.content) if kit.status == "checking" else None
    model: str | None = None
    if given is not None:
        content, problems = await check(runner, given, question)
    else:
        written, problems, model = await write(llm, runner, organization_id, kit_id, text, question)
        content = written  # type: ignore[assignment]
    async with db.tenant(organization_id) as session:
        kit = await session.get(CodingKit, kit_id, with_for_update=True)
        if kit is None or kit.version != version:
            return  # changed meanwhile: that change has its own event
        kit.content = content.model_dump(mode="json") if content is not None else None
        kit.problems = problems
        kit.status = "needs_person" if problems or content is None else "ready"
        kit.version = version + 1 if given is None else version
        kit.model = model or kit.model
        kit.checked_at = datetime.now(UTC)


async def give_up_kit(db: Database, organization_id: UUID, payload: dict[str, Any]) -> None:
    async with db.tenant(organization_id) as session:
        kit = await session.get(CodingKit, UUID(str(payload["kit_id"])), with_for_update=True)
        if kit is not None and kit.status in ("wanted", "checking"):
            kit.status = "needs_person"
            kit.problems = ["It couldn't be written and checked. Ask for it again."]


# The mock profile: kits for the two questions the mock plan writes, and one for any other
# function, so tests and end-to-end runs need no keys.

_MERGE_SORT = """def merge_intervals(rows):
    merged = []
    for start, end in sorted(rows):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged
"""
_MERGE_REPEAT = """def merge_intervals(rows):
    left = sorted([start, end] for start, end in rows)
    at = 0
    while at + 1 < len(left):
        if left[at + 1][0] <= left[at][1]:
            left[at] = [left[at][0], max(left[at][1], left[at + 1][1])]
            left.pop(at + 1)
        else:
            at += 1
    return left
"""
_FREQUENT = """SELECT customer_id, COUNT(*) FROM orders
WHERE ordered_at >= date('now', '-30 days') GROUP BY customer_id HAVING COUNT(*) > 2"""


def _approach(name: str, how: str, time: str, space: str, solution: str) -> dict[str, Any]:
    return {
        "name": name,
        "how": how,
        "time": time,
        "space": space,
        "key_ideas": ["Take the items in order", "Look at the last result only"],
        "mistakes": ["Forgetting the empty input"],
        "solution": solution,
    }


def _case(name: str, kind: str, args: Any, expected: Any = ...) -> dict[str, Any]:
    told = "" if expected is ... else json.dumps(expected)
    return {"name": name, "kind": kind, "args": json.dumps(args), "expected": told}


def _mock_kit(messages: Sequence[ChatMessage]) -> dict[str, Any]:
    body = messages[-1]["content"]
    if "<kind>\nquery" in body:
        old = {"id": 9, "customer_id": 2, "ordered_at": "2001-01-01"}
        new = [{"id": n, "customer_id": 7, "ordered_at": "2999-01-01"} for n in range(3)]
        return {
            "signature": None,
            "tables": [],
            "any_order": True,
            "approaches": [
                _approach("One grouped query", "Filter, group, count.", "O(n)", "O(n)", _FREQUENT)
            ],
            "cases": [
                _case("The example", "visible", [{"orders": new}], [[7, 3]]),
                _case("Too few orders", "hidden", [{"orders": new[:2]}], []),
                _case(
                    "Old orders don't count",
                    "hidden",
                    [{"orders": [*new, old, old, old]}],
                    [[7, 3]],
                ),
                _case("No orders", "edge", [{"orders": []}], []),
            ],
            "random_inputs": [],
        }
    if "merge_intervals" in body:
        pair = {"$make": "ints", "count": 2, "min": 0, "max": 60, "sorted": True}
        return {
            "signature": None,
            "tables": [],
            "any_order": False,
            "approaches": [
                _approach(
                    "Sort and merge in one pass",
                    "Sort by start, then extend or add.",
                    "O(n log n)",
                    "O(n)",
                    _MERGE_SORT,
                ),
                _approach(
                    "Sort and join neighbours",
                    "Sort, then join neighbours in place.",
                    "O(n^2)",
                    "O(n)",
                    _MERGE_REPEAT,
                ),
            ],
            "cases": [
                _case("The example", "visible", [[[1, 3], [2, 6], [8, 9]]], [[1, 6], [8, 9]]),
                _case("Nothing overlaps", "hidden", [[[5, 6], [1, 2]]], [[1, 2], [5, 6]]),
                _case("One inside another", "hidden", [[[1, 10], [2, 3]]], [[1, 10]]),
                _case("A chain", "hidden", [[[3, 5], [1, 3], [5, 8]]], [[1, 8]]),
                _case("No intervals", "edge", [[]], []),
                _case("One interval", "edge", [[[4, 4]]], [[4, 4]]),
                _case(
                    "Many intervals", "large", [{"$make": "repeat", "count": 3000, "value": [1, 2]}]
                ),
            ],
            "random_inputs": [json.dumps([[{**pair, "seed": n * 10} for n in range(1, 7)]])],
        }
    found = re.search(r"<signature>\n(.*?)\n</signature>", body, re.DOTALL)
    starter = re.search(r"def (\w+)\(([^)]*)\)", body)
    if found is None and starter is not None and len(starter.group(2).split(",")) == 2:
        # The simulator's own question: two numbers that add up to a target.
        name, (first, second) = (
            starter.group(1),
            [part.split(":")[0].strip() for part in starter.group(2).split(",")],
        )
        solution = (
            f"def {name}({first}, {second}):\n    seen = {{}}\n"
            f"    for at, value in enumerate({first}):\n"
            f"        if {second} - value in seen:\n"
            f"            return [seen[{second} - value], at]\n"
            f"        seen.setdefault(value, at)\n    return []\n"
        )
        return {
            "signature": {
                "function": name,
                "parameters": [
                    {"name": first, "type": "list<int>"},
                    {"name": second, "type": "int"},
                ],
                "returns": "list<int>",
                "records": [],
            },
            "tables": [],
            "any_order": True,
            "approaches": [
                _approach(
                    "One pass with a map",
                    "Remember where each number was.",
                    "O(n)",
                    "O(n)",
                    solution,
                )
            ],
            "cases": [
                _case("The example", "visible", [[2, 7, 11, 15], 9], [0, 1]),
                _case("Not the first pair", "hidden", [[3, 2, 4], 6], [1, 2]),
                _case("Negative numbers", "hidden", [[-3, 4, 90, 3], 0], [0, 3]),
                _case("No pair", "edge", [[1, 2], 9], []),
                _case("Nothing given", "edge", [[], 9], []),
                _case(
                    "A long list", "large", [{"$make": "range", "count": 20000, "min": 1}, 39999]
                ),
            ],
            "random_inputs": [],
        }
    # Any other question: a kit that can't pass, as the mock doesn't know the answer.
    return {
        "signature": None,
        "tables": [],
        "any_order": False,
        "approaches": [_approach("Unknown", "The mock can't solve this.", "O(1)", "O(1)", "pass")],
        "cases": [],
        "random_inputs": [],
    }


respond_with(PURPOSE, _mock_kit)
