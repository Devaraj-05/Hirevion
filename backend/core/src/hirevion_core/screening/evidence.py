"""The constrained evidence evaluation (C8-38, ADR-0096): one LLM call per application judging what
rules can't (responsibilities, projects, domain, seniority, and the skills not settled by the
evidence index), each from the resume passages retrieval proposed for it.

The reply is held to what it cites:

- a passage it names must be one it was sent, and each quote must be inside that passage;
  anything else is dropped and recorded as a warning;
- a `match` or `partial` with no checked evidence is `unknown`, for a person to review;
- quotes given with `unknown` contradict it, and that is flagged for review (quotes with
  `no_match` are allowed: they show what the resume does instead);
- a skill `match` whose quotes don't name the skill (or an alternative the job accepts) is only
  `partial`: inferred, not shown;
- the evidence level comes from the passages cited, never from the model;
- reasoning that speaks of who someone is rather than their work is dropped (PRD §3.2(1)).

The AI never sets a score: scoring (C8-39) reads these verdicts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.candidates.intelligence import LEVELS
from hirevion_core.documents.prompt_text import fence
from hirevion_core.documents.quotes import verified
from hirevion_core.documents.resume import mentions
from hirevion_core.documents.trimmed import Trimmed
from hirevion_core.screening.protected import about_the_person

PROMPT_VERSION = "screening-evidence-v1"
PURPOSE = "screening.evidence"
STATUSES = ("match", "partial", "no_match", "unknown")
REASONING_MAX = 200
_PROMPT = (files("hirevion_core.screening") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)


class Cited(Trimmed):
    passage: str = Field(max_length=8)
    quote: str = Field(max_length=300)


class Verdict(Trimmed):
    criterion: str = Field(max_length=8)
    status: Literal["match", "partial", "no_match", "unknown"]
    evidence: list[Cited] = Field(max_length=3)
    reasoning: str = Field(max_length=REASONING_MAX)
    confidence: Literal["high", "medium", "low"]


class EvidenceReply(Trimmed):
    verdicts: list[Verdict] = Field(max_length=60)


@dataclass(frozen=True, slots=True)
class Criterion:
    """What the LLM judges: `id` ("C1"), its kind, what it says, the passages proposed for it,
    and for a skill the names a match must show."""

    id: str
    kind: str
    text: str
    passages: tuple[str, ...]
    names: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class SentPassage:
    """A resume passage as sent: `id` ("P1"), its kind and place, the evidence level it carries
    (a job's: professional or internship; a project's; a summary's: mentioned), and its text as
    the LLM read it (blinded when the job is)."""

    id: str
    kind: str
    ordinal: int
    level: str
    text: str


@dataclass(frozen=True, slots=True)
class Evaluation:
    verdicts: dict[str, dict[str, Any]]
    """By criterion id: status, level, checked evidence, reasoning, confidence, review, flags."""
    warnings: list[dict[str, str]]
    model: str


def _unjudged(flag: str) -> dict[str, Any]:
    return {
        "status": "unknown",
        "level": None,
        "evidence": [],
        "reasoning": "",
        "confidence": None,
        "review": False,
        "flags": [flag],
    }


def _one_line(text: str) -> str:
    return fence(" ".join(text.split()).replace("|", "/"))


def _message(criteria: Sequence[Criterion], passages: Sequence[SentPassage]) -> str:
    sent = {passage.id for passage in passages}
    lines = ["<criteria>"]
    for criterion in criteria:
        offered = [identifier for identifier in criterion.passages if identifier in sent]
        lines.append(
            f"{criterion.id} | {criterion.kind} | {_one_line(criterion.text)} | "
            f"passages: {', '.join(offered) or 'none'}"
        )
    lines += ["</criteria>", "", "<passages>"]
    for passage in passages:
        lines += [f'<passage id="{passage.id}" kind="{passage.kind}">', fence(passage.text)]
        lines.append("</passage>")
    lines.append("</passages>")
    return "\n".join(lines)


async def evaluate(
    llm: LLMService,
    organization_id: UUID,
    criteria: Sequence[Criterion],
    passages: Sequence[SentPassage],
    *,
    application_id: UUID,
) -> Evaluation:
    """One call judging every criterion; no call when there is nothing to judge or nothing to
    judge it from."""
    if not criteria:
        return Evaluation({}, [], "none")
    if not passages:
        return Evaluation({c.id: _unjudged("no-passages") for c in criteria}, [], "none")
    messages: list[ChatMessage] = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": _message(criteria, passages)},
    ]
    context = AiContext(
        organization_id=organization_id,
        purpose=PURPOSE,
        prompt_version=PROMPT_VERSION,
        input_refs={"application": str(application_id)},
    )
    result = await llm.complete(context, messages, EvidenceReply, tier="strong")
    sent = {passage.id: passage for passage in passages}
    by_id = {criterion.id: criterion for criterion in criteria}
    verdicts: dict[str, dict[str, Any]] = {}
    warnings: list[dict[str, str]] = []
    for answer in result.value.verdicts:
        criterion = by_id.get(answer.criterion)
        if criterion is None:
            warnings.append({"criterion": answer.criterion, "reason": "unknown-criterion"})
            continue
        if criterion.id in verdicts:
            warnings.append({"criterion": criterion.id, "reason": "repeated"})
            continue
        cited: list[dict[str, Any]] = []
        for item in answer.evidence:
            passage = sent.get(item.passage)
            if passage is None:
                warnings.append(
                    {
                        "criterion": criterion.id,
                        "passage": item.passage,
                        "reason": "unknown-passage",
                    }
                )
            elif not verified(item.quote, passage.text):
                warnings.append(
                    {
                        "criterion": criterion.id,
                        "passage": item.passage,
                        "reason": "quote-not-in-passage",
                    }
                )
            else:
                cited.append(
                    {
                        "passage": passage.id,
                        "kind": passage.kind,
                        "ordinal": passage.ordinal,
                        "level": passage.level,
                        "quote": " ".join(item.quote.split()),
                    }
                )
        status, flags, review = answer.status, [], False
        if status in ("match", "partial") and not cited:
            status, review = "unknown", True
            flags.append("unsupported")
        elif status == "unknown" and cited:
            flags.append("contradiction")
            review = True
        if (
            criterion.kind == "skill"
            and status == "match"
            and not any(mentions([c["quote"]], name) for c in cited for name in criterion.names)
        ):
            status = "partial"
            flags.append("inferred")
        reasoning = " ".join(answer.reasoning.split())[:REASONING_MAX]
        if about_the_person(reasoning):
            reasoning = ""
            warnings.append({"criterion": criterion.id, "reason": "reasoning-dropped"})
        shown = [c["level"] for c in cited if c["level"] in LEVELS]
        verdicts[criterion.id] = {
            "status": status,
            "level": min(shown, key=LEVELS.index)
            if shown and status in ("match", "partial")
            else None,
            "evidence": cited,
            "reasoning": reasoning,
            "confidence": answer.confidence,
            "review": review,
            "flags": flags,
        }
    for criterion in criteria:
        verdicts.setdefault(criterion.id, _unjudged("not-judged"))
    return Evaluation(verdicts, warnings, result.model)
