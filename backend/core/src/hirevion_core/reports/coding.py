"""The coding report (PRD §47, §48; SP-16, ADR-0033): each coding question, the final code and every
submission, the AI's review of the code with its evidence, and the console's integrity signals.

The code was typed in a plain text console and run on the question's tests in a sandbox where
those exist (ADR-0141); each question says whether it was. Its verdict comes first (ADR-0142).
The complexity figures are estimates from reading, and the integrity signals are for a reviewer to
weigh, never proof. The result is out of 100: each criterion's points are worked out from its
score and weight when the report is made (`evaluation.points`, ADR-0107).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from hirevion_core.coding.final import FinalCode, final_codes
from hirevion_core.coding.signals import Event, IntegritySignals, integrity_signals
from hirevion_core.evaluation.points import with_points
from hirevion_core.models import InterviewQuestion
from hirevion_core.models.coding import LANGUAGE_NAMES
from hirevion_core.reports import blocks as b
from hirevion_core.reports.blocks import Block, Document, Section
from hirevion_core.reports.data import InterviewData

WROTE = "The candidate typed the code in a plain text box and submitted it. "
READ = (
    "The AI also read it after the interview and followed example inputs through it, and every "
    "score cites lines of the code. Time and space complexity are the reviewer's estimates."
)
RUN = (
    "The code was run on the question's tests in a closed sandbox, and those tests decide whether "
    "it is correct. "
)
RUN_PARTLY = (
    "Where a question has checked tests, the code was run on them in a closed sandbox, and those "
    "tests decide whether it is correct. The other code wasn't run; there, reading it decides. "
)
NOT_RUN = (
    "It wasn't run, so there are no test results, and reading it decides whether it is correct. "
)
SIGNALS_NOTE = (
    "Integrity signals describe what happened in the code box. They are for a reviewer to weigh, "
    "never proof: pasting from one's own notes or leaving the box to re-read the question is "
    "ordinary."
)
CODE_MAX = 20_000
CRITERIA_LABELS = {
    "correctness": "Correctness",
    "approach": "Approach",
    "edge_cases": "Edge cases",
    "time_complexity": "Time complexity (estimated)",
    "space_complexity": "Space complexity (estimated)",
    "code_quality": "Code quality",
    "readability": "Readability",
}
SOURCE_LABELS = {
    "submitted": "submitted by the candidate",
    "time_limit": "kept when the time ran out",
    "closed": "kept when the question ended",
    "snapshot": "the last saved text",
    "none": "nothing was typed",
}


BREAKS_LABELS = {
    "ordinary": "Ordinary inputs",
    "edge": "Unusual inputs only",
    "none": "Nothing yet, but it is unsafe or wasteful",
}
METHOD = WROTE + RUN_PARTLY + READ
"""Over several interviews; one interview's own report says it exactly (`method`)."""
VERDICT_LABELS = {
    "correct": "Correct",
    "partially_correct": "Partially correct",
    "incorrect": "Incorrect",
    "not_enough": "Not enough to judge",
}
KIND_LABELS = {
    "visible": "Example",
    "hidden": "Ordinary",
    "edge": "Edge case",
    "large": "Large input",
}
STATUS_LABELS = {
    "passed": "Passed",
    "wrong": "Wrong result",
    "error": "Stopped with an error",
    "timeout": "Took too long",
    "memory": "Used too much memory",
    "output": "Printed too much",
    "crashed": "Stopped before a result",
    "not_reached": "Not tried, after earlier stops",
}
NOT_RUN_REASONS = {
    "no_tests": "This question has no checked tests, so the code wasn't run.",
    "language": "Code in this language can't be run here, so it was only read.",
}
NOT_RUN_ELSE = "The code couldn't be run at the time. That says nothing about the candidate."
CUT_SHORT = "The interview ended before the candidate could answer, so it isn't scored."


def language_name(language: str | None) -> str | None:
    return LANGUAGE_NAMES.get(language, language) if language else None


def coding_questions(data: InterviewData) -> list[InterviewQuestion]:
    return [q for q in data.questions if q.kind == "coding"]


def finals(data: InterviewData) -> dict[UUID, FinalCode]:
    """Each coding question's final code, as the evaluator reviewed it."""
    return final_codes(data.submissions, data.snapshots)


def review(data: InterviewData) -> Mapping[str, Any]:
    """The evaluation's coding entry with its points (empty before the interview is evaluated)."""
    if data.evaluation is None:
        return {}
    slot = (data.evaluation.summary or {}).get("coding")
    return with_points(slot) if slot else {}


def method(data: InterviewData) -> str:
    """How the code was judged, true for this very interview."""
    judged = [q for q in review(data).get("questions") or [] if q.get("status") == "scored"]
    ran = [q for q in judged if (q.get("tests") or {}).get("status") in ("ran", "compile_error")]
    how = NOT_RUN if not ran else RUN if len(ran) == len(judged) else RUN_PARTLY
    return WROTE + how + READ


def verdict_line(item: Mapping[str, Any]) -> str | None:
    """ "Correct. It passes all 8 tests."; None for an evaluation from before there was one."""
    verdict = item.get("verdict") or {}
    label = VERDICT_LABELS.get(str(verdict.get("result")))
    return f"{label}. {verdict.get('reason') or ''}".strip() if label else None


def reviews_by_question(data: InterviewData) -> dict[str, Mapping[str, Any]]:
    return {str(q.get("question_id")): q for q in review(data).get("questions") or []}


def coding_signals(data: InterviewData) -> dict[UUID, IntegritySignals]:
    """Each coding question's integrity signals, in one pass over the console's events."""
    final = finals(data)
    events: dict[UUID, list[Event]] = {}
    for item in data.console_events:
        events.setdefault(item.question_id, []).append(
            Event(item.kind, item.occurred_at, item.chars)
        )
    signals = {}
    for question in coding_questions(data):
        code = final.get(question.id)
        end = question.closed_at or (code.at if code else None) or datetime.now(UTC)
        signals[question.id] = integrity_signals(
            events.get(question.id, []),
            final_chars=len(code.code) if code else 0,
            closed_at=end,
        )
    return signals


def signals_for(data: InterviewData, question: InterviewQuestion) -> IntegritySignals:
    return coding_signals(data)[question.id]


def question_line(item: Mapping[str, Any]) -> str | None:
    """A coding question's line in the summary: its points and the estimated time, if any."""
    if item.get("status") == "no_code":
        return "No code was given: 0 of 100"
    if item.get("status") == "interrupted":
        return CUT_SHORT
    # Points that are missing are never shown as a zero.
    if item.get("status") != "scored" or item.get("points") is None:
        return None
    time = ((item.get("criteria") or {}).get("time_complexity") or {}).get("estimate")
    points = f"{item['points']:g} of 100"
    label = VERDICT_LABELS.get(str((item.get("verdict") or {}).get("result")))
    if label:
        points = f"{label}, {points}"
    return f"{points}, estimated {time} time" if time else points


def coding_blocks(data: InterviewData) -> list[Block]:
    """The coding evaluation's place in the interview report."""
    questions = coding_questions(data)
    if not questions:
        enabled = bool(((data.interview.policy or {}).get("coding") or {}).get("enabled"))
        return [
            b.notice(
                "Coding was enabled, but no coding question was asked."
                if enabled
                else "This interview had no coding question."
            )
        ]
    slot = review(data)
    rows: list[tuple[str, str | None]] = [
        ("Coding total", f"{slot['points']:g} of 100" if slot.get("points") is not None else None),
        ("Coding questions", str(len(questions))),
        ("Submissions", str(len(data.submissions))),
    ]
    reviewed = reviews_by_question(data)
    for question in questions:
        rows.append(
            (f"Question {question.position}", question_line(reviewed.get(str(question.id)) or {}))
        )
    content: list[Block] = [b.notice(method(data)), b.facts(rows)]
    for question in questions:
        item = reviewed.get(str(question.id)) or {}
        if item.get("status") == "scored":
            content += [
                *_verdict_blocks(question, item),
                _criteria_table(question, item),
                *_defect_blocks(question, item),
            ]
    return content


def _verdict_blocks(question: InterviewQuestion, item: Mapping[str, Any]) -> list[Block]:
    """The verdict with its reason, first."""
    line = verdict_line(item)
    return [b.text(f"Question {question.position}: {line}")] if line else []


def _test_blocks(question: InterviewQuestion, item: Mapping[str, Any]) -> list[Block]:
    """How the code did on each test, and the mended version when a slip kept it from starting."""
    tests = item.get("tests")
    if not tests:
        return []
    if tests.get("status") == "not_run":
        return [b.text(NOT_RUN_REASONS.get(str(tests.get("reason")), NOT_RUN_ELSE), muted=True)]
    blocks: list[Block] = []
    if tests.get("status") == "compile_error":
        blocks.append(b.text("The code doesn't run as the candidate wrote it."))
        if tests.get("error"):
            blocks.append(
                b.code(str(tests["error"])[:2000], language=None, caption="What the compiler said")
            )
    repair = item.get("repair") or {}
    if repair.get("code"):
        mended = repair.get("tests") or {}
        blocks += [
            b.notice(
                "The version below is not the candidate's own: the reviewer mended one small slip "
                f"to see whether the rest works. {repair.get('note') or ''}".strip(),
                warning=True,
            ),
            b.code(
                str(repair["code"])[:CODE_MAX],
                language=item.get("language"),
                caption=f"Question {question.position}, mended by the reviewer",
            ),
        ]
        blocks += _case_table(f"Tests on the mended code of question {question.position}", mended)
    return blocks + _case_table(f"Tests of question {question.position}", tests)


def _case_table(title: str, tests: Mapping[str, Any]) -> list[Block]:
    cases = tests.get("cases") or []
    if not cases:
        return []
    return [
        b.table(
            f"{title}: {tests.get('passed', 0)} of {tests.get('total', 0)} passed",
            ["Test", "Kind", "Result", "Given", "Should give", "Gave"],
            [
                [
                    c.get("name"),
                    KIND_LABELS.get(str(c.get("kind"))),
                    STATUS_LABELS.get(str(c.get("status"))),
                    c.get("args"),
                    c.get("expected") or None,
                    c.get("got") or c.get("error") or None,
                ]
                for c in cases
            ],
        )
    ]


def _approach_blocks(question: InterviewQuestion, item: Mapping[str, Any]) -> list[Block]:
    """The accepted approaches with their complexity, and which one the code follows."""
    accepted = item.get("accepted_approaches") or []
    used = item.get("approach") or {}
    blocks: list[Block] = []
    if used.get("used"):
        match = used.get("match")
        blocks.append(
            b.text(
                f"The candidate's approach: {used['used']}. "
                + (
                    f"It is the accepted approach “{match}”."
                    if match
                    else "It isn't one of the listed approaches, and it is a valid one."
                    if used.get("valid")
                    else "It isn't an approach that solves the task."
                )
                + (f" {used['note']}" if used.get("note") else "")
            )
        )
    if accepted:
        blocks.append(
            b.table(
                f"Accepted approaches for question {question.position}",
                ["Approach", "How it works", "Time", "Space", "Used here"],
                [
                    [
                        a.get("name"),
                        a.get("how"),
                        a.get("time"),
                        a.get("space"),
                        "Yes" if a.get("name") == used.get("match") else None,
                    ]
                    for a in accepted
                ],
            )
        )
    return blocks


def _criteria_table(question: InterviewQuestion, item: Mapping[str, Any]) -> Block:
    """The seven criteria with their points; they add up to the question's total."""
    criteria = item.get("criteria") or {}
    rows: list[list[str | None]] = [
        [
            label,
            f"{c.get('points') or 0:g} of {c.get('max_points') or 0:g}"
            + ("" if c.get("supported") else " *"),
            c.get("estimate"),
            str(len(c.get("evidence") or [])),
            c.get("rationale"),
        ]
        for key, label in CRITERIA_LABELS.items()
        if (c := criteria.get(key))
    ]
    rows.append(["Total", f"{item.get('points') or 0:g} of 100", None, None, None])
    return b.table(
        f"Points for question {question.position}",
        ["Criterion", "Points", "Estimate", "Evidence", "Why"],
        rows,
    )


def _defect_blocks(question: InterviewQuestion, item: Mapping[str, Any]) -> list[Block]:
    """The mistakes the review found, each with its line."""
    defects = item.get("defects") or []
    if not defects:
        return []
    blocks: list[Block] = [
        b.table(
            f"Mistakes found in the code of question {question.position}",
            ["Line", "Code", "What goes wrong", "Breaks"],
            [
                [
                    str(d.get("line")),
                    d.get("quote"),
                    d.get("problem"),
                    BREAKS_LABELS.get(str(d.get("breaks"))),
                ]
                for d in defects
            ],
        )
    ]
    if any(d.get("breaks") == "ordinary" for d in defects):
        blocks.append(
            b.text(
                "A mistake that breaks ordinary inputs caps the correctness score at 4 of 10.",
                muted=True,
            )
        )
    return blocks


def _trace_blocks(question: InterviewQuestion, item: Mapping[str, Any]) -> list[Block]:
    """The inputs the review followed through the code."""
    traces = item.get("traces") or []
    if not traces:
        return []
    return [
        b.table(
            f"Inputs followed through the code of question {question.position}",
            ["Input", "Kind", "Steps", "Should give", "Gives", "Right"],
            [
                [
                    t.get("input"),
                    "Edge case" if t.get("edge_case") else "Ordinary",
                    t.get("steps"),
                    t.get("expected"),
                    t.get("actual"),
                    "Yes" if t.get("correct") else "No",
                ]
                for t in traces
            ],
        )
    ]


def _assessment(data: InterviewData, questions: Sequence[InterviewQuestion]) -> list[Block]:
    reviewed = reviews_by_question(data)
    content: list[Block] = []
    for question in questions:
        item = reviewed.get(str(question.id))
        if item is None:
            continue
        content.append(b.text(f"Question {question.position}: {question.skill or 'coding'}"))
        if item.get("status") == "no_code":
            content.append(b.notice("No code was given, so there was nothing to review: 0 of 100."))
            continue
        if item.get("status") == "interrupted":
            content.append(b.notice(CUT_SHORT))
            continue
        criteria = item.get("criteria") or {}
        if item.get("requires"):
            content.append(b.text(f"What the task requires: {item['requires']}"))
        content += [
            *_verdict_blocks(question, item),
            *_test_blocks(question, item),
            *_approach_blocks(question, item),
            _criteria_table(question, item),
            *_defect_blocks(question, item),
            *_trace_blocks(question, item),
        ]
        quoted = [
            (
                e["quote"],
                f"{CRITERIA_LABELS[key]} · line {e['line']}"
                + (f" to {e['end_line']}" if e["end_line"] != e["line"] else ""),
            )
            for key in CRITERIA_LABELS
            for e in (criteria.get(key) or {}).get("evidence") or []
        ]
        if quoted:
            content.append(b.quotes(quoted))
        if item.get("summary"):
            content.append(b.text(str(item["summary"])))
        if item.get("edge_cases_missed"):
            content += [b.text("Edge cases the code misses"), b.bullets(item["edge_cases_missed"])]
        if item.get("unsupported"):
            content.append(
                b.text(
                    "* No verified line of code backs this score; it is capped at 5 of 10.",
                    muted=True,
                )
            )
        if "manipulation_attempt" in (item.get("flags") or []):
            content.append(
                b.notice(
                    "The code holds an instruction aimed at the reviewer; it was ignored.",
                    warning=True,
                )
            )
    return content


def coding_report(data: InterviewData, *, generated_at: datetime | None = None) -> Document:
    interview = data.interview
    tz = data.timezone
    questions = coding_questions(data)
    numbers = {q.id: q.position for q in questions}
    code_blocks = [
        b.code(
            item.code[:CODE_MAX],
            language=item.language,
            caption=(
                f"Question {numbers.get(item.question_id, '?')}, "
                f"{language_name(item.language) or 'text'}, "
                f"{SOURCE_LABELS.get(item.source, item.source)} {b.when(item.at, tz)}"
            ),
        )
        for item in finals(data).values()
        if item.question_id in numbers
    ]
    evaluated = data.evaluation is not None
    assessment = _assessment(data, questions)
    signal_blocks: list[Block] = []
    signals_by_question = coding_signals(data)
    for question in questions:
        signals = signals_by_question[question.id]
        signal_blocks += [
            b.text(f"Question {question.position}"),
            b.bullets(signals.statements),
            b.facts(
                [
                    ("Pastes", f"{signals.pastes} ({signals.pasted_chars} characters)"),
                    ("Left the code box", f"{signals.blurs} times, {signals.time_away_seconds} s"),
                    ("Typing", f"about {signals.typing_seconds} s"),
                ]
            ),
        ]
    if signal_blocks:
        signal_blocks.insert(0, b.notice(SIGNALS_NOTE))
    sections: list[Section] = [
        b.section("coding_summary", "Coding summary", coding_blocks(data)),
        b.section(
            "coding_questions",
            "Coding questions",
            [
                b.table(
                    "Coding questions asked",
                    ["#", "Skill", "Languages", "Time limit", "Question"],
                    [
                        [
                            str(q.position),
                            q.skill,
                            ", ".join(language_name(item) or item for item in q.languages) or None,
                            f"{q.time_limit_seconds // 60} min" if q.time_limit_seconds else None,
                            q.text,
                        ]
                        for q in questions
                    ],
                )
            ],
            note=None if questions else "This interview asked no coding questions.",
        ),
        b.section(
            "final_code",
            "Final code",
            code_blocks,
            note=None if code_blocks else "No code was given.",
        ),
        b.section(
            "submissions",
            "Every submission",
            [
                b.table(
                    "Submissions, oldest first",
                    ["Question", "Language", "Characters", "How", "When", "SHA-256"],
                    [
                        [
                            str(numbers.get(item.question_id, "?")),
                            language_name(item.language),
                            str(item.size),
                            SOURCE_LABELS.get(item.source, item.source),
                            b.when(item.created_at, tz),
                            item.sha256[:12],
                        ]
                        for item in data.submissions
                    ],
                )
            ],
            note=None if data.submissions else "No code was submitted.",
        ),
        b.section(
            "assessment",
            "AI review of the code",
            [b.notice(method(data)), *assessment] if assessment else [],
            note=None
            if assessment
            else (
                "The interview hasn't been evaluated yet."
                if not evaluated and questions
                else "There is no code to review."
            ),
        ),
        b.section(
            "integrity",
            "Integrity signals",
            signal_blocks,
            note=None if signal_blocks else "There was no coding question.",
        ),
    ]
    return b.document(
        "coding",
        "Coding report",
        f"IV-{interview.number:04d} · {data.candidate.name} · {data.job.title}",
        sections,
        subject={
            "interview_id": str(interview.id),
            "candidate_id": str(data.candidate.id),
            "candidate_name": data.candidate.name,
            "job_title": data.job.title,
        },
        generated_at=generated_at,
    )
