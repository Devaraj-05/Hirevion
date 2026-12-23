"""The resume parse (PRD §14; v2 since C8-36, ADR-0094): one structured AI call over the masked
text, then every item checked against the text, with its page and section kept as evidence.
Items whose quote isn't in the resume are dropped, counted and named in `warnings`; an email or
phone must also be one the text contains.

v2 reads what each job involved (its duties, achievements and technologies, and whether it was
an internship) and each project's context and technologies. A technology counts only when the
job's or project's own verified lines name it, as a whole word ("Java" isn't named by
"JavaScript"). Each single field is `found`, `not_found` or `ambiguous` (`field_status`), the
other values the resume gives for it kept in `alternatives`.

A resume in another language is read with a prompt of its own (ADR-0136): the values are English,
and each quote is checked in the resume's own words before its translation is used. What is kept
then has the English in `quote`, so every rule that reads a quote reads English for everybody, and
the resume's own words beside it in `original`."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import reduce
from importlib.resources import files
from operator import or_
from types import UnionType
from typing import Any, Literal, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel, Field, create_model

from hirevion_core.ai.types import AiContext, ChatMessage, LLMService
from hirevion_core.documents import pii
from hirevion_core.documents.languages import ENGLISH, detect_language, foreign
from hirevion_core.documents.prompt_text import fence
from hirevion_core.documents.quotes import fold, tied, verified
from hirevion_core.documents.sections import Section, detect
from hirevion_core.documents.trimmed import Trimmed
from hirevion_core.jobs.synonyms import related_terms

PROMPT_VERSION = "resume-parse-v2"
PURPOSE = "resume.parse"
MAX_CHARACTERS = 40_000
TRANSLATED_PROMPT_VERSION = "resume-parse-translated-v1"


def _prompt(version: str) -> str:
    folder = files("hirevion_core.documents") / "prompts"
    return (folder / f"{version}.md").read_text(encoding="utf-8")


_PROMPT, _TRANSLATED_PROMPT = _prompt(PROMPT_VERSION), _prompt(TRANSLATED_PROMPT_VERSION)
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


# The same answers for a resume in another language


def _translated(model: type[BaseModel], made: dict[type[BaseModel], type[BaseModel]]) -> Any:
    """`model`, with an English translation beside every quote in it. The English resume's answer
    stays as it is: it needn't say "translation: null" a hundred times."""
    if model in made:
        return made[model]

    def swapped(annotation: Any) -> Any:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return _translated(annotation, made)
        origin, given = get_origin(annotation), get_args(annotation)
        if origin is list:
            return list[swapped(given[0])]  # type: ignore[misc]
        if origin is UnionType:
            return reduce(or_, (swapped(one) for one in given))
        return annotation

    fields: dict[str, Any] = {
        name: (swapped(field.annotation), field) for name, field in model.model_fields.items()
    }
    if issubclass(model, Quoted):
        fields["translation"] = (str | None, Field(None, max_length=_TEXT))
    if "technologies_quote" in fields:
        fields["technologies_translation"] = (str | None, Field(None, max_length=_TEXT))
    made[model] = create_model(f"Translated{model.__name__}", __base__=model, **fields)
    return made[model]


_made: dict[type[BaseModel], type[BaseModel]] = {}


class TranslatedExtraction(_translated(ResumeExtraction, _made)):  # type: ignore[misc]
    statements: list[_translated(Quoted, _made)] = Field(  # type: ignore[valid-type]
        default_factory=list, max_length=15
    )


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
    "statements": (),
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
_TRANSLATIONS = ("translation", "technologies_translation")
# What names an item in a warning.
_LABELS = {**TIED_FIELDS, "responsibilities": ("text",), "achievements": ("text",)}


def parser_of(profile: Mapping[str, Any]) -> str:
    """Which prompt a stored profile was read with."""
    language = profile.get("language")
    if isinstance(language, Mapping) and language.get("code") != ENGLISH:
        return TRANSLATED_PROMPT_VERSION
    return PROMPT_VERSION if "field_status" in profile else "resume-parse-v1"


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


_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
SMALL_NUMBER = 12
"""Up to here a language may write a number as a word ("three years")."""


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[.,]", "", found) for found in _NUMBER.findall(fold(text))}


def numbers_agree(original: str, translation: str) -> bool:
    """Whether every number of the translation is in the resume's own words. Small ones may have
    been words there. A translation that turned 2 lakh into 200,000 is flagged: a person checks."""
    there = _numbers(original)
    return all(
        found in there or (found.isdigit() and int(found) <= SMALL_NUMBER)
        for found in _numbers(translation)
    )


class _Reading:
    """How an item's quote is checked and kept, in either language."""

    def __init__(
        self, evidence: _Evidence, translated: bool, warn: Callable[[str, str, str], None]
    ) -> None:
        self.evidence, self.translated, self.warn = evidence, translated, warn

    def supported(self, item: Any, values: Sequence[str] = ()) -> bool:
        """The quote is in the resume, and is about the values it supports. Whether it is about
        them is read in the translation: "पाइथन" and "Python" share no letter. One the AI left
        untranslated can't be tied to anything; it stays, and `kept` marks it."""
        translation = getattr(item, "translation", None)
        if not translation:
            return self.evidence.found(item.quote, values) or (
                self.translated and foreign(item.quote) and self.evidence.found(item.quote)
            )
        return self.evidence.found(item.quote) and tied(f"{translation} {item.quote}", values)

    def kept(self, item: Any, field: str, *, exclude: Collection[str] = ()) -> dict[str, Any]:
        out: dict[str, Any] = item.model_dump(exclude={*exclude, *_TRANSLATIONS})
        out |= self.evidence.locate(item.quote)
        self._english(out, "quote", "original", getattr(item, "translation", None), field)
        if out.get("technologies_quote"):
            self._english(
                out,
                "technologies_quote",
                "technologies_original",
                getattr(item, "technologies_translation", None),
                field,
            )
        return out

    def _english(
        self, out: dict[str, Any], quote: str, original: str, translation: str | None, field: str
    ) -> None:
        if not translation or fold(translation) == fold(out[quote]):
            if self.translated and foreign(out[quote]):
                out["translation_unsure"] = True
                self.warn(field, "not-translated", out[quote][:120])
            return
        if not numbers_agree(out[quote], translation):
            out["translation_unsure"] = True
            self.warn(field, "translation-numbers-differ", translation[:120])
        out[original], out[quote] = out[quote], translation


def _label(field: str, entry: Any) -> str:
    """What names an item in a warning: its name, title, text and so on."""
    for key in _LABELS.get(field, ()):
        value = getattr(entry, key, None)
        if value:
            return str(value)[:120]
    return field


def _lines(item: Mapping[str, Any], *keys: str) -> list[str]:
    return [str(item[key]) for key in keys if item.get(key)]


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
    language = detect_language(sample)
    english = language is None or language.code == ENGLISH
    opening = "<resume>" if language is None or english else f'<resume language="{language.name}">'
    messages: list[ChatMessage] = [
        {"role": "system", "content": _PROMPT if english else _TRANSLATED_PROMPT},
        {"role": "user", "content": f"{opening}\n{sample}\n</resume>"},
    ]
    context = AiContext(
        organization_id=organization_id,
        purpose=PURPOSE,
        prompt_version=PROMPT_VERSION if english else TRANSLATED_PROMPT_VERSION,
        input_refs={"document": str(document_id)},
    )
    schema: type[ResumeExtraction] = ResumeExtraction if english else TranslatedExtraction
    result = await llm.complete(context, messages, schema, tier="strong")
    raw = result.value
    evidence = _Evidence(sample, pages)
    contacts = pii.find(sample)
    dropped = 0
    warnings: list[dict[str, str]] = []
    status: dict[str, str] = {}
    alternatives: dict[str, list[str]] = {}
    profile: dict[str, Any] = {"total_experience_years": raw.total_experience_years}
    if language is not None:
        profile["language"] = {"code": language.code, "tested": language.known}

    def drop(field: str, reason: str, detail: str) -> None:
        nonlocal dropped
        dropped += 1
        warn(field, reason, detail)

    def warn(field: str, reason: str, detail: str) -> None:
        warnings.append({"field": field, "reason": reason, "detail": detail})

    reading = _Reading(evidence, not english, warn)
    for name in SINGLE_FIELDS:
        item: QuotedValue | None = getattr(raw, name)
        if item is None:
            profile[name], status[name] = None, "not_found"
        elif not reading.supported(item, [item.value]):
            profile[name], status[name] = None, "not_found"
            drop(name, "quote-not-found", name)
        elif not _contact_ok(name, item.value, contacts):
            profile[name], status[name] = None, "not_found"
            drop(name, "contact-not-in-text", name)
        else:
            profile[name] = reading.kept(item, name)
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
    for name in LIST_FIELDS if english else (*LIST_FIELDS, "statements"):
        kept = []
        for index, entry in enumerate(getattr(raw, name)):
            values = [str(getattr(entry, field) or "") for field in TIED_FIELDS[name]]
            if not reading.supported(entry, values):
                drop(name, "quote-not-found", _label(name, entry))
                continue
            nested = NESTED_FIELDS.get(name)
            if nested is None:
                kept.append(reading.kept(entry, name))
                continue
            listed = entry.technologies_quote
            if listed and not evidence.found(listed):
                entry = entry.model_copy(update={"technologies_quote": None})
            item_out = reading.kept(entry, name, exclude={*nested, "technologies"})
            lines = _lines(item_out, "quote", "original")
            for field in nested:
                items = []
                for sub in getattr(entry, field):
                    if reading.supported(sub, [sub.text]):
                        items.append(reading.kept(sub, f"{name}[{index}].{field}"))
                        lines += _lines(items[-1], "quote", "original")
                    else:
                        drop(f"{name}[{index}].{field}", "quote-not-found", _label(field, sub))
                item_out[field] = items
            lines += _lines(item_out, "technologies_quote", "technologies_original")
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
