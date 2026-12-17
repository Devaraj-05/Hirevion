"""The eligibility engine (C8-37, ADR-0095): each of a job's requirements, and each gate skill,
checked against what a resume shows, the way a recruiter would, with the reason, the resume's own
words and the policy. Deterministic: no AI and no database.

- **Statuses.** `pass`; `fail`; `needs_review`, when the resume says something that doesn't settle
  it; `unknown`, when it says nothing. Absent information is `unknown`, or `fail` when the
  requirement's `if_absent` says so. A resume that couldn't be read is `unknown` throughout, never
  `fail`.
- **Overall.** `fail` when a gate whose `on_fail` is `not_eligible` fails: the Not eligible list,
  which a recruiter confirms. Nobody is rejected, and the stage never changes. Otherwise
  `needs_review` when any other gate isn't `pass`, otherwise `pass`. A `flag` gate never changes
  it, and a requirement that isn't a gate is shown but never counts.
- **Keys.** Each item's key comes from what it checks, so a recruiter's verification follows the
  requirement across job versions until what it checks changes. The policy isn't part of it.
- **Never inferred** from a name, a nationality or a citizenship: a right to work passes only on
  the resume's explicit statement of one."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from typing import Any

from hirevion_core.candidates.intelligence import LEVELS, parse_month
from hirevion_core.documents.resume import mentions
from hirevion_core.jobs.synonyms import related_terms
from hirevion_core.jobs.taxonomy_data import curated_relations, fold
from hirevion_core.screening import places

ELIGIBILITY_VERSION = 1
STATUSES = ("pass", "fail", "needs_review", "unknown")
OVERALL = ("pass", "needs_review", "fail")
VERIFIED = ("pass", "fail")
SKILL = "skill"
KEY_PATTERN = r"^[rs]-[0-9a-f]{16}$"


@dataclass(frozen=True, slots=True)
class Requirement:
    kind: str
    statement: str
    rule: Mapping[str, Any] = field(default_factory=dict)
    mandatory: bool = False
    on_fail: str = "not_eligible"
    if_absent: str = "review"
    quote: str | None = None


@dataclass(frozen=True, slots=True)
class Gate:
    """A skill the job won't do without: found at `min_evidence` or better, for `min_years`."""

    name: str
    skill_id: str | None = None
    min_evidence: str = "any"
    min_years: float | None = None
    alternatives: tuple[str, ...] = ()
    soft: bool = False
    """A soft skill: rarely shown on a resume, so never failed for not being there."""


@dataclass(frozen=True, slots=True)
class Criteria:
    requirements: Sequence[Requirement] = ()
    gates: Sequence[Gate] = ()
    experience_min: float | None = None
    location: str | None = None
    work_model: str | None = None
    gate_on_fail: str = "not_eligible"
    """What a failed gate skill does: the configuration's policy (scheme 2, C8-39)."""


@dataclass(frozen=True, slots=True)
class Facts:
    """What a read resume says: its parsed profile, its intelligence (C8-36) and its text."""

    profile: Mapping[str, Any]
    intelligence: Mapping[str, Any]
    text: str = ""


@dataclass(frozen=True, slots=True)
class Verification:
    """A recruiter's word on one item: `pass` or `fail`, and why."""

    status: str
    reason: str
    verified_by: str | None
    verified_at: str


@dataclass(frozen=True, slots=True)
class Outcome:
    status: str
    code: str
    reason: str
    quote: str | None = None


_UNREAD = Outcome("unknown", "unread", "The resume couldn't be read")


def assess(criteria: Criteria, facts: Facts | None) -> dict[str, Any]:
    """Every requirement, then every gate skill, checked; `facts` is None when the resume
    couldn't be read. An item that checks the same thing as an earlier one is left out."""
    items: dict[str, dict[str, Any]] = {}
    for requirement in criteria.requirements:
        key = _requirement_key(requirement, criteria)
        if key in items:
            continue
        check = _CHECKS.get(requirement.kind, _unchecked)
        found = _UNREAD if facts is None else check(requirement, criteria, facts)
        items[key] = _item(key, requirement.kind, requirement.statement, requirement, found)
    for gate in criteria.gates:
        key = _gate_key(gate)
        if key not in items:
            found = _UNREAD if facts is None else _gate(gate, facts)
            policy = _Policy(True, criteria.gate_on_fail, _GATE_POLICY.if_absent)
            items[key] = _item(key, SKILL, gate.name, policy, found)
    listed = list(items.values())
    return {"version": ELIGIBILITY_VERSION, "status": overall(listed), "items": listed}


def overall(items: Iterable[Mapping[str, Any]]) -> str:
    gates = [item for item in items if item.get("mandatory") and item.get("on_fail") != "flag"]
    if any(item["status"] == "fail" and item.get("on_fail") == "not_eligible" for item in gates):
        return "fail"
    if any(item["status"] != "pass" for item in gates):
        return "needs_review"
    return "pass"


def effective(
    stored: Mapping[str, Any] | None, verifications: Mapping[str, Verification]
) -> dict[str, Any] | None:
    """The eligibility a recruiter sees: each stored item with its verification, if any, laid
    over it (`assessed` keeps what the resume showed), and the overall worked out again. A
    verification of an item the result doesn't have changes nothing. No AI, no resume read."""
    if not stored:
        return None
    items = []
    for item in stored.get("items") or []:
        verified = verifications.get(item["key"])
        items.append(
            {
                **item,
                "assessed": item["status"],
                "status": verified.status if verified else item["status"],
                "verification": None
                if verified is None
                else {
                    "status": verified.status,
                    "reason": verified.reason,
                    "verified_by": verified.verified_by,
                    "verified_at": verified.verified_at,
                },
            }
        )
    return {**stored, "status": overall(items), "items": items}


def knockouts(eligibility: Mapping[str, Any] | None) -> list[str]:
    """The failed gates, as the v1 `knockouts` list shows them."""
    out = []
    for item in (eligibility or {}).get("items") or []:
        if item.get("mandatory") and item.get("status") == "fail":
            verified = item.get("verification")
            reason = verified["reason"] if verified else item["reason"]
            out.append(f"{item['label']}: {reason}")
    return out


# Items and keys


@dataclass(frozen=True, slots=True)
class _Policy:
    mandatory: bool
    on_fail: str
    if_absent: str


# A gate skill fails when the resume doesn't show it, and puts the candidate on the Not eligible
# list; skills have no policy of their own until scheme 2 (C8-39).
_GATE_POLICY = _Policy(True, "not_eligible", "fail")


def _item(
    key: str, kind: str, label: str, policy: Requirement | _Policy, found: Outcome
) -> dict[str, Any]:
    return {
        "key": key,
        "kind": kind,
        "label": label,
        "mandatory": policy.mandatory,
        "on_fail": policy.on_fail,
        "if_absent": policy.if_absent,
        "status": found.status,
        "code": found.code,
        "reason": found.reason,
        "quote": found.quote,
    }


def _number(value: float | None) -> float | None:
    return None if value is None else float(value)


def _digest(prefix: str, content: Mapping[str, Any]) -> str:
    text = json.dumps(content, sort_keys=True, default=str)
    return f"{prefix}-{hashlib.sha256(text.encode()).hexdigest()[:16]}"


def _requirement_key(requirement: Requirement, criteria: Criteria) -> str:
    content: dict[str, Any] = {
        "kind": requirement.kind,
        "statement": fold(requirement.statement),
        "rule": dict(requirement.rule),
    }
    if requirement.kind == "experience":
        content["minimum"] = _number(criteria.experience_min)
    if requirement.kind in ("location", "relocation"):
        content["place"] = [criteria.location, criteria.work_model]
    return _digest("r", content)


def _gate_key(gate: Gate) -> str:
    return _digest(
        "s",
        {
            "name": fold(gate.name),
            "evidence": gate.min_evidence,
            "years": _number(gate.min_years),
            "alternatives": sorted(fold(name) for name in gate.alternatives),
        },
    )


# Reading the resume


def _absent(requirement: Requirement, reason: str) -> Outcome:
    return Outcome("fail" if requirement.if_absent == "fail" else "unknown", "absent", reason)


def _unchecked(requirement: Requirement, _criteria: Criteria, _facts: Facts) -> Outcome:
    return _absent(requirement, "Nothing on the resume settles this: a recruiter checks it")


def _entries(profile: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [entry for entry in profile.get(key) or [] if isinstance(entry, Mapping)]


def _value(profile: Mapping[str, Any], key: str) -> tuple[str, str | None] | None:
    entry = profile.get(key)
    if isinstance(entry, Mapping) and str(entry.get("value") or "").strip():
        quote = entry.get("quote")
        return str(entry["value"]).strip(), str(quote) if quote else None
    if isinstance(entry, str) and entry.strip():  # a person's record keeps plain text
        return entry.strip(), None
    return None


_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\s+[|\u2022\u00b7]\s+")


def _lines(text: str) -> list[str]:
    """The resume's statements: its lines, split where a sentence ends."""
    out = []
    for line in text.splitlines():
        for part in _SENTENCE.split(line):
            cleaned = part.strip(" \t-*\u2022\u00b7\u25aa\u25cf")
            if cleaned:
                out.append(cleaned)
    return out


def _as_of(facts: Facts) -> date | None:
    try:
        return date.fromisoformat(str(facts.intelligence.get("as_of")))
    except ValueError:
        return None


def _duration(months: int) -> str:
    years, rest = divmod(max(0, int(months)), 12)
    parts = [f"{years} year{'s' if years != 1 else ''}"] if years else []
    if rest or not years:
        parts.append(f"{rest} month{'s' if rest != 1 else ''}")
    return " ".join(parts)


def _years(value: float) -> str:
    return f"{value:g} year{'s' if value != 1 else ''}"


# Experience


def _experience(requirement: Requirement, criteria: Criteria, facts: Facts) -> Outcome:
    minimum = _number(criteria.experience_min)
    if not minimum:
        return Outcome("pass", "no-minimum", "The job sets no minimum")
    need = round(minimum * 12)
    asks = f"the job asks for at least {_years(minimum)}"
    experience = facts.intelligence.get("experience") or {}
    professional = experience.get("professional") or {}
    low, high = int(professional.get("min") or 0), int(professional.get("max") or 0)
    if low >= need:
        span = _duration(low) if low == high else f"{_duration(low)} to {_duration(high)}"
        return Outcome("pass", "enough", f"{span} of professional work; {asks}")
    if high >= need:
        return Outcome(
            "needs_review",
            "uncertain",
            f"Between {_duration(low)} and {_duration(high)} of professional work, as some "
            f"dates are only years; {asks}",
        )
    undated = len(experience.get("unknown") or [])
    if undated:
        jobs = "a job" if undated == 1 else f"{undated} jobs"
        return Outcome(
            "needs_review",
            "undated",
            f"{_duration(high)} of dated professional work, and {jobs} without full dates; {asks}",
        )
    given = facts.profile.get("total_experience_years")
    stated: float | None = None
    if isinstance(given, int | float) and not isinstance(given, bool):
        stated = float(given)
    if stated is not None and stated * 12 >= need:
        return Outcome(
            "needs_review",
            "stated",
            f"The resume states {_years(stated)}, but its dated jobs show {_duration(high)}; "
            f"{asks}",
        )
    if not _entries(facts.profile, "positions"):
        if stated is None:
            return _absent(requirement, "The resume lists no work")
        return Outcome(
            "needs_review",
            "stated",
            f"The resume states {_years(stated)} but lists no jobs; {asks}",
        )
    internships = int((experience.get("internship") or {}).get("estimate") or 0)
    besides = f" (and {_duration(internships)} of internships)" if internships else ""
    return Outcome("fail", "below", f"{_duration(high)} of professional work{besides}; {asks}")


# Education

_LEVEL_RANK = {"secondary": 0, "diploma": 1, "bachelor": 2, "master": 3, "doctorate": 4}
_LEVEL_NAMES = {
    "secondary": "secondary school",
    "diploma": "a diploma",
    "bachelor": "a bachelor's degree",
    "master": "a master's degree",
    "doctorate": "a doctorate",
}
_DEGREES = tuple(
    (level, re.compile(rf"(?<![a-z])(?:{pattern})(?![a-z])"))
    for level, pattern in (
        ("doctorate", r"ph\.?\s?d|doctor(?:ate|al)?|d\.?\s?phil|ed\.?\s?d"),
        (
            "master",
            r"master'?s?|m\.?\s?tech|m\.?\s?sc|m\.?\s?e|m\.?\s?s|m\.?\s?a|mba|m\.?\s?com|mca"
            r"|m\.?\s?eng|m\.?\s?phil|pgdm|post\s?-?graduate|llm",
        ),
        (
            "bachelor",
            r"bachelor'?s?|b\.?\s?tech|b\.?\s?e|b\.?\s?sc|b\.?\s?s|b\.?\s?a|bca|bba|b\.?\s?com"
            r"|b\.?\s?eng|b\.?\s?arch|b\.?\s?pharm|llb|mbbs|undergraduate",
        ),
        ("diploma", r"diploma|associate'?s?|polytechnic"),
        (
            "secondary",
            r"high school|(?:higher )?secondary|hsc|ssc|sslc|12th|10th|class (?:xii|x|12|10)"
            r"|a[\s-]levels?|gcse",
        ),
    )
)
_FIELD_WORDS = {
    "cs": "computer science",
    "cse": "computer science and engineering",
    "it": "information technology",
    "ece": "electronics and communication engineering",
    "eee": "electrical and electronics engineering",
    "ee": "electrical engineering",
    "ise": "information science and engineering",
    "mech": "mechanical",
    "ai": "artificial intelligence",
    "ml": "machine learning",
    "ds": "data science",
}
_EQUIVALENT = re.compile(r"\bor equivalent\b|\bequivalent (?:\w+ )?experience\b", re.IGNORECASE)
_STILL = re.compile(
    r"\b(?:present|current(?:ly)?|now|ongoing|pursuing|expected|till date|to date)\b",
    re.IGNORECASE,
)


def _level(entry: Mapping[str, Any]) -> str | None:
    given = entry.get("level")
    if given in _LEVEL_RANK:
        return str(given)
    text = fold(str(entry.get("degree") or entry.get("quote") or ""))
    return next((level for level, pattern in _DEGREES if pattern.search(text)), None)


def _ongoing(entry: Mapping[str, Any], as_of: date | None) -> bool:
    if entry.get("status") in ("ongoing", "completed"):
        return entry.get("status") == "ongoing"
    end = str(entry.get("end") or "")
    if _STILL.search(end) or _STILL.search(str(entry.get("quote") or "")):
        return True
    if as_of is None or not end:
        return False
    span = parse_month(end, as_of=as_of)
    return span is not None and span.first > as_of.year * 12 + as_of.month - 1


def _field_text(text: str) -> str:
    words = re.findall(r"[a-z0-9&]+", fold(text))
    return " ".join(_FIELD_WORDS.get(word, word) for word in words)


def _in_field(entry: Mapping[str, Any], fields: Sequence[str]) -> bool:
    studied = _field_text(f"{entry.get('degree') or ''} {entry.get('field') or ''}")
    wanted = [_field_text(name) for name in fields]
    return any(name and re.search(rf"\b{re.escape(name)}\b", studied) for name in wanted)


def _degree_name(entry: Mapping[str, Any]) -> str:
    degree = str(entry.get("degree") or "").strip()
    subject = str(entry.get("field") or "").strip()
    if degree and subject and fold(subject) not in fold(degree):
        return f"{degree} in {subject}"
    return degree or subject or str(entry.get("institution") or "A qualification")


def _education(requirement: Requirement, _criteria: Criteria, facts: Facts) -> Outcome:
    entries = _entries(facts.profile, "education")
    if not entries:
        return _absent(requirement, "The resume lists no education")
    wanted = requirement.rule.get("level")
    floor = _LEVEL_RANK.get(str(wanted), _LEVEL_RANK["diploma"])
    fields = [str(name) for name in requirement.rule.get("fields") or [] if str(name).strip()]
    as_of = _as_of(facts)
    levels = [(entry, _level(entry)) for entry in entries]
    meeting = [entry for entry, level in levels if level and _LEVEL_RANK[level] >= floor]
    if not meeting:
        unclear = [entry for entry, level in levels if level is None]
        if unclear:
            return Outcome(
                "needs_review",
                "level-unclear",
                f"The level of {_degree_name(unclear[0])} isn't clear",
                unclear[0].get("quote"),
            )
        best, level = max(levels, key=lambda pair: _LEVEL_RANK[str(pair[1])])
        shown = f"The highest education shown is {_LEVEL_NAMES[str(level)]}"
        asked = _LEVEL_NAMES.get(str(wanted), "a degree")
        if _EQUIVALENT.search(f"{requirement.statement} {requirement.quote or ''}"):
            return Outcome(
                "needs_review",
                "equivalent",
                f"{shown}; the job asks for {asked} or an equivalent",
                best.get("quote"),
            )
        return Outcome(
            "fail", "level-below", f"{shown}; the job asks for {asked}", best.get("quote")
        )
    if fields:
        studied = [entry for entry in meeting if _in_field(entry, fields)]
        if not studied:
            return Outcome(
                "needs_review",
                "field-differs",
                f"{_degree_name(meeting[0])}; the job asks for {' or '.join(fields)}",
                meeting[0].get("quote"),
            )
        meeting = studied
    finished = [entry for entry in meeting if not _ongoing(entry, as_of)]
    if not finished:
        return Outcome(
            "needs_review",
            "ongoing",
            f"{_degree_name(meeting[0])}, not finished yet",
            meeting[0].get("quote"),
        )
    return Outcome("pass", "met", _degree_name(finished[0]), finished[0].get("quote"))


# Certifications

_FILLER = frozenset(
    {"certified", "certification", "certificate", "the", "of", "in", "and", "for", "a", "an"}
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#]+", fold(text))


def _acronym(words: Sequence[str]) -> str | None:
    return "".join(word[0] for word in words) if len(words) > 1 else None


def _certified(wanted: str, held: Mapping[str, Any]) -> float:
    """How much of `wanted` the held certification names: 1 for all of it (or its acronym)."""
    asked_all = _words(wanted)
    asked = [word for word in asked_all if word not in _FILLER] or asked_all
    if not asked:
        return 0.0
    name, issuer = _words(str(held.get("name") or "")), _words(str(held.get("issuer") or ""))
    plain = [word for word in name if word not in _FILLER]
    have = set(name) | set(issuer)
    have |= {short for short in (_acronym(name), _acronym(plain), _acronym(issuer)) if short}
    if set(asked) <= have or {_acronym(asked_all), _acronym(asked)} & set(name):
        return 1.0
    return len(set(asked) & have) / len(set(asked))


def _certification(requirement: Requirement, _criteria: Criteria, facts: Facts) -> Outcome:
    wanted = str(requirement.rule.get("name") or requirement.statement)
    held = _entries(facts.profile, "certifications")
    scored = sorted(((_certified(wanted, entry), entry) for entry in held), key=lambda p: -p[0])
    if scored and scored[0][0] == 1.0:
        entry = scored[0][1]
        return Outcome("pass", "found", str(entry.get("name")), entry.get("quote"))
    if scored and scored[0][0] > 0.5:
        entry = scored[0][1]
        return Outcome(
            "needs_review",
            "similar",
            f"A similar certification: {entry.get('name')}",
            entry.get("quote"),
        )
    return _absent(requirement, f"No {wanted} certification on the resume")


# Statements: relocation, travel, shifts, the right to work

_NEGATIVE = re.compile(r"\b(?:not|no|never|unable|cannot|unwilling)\b|n['\u2019]t\b", re.IGNORECASE)
_WILLING = re.compile(
    r"\b(?:willing|open|ready|happy|able|available|prepared|flexible|comfortable|can|keen)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class _Said:
    willing: bool
    quote: str


def _said(text: str, topic: str) -> _Said | None:
    """What the resume says about `topic` ("relocat", "travel", "shift"): a refusal anywhere
    counts over a willingness elsewhere; a line that only mentions it ("relocated to Pune in
    2019") says nothing."""
    mention = re.compile(rf"\b{topic}\w*", re.IGNORECASE)
    answer = re.compile(rf"\b{topic}\w*\s*[:\-\u2013]\s*(yes|no)\b", re.IGNORECASE)
    willing: _Said | None = None
    for line in _lines(text):
        if not mention.search(line):
            continue
        if found := answer.search(line):
            agrees = found.group(1).lower() == "yes"
        elif _NEGATIVE.search(line):
            agrees = False
        elif _WILLING.search(line):
            agrees = True
        else:
            continue
        if not agrees:
            return _Said(False, line)
        willing = willing or _Said(True, line)
    return willing


def _where(facts: Facts) -> tuple[str, str | None] | None:
    return _value(facts.profile, "location")


def _in_place(place: str, where: str) -> bool:
    """Whether `where` (the candidate's place) is in `place`: the same city under any spelling,
    or a city in the country asked."""
    wanted = places.parts(place)
    if not wanted:
        return False
    have = places.parts(where)
    known = set(have) | {country for part in have if (country := places.country_of(part))}
    target = wanted[0]
    return target in known or any(re.search(rf"\b{re.escape(target)}\b", part) for part in have)


def _job_places(requirement: Requirement, criteria: Criteria) -> list[str]:
    given = [str(place) for place in requirement.rule.get("places") or [] if str(place).strip()]
    return given or ([criteria.location] if criteria.location else [])


def _location(requirement: Requirement, criteria: Criteria, facts: Facts) -> Outcome:
    named = [str(place) for place in requirement.rule.get("places") or [] if str(place).strip()]
    if criteria.work_model == "remote" and not named:
        return Outcome("pass", "remote", "The job is remote")
    wanted = _job_places(requirement, criteria)
    if not wanted:
        return Outcome("pass", "no-place", "The job names no place")
    where = _where(facts)
    moving = _said(facts.text, "relocat")
    if where is None:
        if moving and moving.willing:
            return Outcome("pass", "relocating", "Willing to relocate", moving.quote)
        return _absent(requirement, "The resume doesn't say where the candidate is")
    place, quote = where
    if (facts.profile.get("field_status") or {}).get("location") == "ambiguous":
        others = (facts.profile.get("alternatives") or {}).get("location") or []
        return Outcome(
            "needs_review",
            "ambiguous",
            f"The resume gives more than one place: {', '.join([place, *map(str, others)])}",
            quote,
        )
    if any(_in_place(target, place) for target in wanted):
        return Outcome("pass", "in-place", f"Based in {place}", quote)
    if moving and moving.willing:
        return Outcome(
            "pass", "relocating", f"Based in {place} and willing to relocate", moving.quote
        )
    return Outcome(
        "needs_review", "elsewhere", f"Based in {place}; the job is in {' or '.join(wanted)}", quote
    )


def _relocation(requirement: Requirement, criteria: Criteria, facts: Facts) -> Outcome:
    where = _where(facts)
    if where and criteria.location and _in_place(criteria.location, where[0]):
        return Outcome("pass", "in-place", f"Already based in {where[0]}", where[1])
    moving = _said(facts.text, "relocat")
    if moving and moving.willing:
        return Outcome("pass", "relocating", "Willing to relocate", moving.quote)
    if moving:
        return Outcome("needs_review", "declined", "The resume says otherwise", moving.quote)
    return _absent(requirement, "The resume doesn't say whether the candidate would relocate")


_TOPICS = {"travel": "travel", "shift": "shift"}


def _custom(requirement: Requirement, criteria: Criteria, facts: Facts) -> Outcome:
    topic = _TOPICS.get(str(requirement.rule.get("topic") or ""))
    said = _said(facts.text, topic) if topic else None
    if said and said.willing:
        return Outcome("pass", "stated", "The resume says so", said.quote)
    if said:
        return Outcome("needs_review", "declined", "The resume says otherwise", said.quote)
    return _unchecked(requirement, criteria, facts)


_RIGHT_TO_WORK = re.compile(
    r"\b(?:authori[sz]ed|eligible|entitled|permitted|legally (?:allowed|able|permitted))"
    r"\s+to\s+work\b|\bright\s+to\s+work\b|\bwork\s+(?:permit|authori[sz]ation|rights?)\b",
    re.IGNORECASE,
)
# Immigration words: whatever they say, a recruiter reads them.
_IMMIGRATION = re.compile(
    r"\b(?:sponsor\w*|visa\s+(?:status|holder|type|valid\w*|sponsor\w*)"
    r"|(?:work|h-?1b|l-?1|tn|e-?3|student|dependent|business|employment)\s+visa"
    r"|h-?1b|green\s+card|permanent\s+resid\w*|blue\s+card|residence\s+permit)\b",
    re.IGNORECASE,
)
_DOUBT = re.compile(
    r"\b(?:not|no|never|unable|cannot|requires?|required|requiring|needs?|needed|needing"
    r"|seeking|pending|expir\w*)\b|n['\u2019]t\b",
    re.IGNORECASE,
)


def _country(requirement: Requirement) -> str | None:
    given = requirement.rule.get("country")
    if given:
        return places.canonical(str(given))
    named = places.countries_in(requirement.statement)
    return min(named) if len(named) == 1 else None


def _work_authorization(requirement: Requirement, _criteria: Criteria, facts: Facts) -> Outcome:
    country = _country(requirement)
    stated: list[str] = []
    unclear: list[str] = []
    for line in _lines(facts.text):
        if _IMMIGRATION.search(line) or (_RIGHT_TO_WORK.search(line) and _DOUBT.search(line)):
            unclear.append(line)
        elif _RIGHT_TO_WORK.search(line):
            stated.append(line)
    if unclear:
        return Outcome(
            "needs_review",
            "unclear",
            "The resume says something about a visa or the right to work: a recruiter checks it",
            unclear[0],
        )
    for line in stated:
        if country is None or country in places.countries_in(line):
            return Outcome("pass", "stated", "The resume states a right to work", line)
    if stated:
        return Outcome(
            "needs_review",
            "other-country",
            f"The resume states a right to work, but not in {country}",
            stated[0],
        )
    return _absent(requirement, "The resume doesn't say whether the candidate may work there")


# Languages

_CEFR = {"a1": 1, "a2": 2, "b1": 3, "b2": 4, "c1": 5, "c2": 6}
_LANGUAGE_LEVELS = tuple(
    (re.compile(rf"\b(?:{pattern})\b"), rank)
    for pattern, rank in (
        (r"native|mother tongue|first language|bilingual", 7),
        (r"full professional", 6),
        (r"limited working|elementary", 2),
        (r"professional working", 5),
        (r"upper[\s-]?intermediate", 4),
        (r"fluent|fluency|proficient|proficiency|advanced", 5),
        (r"intermediate|conversational|working knowledge", 3),
        (r"basic|beginner|limited", 2),
    )
)


def _language_level(text: str) -> int | None:
    folded = fold(text)
    if found := re.search(r"\b([abc][12])\b", folded):
        return _CEFR[found.group(1)]
    return next((rank for pattern, rank in _LANGUAGE_LEVELS if pattern.search(folded)), None)


def _language(requirement: Requirement, _criteria: Criteria, facts: Facts) -> Outcome:
    named = requirement.rule.get("language")
    language = fold(str(named)) if named else places.language_in(requirement.statement)
    if not language:
        return _absent(requirement, "The requirement names no language: a recruiter checks it")
    spoken = [
        entry
        for entry in _entries(facts.profile, "languages")
        if fold(str(entry.get("name") or "")) == language
        or re.search(rf"\b{re.escape(language)}\b", fold(str(entry.get("quote") or "")))
    ]
    if not spoken:
        return _absent(requirement, f"{language.title()} isn't among the resume's languages")
    level = requirement.rule.get("level")
    needed = _language_level(str(level)) if level else _language_level(requirement.statement)
    shown = [
        (_language_level(f"{entry.get('name') or ''} {entry.get('quote') or ''}"), entry)
        for entry in spoken
    ]
    rank, entry = max(shown, key=lambda pair: pair[0] or 0)
    quote = entry.get("quote")
    if needed is None:
        return Outcome("pass", "listed", f"Lists {language.title()}", quote)
    if rank is None:
        return Outcome(
            "needs_review", "level-unstated", f"Lists {language.title()} without a level", quote
        )
    if rank >= needed:
        return Outcome("pass", "listed", f"Lists {language.title()} at the level asked", quote)
    return Outcome(
        "needs_review",
        "level-below",
        f"Lists {language.title()} at a lower level than the job asks",
        quote,
    )


_CHECKS: dict[str, Callable[[Requirement, Criteria, Facts], Outcome]] = {
    "experience": _experience,
    "education": _education,
    "certification": _certification,
    "location": _location,
    "relocation": _relocation,
    "work_authorization": _work_authorization,
    "language": _language,
    "custom": _custom,
}


# Gate skills

_RANK = {level: rank for rank, level in enumerate(LEVELS)}  # professional first
_ENOUGH = {"any": "mentioned", "project": "project", "professional": "professional"}
_SHOWN = {
    "professional": "Used at work",
    "internship": "Used in an internship",
    "project": "Used in a project",
    "mentioned": "Listed on the resume",
}
_ASKED = {
    "any": "any mention",
    "project": "use in a project or at work",
    "professional": "use at work",
}


@lru_cache(maxsize=1)
def _supporters() -> dict[str, frozenset[str]]:
    """Each curated skill, to the skills whose evidence suggests it: what implies it, what is a
    kind of it, and what is related to it."""
    out: dict[str, set[str]] = {}
    for relation in curated_relations():
        out.setdefault(fold(relation.target), set()).add(fold(relation.source))
        if relation.kind == "related":
            out.setdefault(fold(relation.source), set()).add(fold(relation.target))
    return {name: frozenset(sources) for name, sources in out.items()}


def _spellings(name: str) -> frozenset[str]:
    return frozenset({fold(name)}) | related_terms(name)


def _find(
    index: Sequence[Mapping[str, Any]], name: str, skill_id: str | None = None
) -> Mapping[str, Any] | None:
    spellings = _spellings(name)
    return next(
        (
            entry
            for entry in index
            if (skill_id and entry.get("skill_id") == skill_id)
            or fold(str(entry.get("name") or "")) in spellings
        ),
        None,
    )


def _quote(entry: Mapping[str, Any]) -> str | None:
    occurrences = entry.get("occurrences") or []
    return str(occurrences[0].get("quote")) if occurrences else None


def _stated_years(profile: Mapping[str, Any], name: str) -> float | None:
    spellings = _spellings(name)
    years = [
        float(entry["years"])
        for entry in _entries(profile, "skills")
        if isinstance(entry.get("years"), int | float)
        and fold(str(entry.get("name") or "")) in spellings
    ]
    return max(years) if years else None


def _not_shown(gate: Gate, index: Sequence[Mapping[str, Any]], facts: Facts) -> Outcome:
    """A gate skill the evidence index doesn't hold. The text may still name it (a tool the
    taxonomy doesn't know, written only in prose), or show a related skill; a soft skill is for
    a recruiter to judge. Only a technical skill with none of that fails."""
    for name in (gate.name, *gate.alternatives):
        line = next((line for line in _lines(facts.text) if mentions([line], name)), None)
        if line is not None:
            return Outcome(
                "needs_review", "in-text", "Named on the resume, but not as a skill used", line
            )
    suggested: set[str] = set()
    for spelling in _spellings(gate.name):
        suggested |= _supporters().get(spelling, frozenset())
    related = next((e for e in index if fold(str(e.get("name") or "")) in suggested), None)
    if related is not None:
        return Outcome(
            "needs_review",
            "related",
            f"Not on the resume, but {related['name']} is, a related skill",
            _quote(related),
        )
    if gate.soft:
        return Outcome("unknown", "absent", "Not on the resume: a recruiter judges soft skills")
    return Outcome("fail", "missing", "Not on the resume")


def _gate(gate: Gate, facts: Facts) -> Outcome:
    index = [e for e in facts.intelligence.get("skills") or [] if isinstance(e, Mapping)]
    entry = _find(index, gate.name, gate.skill_id)
    alternative = None
    if entry is None:
        for name in gate.alternatives:
            if (entry := _find(index, name)) is not None:
                alternative = name
                break
    if entry is None:
        return _not_shown(gate, index, facts)
    level, quote = str(entry.get("level")), _quote(entry)
    if _RANK.get(level, len(LEVELS)) > _RANK[_ENOUGH.get(gate.min_evidence, "mentioned")]:
        return Outcome(
            "needs_review",
            "weak-evidence",
            f"{_SHOWN.get(level, 'Listed')}; the job asks for {_ASKED[gate.min_evidence]}",
            quote,
        )
    if gate.min_years:
        need = round(float(gate.min_years) * 12)
        months = int(entry.get("months") or 0)
        stated = _stated_years(facts.profile, str(entry.get("name") or gate.name))
        if months < need and (stated is None or stated * 12 < need):
            return Outcome(
                "needs_review",
                "years",
                f"About {_duration(months)} of use at work; the job asks for "
                f"{_years(float(gate.min_years))}",
                quote,
            )
    if alternative is not None:
        return Outcome(
            "pass", "alternative", f"{entry.get('name')}, an alternative the job accepts", quote
        )
    return Outcome("pass", level, _SHOWN.get(level, "Listed on the resume"), quote)
