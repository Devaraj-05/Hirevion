"""Personal data in resumes (ADR-0015): built-in recognisers for Indian identity numbers and
contact details, and the masking applied before text is stored or sent to an AI service.

Aadhaar numbers (12 digits, the first 2 to 9, Verhoeff-valid, or any 12 digits after the word
Aadhaar, since a scan misreads digits), virtual IDs, PANs, and passport, voter ID and bank account
numbers written after their label keep only their last four characters. Phones, emails and dates
of birth are found (for checking parsed contact details, and for SP-05's blind mode) but left in
place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from hirevion_core.documents import languages
from hirevion_core.documents.languages import INDIAN, western_digits

# The Verhoeff tables: multiplication in the dihedral group D5, the position permutation and
# the inverse.
_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)
_INV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)

# 12 digits, ungrouped or in 4-4-4 groups (split by spaces, dashes, dots, slashes or a line
# break), not inside a longer number.
_GROUP = r"[\s.\-/]{0,3}"
_AADHAAR = re.compile(rf"(?<![\dX])([2-9]\d{{3}}){_GROUP}(\d{{4}}){_GROUP}(\d{{4}})(?!\d)")
# A number right after its label is masked whether or not it passes a check, since a scan
# misreads digits and these are what the label says they are.
_AADHAAR_LABELLED = re.compile(
    rf"(?:\b(?:aadhaar|aadhar|adhaar|uidai?)\b|(?<!\w)(?:{languages.AADHAAR}))[^\n\d]{{0,25}}?"
    rf"(\d{{4}}{_GROUP}\d{{4}}{_GROUP}\d{{4}})(?!\d)",
    re.IGNORECASE,
)
_LABELLED = {
    "vid": re.compile(
        rf"\b(?:virtual\s+id|vid)\b[^\n\d]{{0,10}}?"
        rf"(\d{{4}}{_GROUP}\d{{4}}{_GROUP}\d{{4}}{_GROUP}\d{{4}})(?!\d)",
        re.IGNORECASE,
    ),
    "passport": re.compile(
        r"\bpassport(?:\s+(?:no|number))?\.?[:\s#-]*([A-Z]\d{7})\b", re.IGNORECASE
    ),
    "voter_id": re.compile(
        r"\b(?:voter\s*id|epic)(?:\s+(?:no|number))?\.?[:\s#-]*([A-Z]{3}\d{7})\b",
        re.IGNORECASE,
    ),
    "bank_account": re.compile(
        r"\b(?:bank\s+)?(?:account|a/c)(?:\s+(?:no|number))?\.?[:\s#-]*(\d{9,18})\b",
        re.IGNORECASE,
    ),
}
# Holder types in the fourth letter: P(erson), C(ompany), H(UF), F(irm), A(OP), T(rust),
# B(OI), L(ocal authority), J(uridical person), G(overnment).
_PAN = re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z][0-9]{4}[A-Z]\b", re.IGNORECASE)
_MASKED_KINDS = frozenset({"aadhaar", "pan", *_LABELLED})
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# A number after a word for "phone" is one, however the country writes it ("06 12 34 56 78").
_PHONE_LABELLED = re.compile(
    rf"(?<!\w)(?:{languages.PHONE})(?!\w)[^\n\d+(]{{0,12}}"
    r"(\+?\(?\d(?:[\s().\-/]{0,2}\d){7,14})(?!\d)",
    re.IGNORECASE,
)
_PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+?91)[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)"  # Indian mobiles
    r"|(?<![\w+])\+(?!91)\d{1,3}[\s-]?\d(?:[\s-]?\d){6,11}(?!\d)"  # other E.164 numbers
)
_MONTHS = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATE = (
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS}\s*,?\s*\d{{4}}"
    rf"|{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s*\d{{4}}"
)
_WORD = rf"[^\W\d_{INDIAN}]+\.?|[{INDIAN}]+"
_DOB = re.compile(
    rf"\b(?:D\.?O\.?B\.?|Date\s+of\s+Birth|Born(?:\s+on)?)\b[^\n\d]{{0,30}}?({_DATE})"
    # In another language the month is a word this needn't know: it stands in a date after "born".
    rf"|(?<!\w)(?:{languages.BORN})[^\n\d]{{0,30}}?"
    rf"({_DATE}|\d{{4}}-\d{{2}}-\d{{2}}"
    rf"|\d{{1,2}}\.?(?:er)?\s+(?:de\s+)?(?:{_WORD})\s*,?\s*(?:de\s+)?\d{{4}})",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PiiMatch:
    kind: str
    start: int
    end: int
    value: str


@dataclass(frozen=True, slots=True)
class Masked:
    text: str
    counts: dict[str, int] = field(default_factory=dict)


def verhoeff_check_digit(digits: str) -> int:
    check = 0
    for index, digit in enumerate(reversed(digits)):
        check = _D[check][_P[(index + 1) % 8][int(digit)]]
    return _INV[check]


def verhoeff_valid(digits: str) -> bool:
    check = 0
    for index, digit in enumerate(reversed(digits)):
        check = _D[check][_P[index % 8][int(digit)]]
    return check == 0


def normalise_phone(value: str) -> str | None:
    """The digits of a phone number, with India's 91 or 0 prefix dropped from a mobile."""
    digits = re.sub(r"\D", "", western_digits(value))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) >= 7 else None


def find(text: str) -> list[PiiMatch]:
    """Every recognised item, in text order. The digits of every script count."""
    text = western_digits(text)
    found: list[PiiMatch] = [
        PiiMatch("aadhaar", m.start(1), m.end(1), m.group(1))
        for m in _AADHAAR_LABELLED.finditer(text)
    ]
    for kind, pattern in _LABELLED.items():
        found += [PiiMatch(kind, m.start(1), m.end(1), m.group(1)) for m in pattern.finditer(text)]
    for match in _AADHAAR.finditer(text):
        overlaps = any(m.start < match.end() and match.start() < m.end for m in found)
        if not overlaps and verhoeff_valid("".join(match.groups())):
            found.append(PiiMatch("aadhaar", match.start(), match.end(), match.group()))
    found += [PiiMatch("pan", m.start(), m.end(), m.group()) for m in _PAN.finditer(text)]
    found += [PiiMatch("email", m.start(), m.end(), m.group()) for m in _EMAIL.finditer(text)]
    taken = [(m.start, m.end) for m in found if m.kind in _MASKED_KINDS]
    for pattern, group in ((_PHONE, 0), (_PHONE_LABELLED, 1)):
        for match in pattern.finditer(text):
            first, last = match.span(group)
            if not any(start < last and first < end for start, end in taken):
                found.append(PiiMatch("phone", first, last, match.group(group).strip()))
                taken.append((first, last))
    for match in _DOB.finditer(text):
        group = 1 if match.group(1) else 2
        found.append(PiiMatch("dob", match.start(group), match.end(group), match.group(group)))
    return sorted(found, key=lambda m: m.start)


def _masked(match: PiiMatch) -> str:
    characters = re.sub(r"[^0-9A-Za-z]", "", match.value)
    kept = characters[-4:]
    if match.kind == "aadhaar":
        return f"XXXX XXXX {kept}"
    if match.kind == "vid":
        return f"XXXX XXXX XXXX {kept}"
    if match.kind == "pan":
        return f"XXXXXX{kept}"
    return "X" * max(len(characters) - 4, 4) + kept


def mask(text: str) -> Masked:
    """`text` with identity numbers masked to their last four characters, and a count of each
    kind found."""
    counts: dict[str, int] = {}
    pieces: list[str] = []
    position = 0
    for match in find(text):
        counts[match.kind] = counts.get(match.kind, 0) + 1
        if match.kind not in _MASKED_KINDS or match.start < position:
            continue
        pieces += [text[position : match.start], _masked(match)]
        position = match.end
    pieces.append(text[position:])
    return Masked("".join(pieces), counts)
