"""Normalising extracted text, and finding the sections of a job description or resume by their
headings, in the languages of `languages.py` (ADR-0136)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from hirevion_core.documents import languages
from hirevion_core.documents.languages import INDIAN, JOINERS

# Invisible characters that hide or reorder text: zero-width ones, bidi overrides and isolates,
# the word joiner, the byte-order mark, and the ones that carry a message without showing: Unicode
# tag characters (a hidden ASCII alphabet), variation selectors, the soft hyphen, fillers and the
# deprecated formatting controls. Resumes use them to smuggle keywords (SP-04b flags). In the
# Indian scripts the two joiners are part of the spelling, so there they stay and don't count.
_HIDDEN = re.compile(
    rf"(?<![{INDIAN}])[{JOINERS}]|"
    "[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180e\u200b\u200e\u200f\u202a-\u202e"
    "\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff\uffa0\U000e0000-\U000e007f\U000e0100-\U000e01ef]"
)
# Control characters other than the tab, line breaks and the form feed (a page break).
_CONTROL = re.compile("[\x00-\x08\x0e-\x1f\x7f-\x9f]")

# Headings, by the section they open. Matched on a line of their own, any case, with an
# optional colon.
_HEADINGS: dict[str, tuple[str, ...]] = {
    "about": ("about us", "about the company", "about the role", "who we are", "overview"),
    "summary": ("summary", "profile", "professional summary", "objective"),
    "responsibilities": (
        "responsibilities",
        "key responsibilities",
        "what you will do",
        "what you'll do",
        "your role",
        "duties",
        "the role",
    ),
    "requirements": (
        "requirements",
        "must have",
        "must-have",
        "what you need",
        "what we're looking for",
        "what we are looking for",
        "minimum qualifications",
    ),
    "preferred": (
        "nice to have",
        "nice-to-have",
        "preferred qualifications",
        "good to have",
        "bonus points",
        "preferred",
    ),
    "qualifications": ("qualifications", "education", "educational qualifications"),
    "skills": ("skills", "technical skills", "tech stack", "technologies", "key skills"),
    "experience": (
        "experience",
        "work experience",
        "employment history",
        "professional experience",
    ),
    "projects": ("projects", "academic projects", "personal projects", "key projects"),
    "internships": ("internships", "internship", "internship experience"),
    "certifications": ("certifications", "certificates", "licenses"),
    "benefits": ("benefits", "perks", "what we offer", "why join us", "compensation"),
    "location": ("location", "work location", "work model"),
    "personal": (
        "personal details",
        "personal information",
        "personal profile",
        "personal data",
        "personal particulars",
    ),
    "languages": ("languages", "languages known"),
}
_HEADING_LINE = re.compile(r"^[ \t#*•\-]*([^\W\d_][^\n:]{1,48}?)[ \t]*:?[ \t]*$", re.M)
# English last: a heading two languages share opens what it opens in English.
_LOOKUP = {
    **languages.headings(),
    **{heading: name for name, listed in _HEADINGS.items() for heading in listed},
}


@dataclass(frozen=True, slots=True)
class Section:
    name: str
    start: int
    end: int


def normalise(text: str) -> tuple[str, int]:
    """NFKC text with unified line breaks, single spaces and at most one blank line in a row,
    and how many hidden characters were removed. Control characters are dropped (PostgreSQL
    refuses a NUL in text), and a form feed, the page break, becomes a blank line."""
    hidden = len(_HIDDEN.findall(text))
    text = _CONTROL.sub("", _HIDDEN.sub("", text))
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.replace("\f", "\n\n").split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, hidden


def detect(text: str) -> list[Section]:
    """The sections whose headings the text uses, in order; each runs to the next heading."""
    found: list[tuple[str, int, int]] = []
    for match in _HEADING_LINE.finditer(text):
        name = _LOOKUP.get(languages.plain(match.group(1)))
        if name is not None:
            found.append((name, match.start(), match.end()))
    return [
        Section(name, body_start, found[index + 1][1] if index + 1 < len(found) else len(text))
        for index, (name, _, body_start) in enumerate(found)
    ]
