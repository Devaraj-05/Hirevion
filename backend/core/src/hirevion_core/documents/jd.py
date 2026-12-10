"""The job-description extraction (PRD §12; v2 since C8-35, ADR-0093): one structured AI call for
the role's criteria, then every item checked against the text. Items whose quote isn't in the
description are dropped and counted.

The model proposes; rules decide what it can't overrule:
- an item quoted from a "nice to have / preferred" section is preferred, whatever the model said
  (a required skill quoted there moves to the preferred skills);
- a must-have is a gate (`mandatory`) only when its line says so in so many words (must,
  mandatory, required, minimum, at least, …). Not every sentence of a description is a
  requirement, and the model is never asked which are gates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal
from uuid import UUID

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.documents.prompt_text import fence
from hirevion_core.documents.quotes import fold, verified
from hirevion_core.documents.sections import Section, detect
from hirevion_core.documents.trimmed import Trimmed

PROMPT_VERSION = "jd-extract-v2"
PURPOSE = "jd.extract"
# Long enough for any real job description; more is pasted noise and cost.
MAX_CHARACTERS = 30_000
_PROMPT = (files("hirevion_core.documents") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)
# Wording that makes a must-have a gate: the description has to say it is required.
GATE_WORDS = re.compile(
    r"\b(?:must|mandatory|required|requirement|essential|minimum|min\.|at\s+least|compulsory|"
    r"needs?\s+to|only\s+(?:candidates|applicants))\b",
    re.IGNORECASE,
)

Importance = Literal["must_have", "preferred"]
Seniority = Literal[
    "intern", "junior", "mid", "senior", "lead", "principal", "manager", "executive"
]
EducationLevel = Literal["diploma", "bachelor", "master", "doctorate"]
EligibilityKind = Literal[
    "work_authorization", "location", "relocation", "language", "travel", "shift", "other"
]
EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]
_QUOTE = 500


class QuotedSkill(Trimmed):
    name: str = Field(max_length=100)
    quote: str = Field(max_length=_QUOTE)
    # Decided by the checks below, never by the model (hidden from its schema).
    mandatory: SkipJsonSchema[bool] = False


class ClassifiedSkill(QuotedSkill):
    importance: Importance = "must_have"


class Quoted(Trimmed):
    text: str = Field(max_length=_QUOTE)
    quote: str = Field(max_length=_QUOTE)


class EducationItem(Trimmed):
    level: EducationLevel | None = None
    fields: list[str] = Field(default_factory=list, max_length=10)
    importance: Importance = "must_have"
    quote: str = Field(max_length=_QUOTE)
    mandatory: SkipJsonSchema[bool] = False


class CertificationItem(Trimmed):
    name: str = Field(max_length=200)
    importance: Importance = "must_have"
    quote: str = Field(max_length=_QUOTE)
    mandatory: SkipJsonSchema[bool] = False


class EligibilityItem(Trimmed):
    kind: EligibilityKind
    statement: str = Field(max_length=300)
    importance: Importance = "must_have"
    quote: str = Field(max_length=_QUOTE)
    mandatory: SkipJsonSchema[bool] = False


class JdExtraction(Trimmed):
    title: str | None = Field(default=None, max_length=200)
    alternative_titles: list[Quoted] = Field(default_factory=list, max_length=10)
    industry: Quoted | None = None
    seniority: Seniority | None = None
    seniority_quote: str | None = Field(default=None, max_length=_QUOTE)
    employment_type: EmploymentType | None = None
    required_skills: list[QuotedSkill] = Field(default_factory=list, max_length=60)
    preferred_skills: list[QuotedSkill] = Field(default_factory=list, max_length=60)
    soft_skills: list[ClassifiedSkill] = Field(default_factory=list, max_length=30)
    experience_min: float | None = Field(default=None, ge=0, le=60)
    experience_max: float | None = Field(default=None, ge=0, le=60)
    experience_quote: str | None = Field(default=None, max_length=_QUOTE)
    experience_mandatory: SkipJsonSchema[bool] = False
    responsibilities: list[Quoted] = Field(default_factory=list, max_length=50)
    qualifications: list[Quoted] = Field(default_factory=list, max_length=50)
    domain: list[Quoted] = Field(default_factory=list, max_length=20)
    education: list[EducationItem] = Field(default_factory=list, max_length=10)
    certifications: list[CertificationItem] = Field(default_factory=list, max_length=20)
    eligibility: list[EligibilityItem] = Field(default_factory=list, max_length=20)
    location: str | None = Field(default=None, max_length=200)
    work_model: Literal["onsite", "hybrid", "remote"] | None = None


@dataclass(frozen=True, slots=True)
class JdResult:
    extraction: JdExtraction
    """Only the items whose quotes were found in the text, classified by the rules above."""
    dropped: int
    model: str
    truncated: bool = False
    """The description was longer than the AI is given, so its end wasn't read."""


class _Places:
    """Where in the description a quote sits: its section, and the whole line it's on."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.sections: list[Section] = detect(text)

    def find(self, quote: str) -> tuple[str | None, str]:
        pattern = r"\s+".join(re.escape(word) for word in quote.split())
        match = re.search(pattern, self.text, re.IGNORECASE) if pattern else None
        if match is None:
            return None, quote
        start = self.text.rfind("\n", 0, match.start()) + 1
        end = self.text.find("\n", match.end())
        line = self.text[start : end if end != -1 else len(self.text)]
        section = next((s.name for s in self.sections if s.start <= match.start() < s.end), None)
        return section, line

    def classify(self, importance: Importance, quote: str) -> tuple[Importance, bool]:
        """The item's importance and whether it's a gate, by where it sits and what its line
        says."""
        section, line = self.find(quote)
        if section == "preferred" or importance == "preferred":
            return "preferred", False
        return "must_have", bool(GATE_WORDS.search(line))


async def extract_jd(
    llm: LLMService, organization_id: UUID, text: str, *, document_id: UUID
) -> JdResult:
    sample = fence(text[:MAX_CHARACTERS])
    messages: list[ChatMessage] = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": f"<job_description>\n{sample}\n</job_description>"},
    ]
    context = AiContext(
        organization_id=organization_id,
        purpose=PURPOSE,
        prompt_version=PROMPT_VERSION,
        input_refs={"document": str(document_id)},
    )
    result = await llm.complete(context, messages, JdExtraction, tier="strong")
    folded = fold(sample)
    places = _Places(sample)
    raw = result.value
    dropped = 0

    def found(quote: str | None, values: list[str]) -> bool:
        return bool(quote) and verified(quote or "", sample, folded_text=folded, values=values)

    def keep[T: (QuotedSkill, ClassifiedSkill, Quoted, EducationItem, CertificationItem)](
        items: list[T], values: list[list[str]]
    ) -> list[T]:
        nonlocal dropped
        kept = [item for item, tie in zip(items, values, strict=True) if found(item.quote, tie)]
        dropped += len(items) - len(kept)
        return kept

    def eligible(items: list[EligibilityItem]) -> list[EligibilityItem]:
        nonlocal dropped
        kept = [item for item in items if found(item.quote, [])]
        dropped += len(items) - len(kept)
        return kept

    required = keep(raw.required_skills, [[s.name] for s in raw.required_skills])
    preferred = keep(raw.preferred_skills, [[s.name] for s in raw.preferred_skills])
    must, moved = [], []
    for skill in required:
        importance, gate = places.classify("must_have", skill.quote)
        if importance == "preferred":
            moved.append(skill.model_copy(update={"mandatory": False}))
        else:
            must.append(skill.model_copy(update={"mandatory": gate}))
    preferred = moved + [s.model_copy(update={"mandatory": False}) for s in preferred]

    def classified[T: (ClassifiedSkill, EducationItem, CertificationItem, EligibilityItem)](
        items: list[T],
    ) -> list[T]:
        out = []
        for item in items:
            importance, gate = places.classify(item.importance, item.quote)
            out.append(item.model_copy(update={"importance": importance, "mandatory": gate}))
        return out

    seniority, seniority_quote = raw.seniority, raw.seniority_quote
    if seniority is not None and not found(seniority_quote, []):
        seniority, seniority_quote = None, None
        dropped += 1
    experience_quote = raw.experience_quote if found(raw.experience_quote, []) else None
    experience_mandatory = False
    if experience_quote is not None and raw.experience_min is not None:
        _, experience_mandatory = places.classify("must_have", experience_quote)
    industry = raw.industry
    if industry is not None and not found(industry.quote, []):
        industry = None
        dropped += 1

    checked = raw.model_copy(
        update={
            "alternative_titles": keep(
                raw.alternative_titles, [[t.text] for t in raw.alternative_titles]
            ),
            "industry": industry,
            "seniority": seniority,
            "seniority_quote": seniority_quote,
            "required_skills": must,
            "preferred_skills": preferred,
            "soft_skills": classified(keep(raw.soft_skills, [[s.name] for s in raw.soft_skills])),
            "experience_quote": experience_quote,
            "experience_mandatory": experience_mandatory,
            "responsibilities": keep(
                raw.responsibilities, [[r.text] for r in raw.responsibilities]
            ),
            "qualifications": keep(raw.qualifications, [[q.text] for q in raw.qualifications]),
            "domain": keep(raw.domain, [[d.text] for d in raw.domain]),
            "education": classified(keep(raw.education, [list(e.fields) for e in raw.education])),
            "certifications": classified(
                keep(raw.certifications, [[c.name] for c in raw.certifications])
            ),
            "eligibility": classified(eligible(raw.eligibility)),
        }
    )
    return JdResult(checked, dropped, result.model, truncated=len(text) > MAX_CHARACTERS)
