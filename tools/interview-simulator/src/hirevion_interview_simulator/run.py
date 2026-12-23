"""One simulated interview, from the briefing to the end: system check, consent, start, then the
persona answers every question aloud (and a coding question in the code area too) until the
interview completes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from hirevion_interview_simulator.client import DesktopClient, SimulatorError
from hirevion_interview_simulator.coding import code_for
from hirevion_interview_simulator.interviewer import Interviewer
from hirevion_interview_simulator.personas import Persona

MAX_TURNS = 80
THINKING_ALOUD = "I'm keeping what I've already seen, so I only go through the list once."


@dataclass
class Exchange:
    question_id: str
    question_type: str
    question: str
    answer: str
    status_code: int


@dataclass
class SimulationReport:
    persona: str
    interview_id: str
    status: str = "not_started"
    exchanges: list[Exchange] = field(default_factory=list)
    refusals: list[str] = field(default_factory=list)
    """Codes the API answered with when the persona misbehaved on purpose."""
    final_state: dict[str, Any] = field(default_factory=dict)

    @property
    def finished(self) -> bool:
        return self.status == "completed"

    @property
    def repeats(self) -> list[str]:
        """Questions asked more than once, case, spacing and the closing mark aside: the
        interviewer never repeats itself (C8-10, owner 2026-11-22). A question that stays open
        (an off-topic answer, a manipulation) is the same question, not a repeat; the final
        questions' "any other questions?" is the candidate's turn."""
        seen: dict[str, str] = {}
        repeated: list[str] = []
        for exchange in self.exchanges:
            if exchange.question_type == "final":
                continue
            key = " ".join(exchange.question.casefold().split()).rstrip("?.! ")
            if key in seen and seen[key] != exchange.question_id:
                repeated.append(exchange.question)
            seen.setdefault(key, exchange.question_id)
        return repeated


async def simulate(
    client: DesktopClient,
    interview_id: str,
    candidate: Persona,
    interviewer: Interviewer,
    *,
    max_turns: int = MAX_TURNS,
    after_start: Callable[[DesktopClient, str], Awaitable[None]] | None = None,
    ends_after: int | None = None,
    coding: bool = False,
) -> SimulationReport:
    """`interviewer` asks and listens, as the voice agent does. `after_start` runs once the
    interview is in progress: the desktop's other traffic (the proctoring telemetry and the
    recording segments) goes there.

    An interview lasts as long as its clock says, and this candidate answers in milliseconds: on a
    real clock they'd be asked questions until `max_turns`. `ends_after` answers (and the `coding`
    question, when there is one), they are done, and the interview ends as the desktop ends it."""
    report = SimulationReport(candidate.name, interview_id)
    briefing = await client.briefing(interview_id)
    check = await client.system_check(interview_id, briefing["mandatory_checks"])
    consent = await client.consent(interview_id, briefing["notice"])
    await client.start(interview_id, check["id"], consent["id"])
    await interviewer.begin()
    state = await client.state(interview_id)
    if after_start is not None:
        await after_start(client, interview_id)
    submitted: str | None = None
    for _ in range(max_turns):
        if state["status"] != "in_progress":
            break
        answered = len(report.exchanges)
        if ends_after is not None and answered >= ends_after and (submitted or not coding):
            await client.complete(interview_id)
            state = await client.state(interview_id)
            break
        question = state.get("question")
        if question is None:
            raise RuntimeError(f"no open question in state {state}")
        status = 200
        if question.get("workspace") == "code":
            # The coding console (SP-16): save, report the console's events, submit.
            typed = code_for(candidate.name)
            await client.workspace(interview_id, question["id"], typed.code, typed.language)
            sent = await client.coding_telemetry(interview_id, question["id"], typed.events)
            if sent.status_code >= 400:
                raise SimulatorError(sent)
            text = typed.code
            await interviewer.hears(THINKING_ALOUD)
            response = await client.submit_code(
                interview_id, question["id"], typed.language, typed.code
            )
            status = response.status_code
            if status >= 400:
                raise SimulatorError(response)
            submitted = question["id"]
        else:
            if candidate.name == "cheating" and submitted is not None and not report.refusals:
                # More code for a question that's no longer open is refused.
                stale = await client.submit_code(interview_id, submitted, "python", "late = True")
                report.refusals.append(f"{stale.status_code} {stale.json().get('code')}")
            text = candidate.answer(question)
            if text:
                await interviewer.hears(text)
            else:
                await interviewer.hears_nothing()
        report.exchanges.append(
            Exchange(question["id"], question["type"], question["text"], text, status)
        )
        state = await client.state(interview_id)
    report.status = state["status"]
    report.final_state = state
    return report
