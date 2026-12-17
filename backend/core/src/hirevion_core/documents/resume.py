"""The resume parse (PRD §14; v2 since C8-36, ADR-0094): one structured AI call over the masked
text, then every item checked against the text, with its page and section kept as evidence.
Items whose quote isn't in the resume are dropped, counted and named in `warnings`; an email or
phone must also be one the text contains.

v2 reads what each job involved (its duties, achievements and technologies, and whether it was
an internship) and each project's context and technologies. A technology counts only when the
job's or project's own verified lines name it, as a whole word ("Java" isn't named by
"JavaScript"). Each single field is `found`, `not_found` or `ambiguous` (`field_status`), the
other values the resume gives for it kept in `alternatives`."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.documents import pii
from hirevion_core.documents.prompt_text import fence
from hirevion_core.documents.quotes import fold, verified
from hirevion_core.documents.sections import Section, detect
from hirevion_core.documents.trimmed import Trimmed
from hirevion_core.jobs.synonyms import related_terms

PROMPT_VERSION = "resume-parse-v2"
PURPOSE = "resume.parse"
MAX_CHARACTERS = 40_000
_PROMPT = (files("hirevion_core.documents") / "prompts" / f"{PROMPT_VERSION}.md").read_text(
    encoding="utf-8"
)
_TEXT = 500
_YEARS = Field(None, ge=0, le=60)


class Quoted(Trimmed):
    quote: str = Field(max_length=_TEXT)


class QuotedValue(Quoted):
    value: str = Field(max_length=2000)
    alternatives: list[str] = Field(default_factory=list, max_length=3)


class SkillItem(Quoted):
    name: str = Field(max_length=100)
    years: float | None = _YEARS


class TextItem(Quoted):
    text: str = Field(max_length=_TEXT)


EmploymentType = Literal["full_time", "part_time", "contract", "internship", "freelance"]


class Position(Quoted):
    company: str | None = Field(None, max_length=200)
    title: str | None = Field(None, max_length=200)
    start: str | None = Field(None, max_length=20)
    end: str | None = Field(None, max_length=20)
    current: bool = False
    employment_type: EmploymentType | None = None
    location: str | None = Field(None, max_length=200)
    responsibilities: list[TextItem] = Field(default_factory=list, max_length=15)
    achievements: list[TextItem] = Field(default_factory=list, max_length=10)
    technologies: list[str] = Field(default_factory=list, max_length=30)
    technologies_quote: str | None = Field(None, max_length=_TEXT)


class Education(Quoted):
    institution: str | None = Field(None, max_length=200)
    degree: str | None = Field(None, max_length=200)
    field: str | None = Field(None, max_length=200)
    start: str | None = Field(None, max_length=20)
    end: str | None = Field(None, max_length=20)
    level: Literal["secondary", "diploma", "bachelor", "master", "doctorate"] | None = None
    status: Literal["completed", "ongoing"] | None = None


class Certification(Quoted):
    name: str = Field(max_length=200)
    issuer: str | None = Field(None, max_length=200)
    year: str | None = Field(None, max_length=20)


class Project(Quoted):
    name: str = Field(max_length=200)
    description: str | None = Field(None, max_length=_TEXT)
    context: Literal["professional", "academic", "personal"] | None = None
    role: str | None = Field(None, max_length=200)
    start: str | None = Field(None, max_length=20)
    end: str | None = Field(None, max_length=20)
    technologies: list[str] = Field(default_factory=list, max_length=30)
    technologies_quote: str | None = Field(None, max_length=_TEXT)


class Language(Quoted):
    name: str = Field(max_length=100)


class Link(Quoted):
    url: str = Field(max_length=500)


class ResumeExtraction(Trimmed):
    name: QuotedValue | None = None
    email: QuotedValue | None = None
    phone: QuotedValue | None = None
    location: QuotedValue | None = None
    summary: QuotedValue | None = None
    skills: list[SkillItem] = Field(default_factory=list, max_length=150)
    total_experience_years: float | None = _YEARS
    positions: list[Position] = Field(default_factory=list, max_length=40)
    education: list[Education] = Field(default_factory=list, max_length=20)
    certifications: list[Certification] = Field(default_factory=list, max_length=40)
    projects: list[Project] = Field(default_factory=list, max_length=40)
    achievements: list[TextItem] = Field(default_factory=list, max_length=40)
    languages: list[Language] = Field(default_factory=list, max_length=20)
    links: list[Link] = Field(default_factory=list, max_length=20)


SINGLE_FIELDS = ("name", "email", "phone", "location", "summary")
# What each kind of item says about itself: its quote has to be about at least one of these.
TIED_FIELDS: dict[str, tuple[str, ...]] = {
    "skills": ("name",),
    "positions": ("title", "company"),
    "education": ("institution", "degree", "field"),
    "certifications": ("name", "issuer"),
    "projects": ("name",),
    "achievements": ("text",),
    "languages": ("name",),
    "links": ("url",),
}
LIST_FIELDS = (
    "skills",
    "positions",
    "education",
    "certifications",
    "projects",
    "achievements",
    "languages",
    "links",
)


# A job's or a project's lists, each item checked like the top-level ones.
NESTED_FIELDS: dict[str, tuple[str, ...]] = {
    "positions": ("responsibilities", "achievements"),
    "projects": (),
}
# What names an item in a warning.
_LABELS = {**TIED_FIELDS, "responsibilities": ("text",), "achievements": ("text",)}


@dataclass(frozen=True, slots=True)
class ResumeResult:
    profile: dict[str, Any]
    """The verified extraction; every item carries its `quote`, `page` and `section`, and the
    profile its `field_status`, `alternatives` and `warnings` (v2)."""
    dropped: int
    model: str


class _Evidence:
    """Finds where in the resume a quote comes from."""

    def __init__(self, text: str, page_texts: Sequence[str]) -> None:
        self.text = text
        self.folded = fold(text)
        self.pages = [fold(page) for page in page_texts]
        self.sections: list[Section] = detect(text)

    def found(self, quote: str, values: Sequence[str] = ()) -> bool:
        return verified(quote, self.text, folded_text=self.folded, values=values)

    def locate(self, quote: str) -> dict[str, Any]:
        needle = fold(quote)
        page = next(
            (number for number, page in enumerate(self.pages, start=1) if needle in page), None
        )
        pattern = r"\s+".join(re.escape(word) for word in quote.split())
        match = re.search(pattern, self.text, re.IGNORECASE) if pattern else None
        section = (
            next(
                (s.name for s in self.sections if s.start <= match.start() < s.end),
                None,
            )
            if match
            else None
        )
        return {"page": page, "section": section}


def _label(field: str, entry: Any) -> str:
    """What names an item in a warning: its name, title, text and so on."""
    for key in _LABELS.get(field, ()):
        value = getattr(entry, key, None)
        if value:
            return str(value)[:120]
    return field


def mentions(texts: Sequence[str], name: str) -> bool:
    """Whether any text names the skill `name` (or another of its spellings) as a whole word."""
    spellings = {fold(spelling) for spelling in (name, *related_terms(name)) if spelling.strip()}
    for text in texts:
        folded = fold(text)
        for spelling in spellings:
            if re.search(rf"(?<![\w+#]){re.escape(spelling)}(?![\w+#])", folded):
                return True
    return False


def _contact_ok(field: str, value: str, found: list[pii.PiiMatch]) -> bool:
    if field == "email":
        return any(m.kind == "email" and m.value.lower() == value.lower() for m in found)
    if field == "phone":
        wanted = pii.normalise_phone(value)
        return wanted is not None and any(
            m.kind == "phone" and pii.normalise_phone(m.value) == wanted for m in found
        )
    return True


async def parse_resume(
    llm: LLMService,
    organization_id: UUID,
    text: str,
    page_texts: Sequence[str],
    *,
    document_id: UUID,
) -> ResumeResult:
    """`text` is the resume's visible, normalised text (masked here, again, to be sure)."""
    sample = fence(pii.mask(text).text[:MAX_CHARACTERS])
    pages = [fence(pii.mask(page).text) for page in page_texts]
    messages: list[ChatMessage] = [
        {"role": "system", "content": _PROMPT},
        {"role": "user", "content": f"<resume>\n{sample}\n</resume>"},
    ]
    context = AiContext(
        organization_id=organization_id,
        purpose=PURPOSE,
        prompt_version=PROMPT_VERSION,
        input_refs={"document": str(document_id)},
    )
    result = await llm.complete(context, messages, ResumeExtraction, tier="strong")
    raw = result.value
    evidence = _Evidence(sample, pages)
    contacts = pii.find(sample)
    dropped = 0
    warnings: list[dict[str, str]] = []
    status: dict[str, str] = {}
    alternatives: dict[str, list[str]] = {}
    profile: dict[str, Any] = {"total_experience_years": raw.total_experience_years}

    def drop(field: str, reason: str, detail: str) -> None:
        nonlocal dropped
        dropped += 1
        warnings.append({"field": field, "reason": reason, "detail": detail})

    for name in SINGLE_FIELDS:
        item: QuotedValue | None = getattr(raw, name)
        if item is None:
            profile[name], status[name] = None, "not_found"
        elif not evidence.found(item.quote, [item.value]):
            profile[name], status[name] = None, "not_found"
            drop(name, "quote-not-found", name)
        elif not _contact_ok(name, item.value, contacts):
            profile[name], status[name] = None, "not_found"
            drop(name, "contact-not-in-text", name)
        else:
            profile[name] = {**item.model_dump(), **evidence.locate(item.quote)}
            others = [
                other.strip()
                for other in item.alternatives
                if other.strip()
                and fold(other) != fold(item.value)
                and fold(other) in evidence.folded
            ]
            status[name] = "ambiguous" if others else "found"
            if others:
                alternatives[name] = others
    for name in LIST_FIELDS:
        kept = []
        for index, entry in enumerate(getattr(raw, name)):
            values = [str(getattr(entry, field) or "") for field in TIED_FIELDS[name]]
            if not evidence.found(entry.quote, values):
                drop(name, "quote-not-found", _label(name, entry))
                continue
            nested = NESTED_FIELDS.get(name)
            if nested is None:
                kept.append({**entry.model_dump(), **evidence.locate(entry.quote)})
                continue
            item_out = {
                **entry.model_dump(exclude={*nested, "technologies"}),
                **evidence.locate(entry.quote),
            }
            lines = [entry.quote]
            for field in nested:
                items = []
                for sub in getattr(entry, field):
                    if evidence.found(sub.quote, [sub.text]):
                        items.append({**sub.model_dump(), **evidence.locate(sub.quote)})
                        lines.append(sub.quote)
                    else:
                        drop(f"{name}[{index}].{field}", "quote-not-found", _label(field, sub))
                item_out[field] = items
            if entry.technologies_quote and evidence.found(entry.technologies_quote):
                lines.append(entry.technologies_quote)
            else:
                item_out["technologies_quote"] = None
            technologies: list[str] = []
            for technology in dict.fromkeys(t.strip() for t in entry.technologies if t.strip()):
                if mentions(lines, technology):
                    technologies.append(technology)
                else:
                    drop(f"{name}[{index}].technologies", "not-in-its-lines", technology)
            item_out["technologies"] = technologies
            kept.append(item_out)
        profile[name] = kept
    profile["field_status"] = status
    profile["alternatives"] = alternatives
    profile["warnings"] = warnings
    return ResumeResult(profile, dropped, result.model)
