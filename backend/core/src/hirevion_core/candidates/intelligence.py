"""The resume intelligence (C8-36, ADR-0094): what a parsed resume says about a person's work, read
deterministically, with no AI, once per resume, and kept in `Document.extraction["intelligence"]`
for every job to use.

- **Dates.** `parse_month` reads "2019-03", "03/2019", "Mar 2019", "mars 2019", "Summer 2017", a
  month and "until today" in each of the languages of `documents/languages.py`, "Q3 2019", a
  year alone (the whole year, so uncertain) and "Present" (the month the resume was uploaded).
- **Experience, in months.** Each job is an interval with an estimate and the least and most it
  could be. Professional work is merged, so overlapping jobs count once; internships are counted
  apart. Gaps of six months or more are listed only when certain, for information, never as a
  fault. A job with no start, or no end without being current, has an unknown duration: it's
  flagged and not counted.
- **Skill evidence.** Each skill, with every place the resume shows it and how: used in a job
  (`professional`), in an internship, in a project, or only `mentioned` (the skills list, the
  summary, a certification). A skill's months are its jobs' merged months; `last_used` is the
  last month of the latest job or project that shows it. Names a job or project lists are
  resolved through the taxonomy (ESCO included); prose is searched for the curated spellings,
  whole words only ("Java" isn't "JavaScript"), with the ambiguity rules of
  `skill_relations.yaml`: a letter ("C", "R", "Go") counts only in a list of skills, a word
  ("Spring", "Excel") only written so and not opening a sentence (or in a list), and a case term
  ("REST", "UI") only written exactly so."""

from __future__ import annotations

import itertools
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.documents import languages
from hirevion_core.documents.languages import plain, western_digits
from hirevion_core.documents.resume import mentions
from hirevion_core.jobs.taxonomy import NormalisedSkill, resolve_skills
from hirevion_core.jobs.taxonomy_data import ambiguous_terms, curated_skills, fold
from hirevion_core.models import Skill

INTELLIGENCE_VERSION = 1
LEVELS = ("professional", "internship", "project", "mentioned")
GAP_MONTHS = 6
_MAX_OCCURRENCES = 8
_LIST_SEPARATOR = 6  # the most characters between two skills in a list: ", and "

Resolver = Callable[[str], NormalisedSkill | None]

# Dates


def _index(year: int, month: int) -> int:
    return year * 12 + month - 1


def label(index: int) -> str:
    """A month index as "YYYY-MM"."""
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


@dataclass(frozen=True, slots=True)
class MonthSpan:
    """The months a date could mean, as indices (`year * 12 + month - 1`): one month when the
    month is given, twelve for a year alone."""

    first: int
    last: int

    @property
    def labels(self) -> tuple[str, str]:
        return label(self.first), label(self.last)

    @property
    def exact(self) -> bool:
        return self.first == self.last


_MONTHS = {
    name: number
    for number, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}
_SEASONS = {"spring": (3, 5), "summer": (6, 8), "fall": (9, 11), "autumn": (9, 11)}
_NOW = frozenset(
    {
        "present",
        "current",
        "currently",
        "now",
        "today",
        "ongoing",
        "date",
        "to date",
        "till date",
        "till now",
        "till present",
        "until now",
    }
)
_YEAR_MONTH = re.compile(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?")
_MONTH_YEAR = re.compile(r"(\d{1,2})[-/.](\d{4})")
_QUARTER = re.compile(r"q([1-4])\s*'?\s*(\d{4}|\d{2})")
_NAMED = re.compile(r"([^\d]+?)\.?,?\s*(?:\bdel?\s+)?'?\s*(\d{4}|\d{2})")
_DAY_FIRST = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})")
_YEAR = re.compile(r"\d{4}")


def _year(text: str, as_of: date) -> int | None:
    year = int(text)
    if len(text) == 2:
        year += 2000 if 2000 + year <= as_of.year + 1 else 1900
    return year if 1950 <= year <= as_of.year + 10 else None


def parse_month(value: str | None, *, as_of: date) -> MonthSpan | None:
    """The months `value` can mean, or None when it isn't a date this reads."""
    text = western_digits(plain(str(value or ""))).strip(" .,()")
    if not text:
        return None
    if text in _NOW or text in languages.NOW:
        now = _index(as_of.year, as_of.month)
        return MonthSpan(now, now)
    month: int | None = None
    months: tuple[int, int] | None = None
    if found := _YEAR_MONTH.fullmatch(text):
        year, month = _year(found[1], as_of), int(found[2])
    elif found := _MONTH_YEAR.fullmatch(text):
        year, month = _year(found[2], as_of), int(found[1])
    elif found := _DAY_FIRST.fullmatch(text):
        year, first, second = _year(found[3], as_of), int(found[1]), int(found[2])
        # "04/05/2019": one country's 4 May is another's 5 April, so either.
        named = [one for one in (second, first) if 1 <= one <= 12]
        if not named or max(first, second) > 31:
            return None
        months = (named[0],) * 2 if "." in text else (min(named), max(named))
    elif found := _QUARTER.fullmatch(text):
        quarter = int(found[1])
        year, months = _year(found[2], as_of), (quarter * 3 - 2, quarter * 3)
    elif found := _NAMED.fullmatch(text):
        name, year = found[1], _year(found[2], as_of)
        if name in _SEASONS:
            months = _SEASONS[name]
        elif name in _MONTHS or name in languages.MONTHS:
            month = _MONTHS.get(name) or languages.MONTHS[name]
        else:
            return None
    elif _YEAR.fullmatch(text):
        year, months = _year(text, as_of), (1, 12)
    else:
        return None
    if year is None:
        return None
    if month is not None:
        months = (month, month) if 1 <= month <= 12 else None
    if months is None:
        return None
    return MonthSpan(_index(year, months[0]), _index(year, months[1]))


# Experience


@dataclass(frozen=True, slots=True)
class _Interval:
    estimate: tuple[int, int]
    least: tuple[int, int]
    most: tuple[int, int]
    ongoing: bool
    exact: bool


def _capped(first: int, last: int, limit: int) -> tuple[int, int]:
    first = min(first, limit)
    return first, max(first, min(last, limit))


def _end(item: Mapping[str, Any], as_of: date) -> MonthSpan | None:
    if item.get("end"):
        return parse_month(item.get("end"), as_of=as_of)
    if item.get("current"):
        now = _index(as_of.year, as_of.month)
        return MonthSpan(now, now)
    return None


def _interval(item: Mapping[str, Any], as_of: date) -> _Interval | str:
    """The months a job or project covers, or why that's unknown."""
    now = _index(as_of.year, as_of.month)
    start = parse_month(item.get("start"), as_of=as_of)
    end = _end(item, as_of)
    if start is None:
        return "no-start"
    if end is None:
        return "no-end"
    if end.last < start.first:
        return "end-before-start"
    if start.first > now:
        return "starts-after-upload"
    if start == end:  # "2019 - 2019": the middle half of the year
        trim = (start.last - start.first + 1) // 4
        first, last = start.first + trim, start.last - trim
    else:  # a year alone is taken at its middle
        first = start.first + (start.last - start.first) // 2
        last = end.first + (end.last - end.first) // 2
        first = max(start.first, min(first, last))
        last = max(first, last)
    estimate = _capped(first, last, now)
    least = (start.last, end.first) if end.first >= start.last else (first, first)
    return _Interval(
        estimate=estimate,
        least=_capped(*least, now),
        most=_capped(start.first, end.last, now),
        ongoing=end.last >= now,
        exact=start.exact and end.exact,
    )


def _months(spans: Iterable[tuple[int, int]]) -> int:
    """How many months the spans cover together, overlaps counted once."""
    covered: set[int] = set()
    for first, last in spans:
        covered.update(range(first, last + 1))
    return len(covered)


def _runs(spans: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    """The spans merged into unbroken runs, in order."""
    out: list[tuple[int, int]] = []
    for first, last in sorted(spans):
        if out and first <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return out


def _total(intervals: Sequence[_Interval]) -> dict[str, int]:
    return {
        "estimate": _months(i.estimate for i in intervals),
        "min": _months(i.least for i in intervals),
        "max": _months(i.most for i in intervals),
    }


_INTERN = re.compile(r"\bintern(?:ship)?s?\b", re.IGNORECASE)


def _is_internship(position: Mapping[str, Any]) -> bool:
    return (
        position.get("employment_type") == "internship"
        or position.get("section") == "internships"
        or bool(_INTERN.search(str(position.get("title") or "")))
    )


def _tenure(
    positions: Sequence[Mapping[str, Any]], professional: Mapping[int, _Interval]
) -> int | None:
    """The months in the current job, promotions at the same company included."""
    best: int | None = None
    for index, interval in professional.items():
        if not interval.ongoing:
            continue
        company = fold(str(positions[index].get("company") or ""))
        run = interval.estimate
        same = [
            other.estimate
            for at, other in professional.items()
            if company and fold(str(positions[at].get("company") or "")) == company
        ]
        grown = True
        while grown:
            grown = False
            for first, last in same:
                touches = first <= run[1] + 2 and last >= run[0] - 2
                if touches and (first < run[0] or last > run[1]):
                    run, grown = (min(first, run[0]), max(last, run[1])), True
        months = run[1] - run[0] + 1
        best = months if best is None else max(best, months)
    return best


def _experience(
    positions: Sequence[Mapping[str, Any]], as_of: date
) -> tuple[dict[str, Any], dict[int, _Interval]]:
    professional: dict[int, _Interval] = {}
    internship: dict[int, _Interval] = {}
    unknown: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for index, position in enumerate(positions):
        interval = _interval(position, as_of)
        if isinstance(interval, str):
            unknown.append({"index": index, "reason": interval})
            continue
        level = "internship" if _is_internship(position) else "professional"
        (internship if level == "internship" else professional)[index] = interval
        rows.append(
            {
                "index": index,
                "level": level,
                "start": label(interval.estimate[0]),
                "end": label(interval.estimate[1]),
                "exact": interval.exact,
                "ongoing": interval.ongoing,
                "months": _total([interval]),
            }
        )
    runs = _runs(i.estimate for i in professional.values())
    certain = _runs(i.most for i in professional.values())
    gaps = [
        {"from": label(before[1] + 1), "to": label(after[0] - 1), "months": months}
        for before, after in itertools.pairwise(certain)
        if (months := after[0] - before[1] - 1) >= GAP_MONTHS
    ]
    return {
        "professional": _total(list(professional.values())),
        "internship": _total(list(internship.values())),
        "current_months": _tenure(positions, professional),
        "first": label(runs[0][0]) if runs else None,
        "last": label(runs[-1][1]) if runs else None,
        "gaps": gaps,
        "unknown": unknown,
        "positions": rows,
    }, professional


# Finding skills in prose

_TOKEN = re.compile(r"[\w+#]+|[^\w\s]")
_WORD_CHARACTER = re.compile(r"[\w+#]")
_VERSIONED = re.compile(r"(?P<base>[a-z][a-z+#]*[a-z+#])v?\d+")
_LIST_GAP = re.compile(r"(?:\s*(?:[,/|;&+]|and|or)\s*)+", re.IGNORECASE)
_SENTENCE_ENDS = frozenset(".!?:;*->|\u2022\u00b7\u25aa\u25cf\u25cb\u25e6\u25ba\u2013\u2014")


@dataclass(frozen=True, slots=True)
class _Spelling:
    tokens: tuple[str, ...]
    skill: str
    written: str
    group: str | None


@dataclass(frozen=True, slots=True)
class _Match:
    start: int
    end: int
    spelling: _Spelling


def _normal(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


@lru_cache(maxsize=1)
def _vocabulary() -> dict[str, tuple[_Spelling, ...]]:
    """The curated spellings by their first token, longest first."""
    terms = {fold(term): (term, group) for term, group in ambiguous_terms().items()}
    found: dict[tuple[str, ...], _Spelling] = {}
    for skill in curated_skills():
        for spelling in (skill.name, *skill.aliases):
            tokens = tuple(token.lower() for token in _TOKEN.findall(_normal(spelling)))
            if tokens and tokens not in found:
                written, group = terms.get(fold(spelling), (spelling, None))
                found[tokens] = _Spelling(tokens, skill.name, written, group)
    by_first: dict[str, list[_Spelling]] = {}
    for known in found.values():
        by_first.setdefault(known.tokens[0], []).append(known)
    return {
        first: tuple(sorted(group, key=lambda s: -len(s.tokens)))
        for first, group in by_first.items()
    }


def _bounded(text: str, start: int, end: int) -> bool:
    return (start == 0 or not _WORD_CHARACTER.match(text[start - 1])) and (
        end == len(text) or not _WORD_CHARACTER.match(text[end])
    )


def _match_at(text: str, tokens: Sequence[re.Match[str]], at: int) -> _Match | None:
    vocabulary = _vocabulary()
    first = tokens[at].group().lower()
    for spelling in vocabulary.get(first, ()):
        size = len(spelling.tokens)
        words = tuple(token.group().lower() for token in tokens[at : at + size])
        start, end = tokens[at].start(), tokens[min(at + size, len(tokens)) - 1].end()
        if words == spelling.tokens and _bounded(text, start, end):
            return _Match(start, end, spelling)
    # "Python3", "Java8", "C++17": the skill before its version.
    if versioned := _VERSIONED.fullmatch(first):
        for spelling in vocabulary.get(versioned["base"], ()):
            if len(spelling.tokens) == 1 and spelling.group is None:
                return _Match(tokens[at].start(), tokens[at].end(), spelling)
    return None


def _opens_sentence(text: str, start: int) -> bool:
    before = text[:start].rstrip()
    return not before or before[-1] in _SENTENCE_ENDS or "\n" in text[len(before) : start]


def _stands_alone(text: str, match: _Match) -> bool:
    written = text[match.start : match.end] == match.spelling.written
    if match.spelling.group == "case":
        return written
    if match.spelling.group == "word":
        return written and not _opens_sentence(text, match.start)
    return match.spelling.group is None


def _listed_together(text: str, before: _Match, after: _Match) -> bool:
    gap = text[before.end : after.start]
    return len(gap) <= _LIST_SEPARATOR and _LIST_GAP.fullmatch(gap) is not None


def find_skills(text: str) -> list[str]:
    """The curated skills `text` names, in order, each spelling read with its ambiguity rule."""
    text = _normal(text)
    tokens = list(_TOKEN.finditer(text))
    matches: list[_Match] = []
    at = 0
    while at < len(tokens):
        match = _match_at(text, tokens, at)
        if match is None:
            at += 1
            continue
        matches.append(match)
        at += len(match.spelling.tokens)
    kept = [_stands_alone(text, match) for match in matches]
    grown = True
    while grown:  # a letter or a word counts in a list beside a skill that counts
        grown = False
        for at, match in enumerate(matches):
            if kept[at] or match.spelling.group == "case":
                continue
            for other in (at - 1, at + 1):
                if not 0 <= other < len(matches) or not kept[other]:
                    continue
                first, second = sorted((at, other))
                if _listed_together(text, matches[first], matches[second]):
                    kept[at] = grown = True
                    break
    return list(
        dict.fromkeys(m.spelling.skill for m, keep in zip(matches, kept, strict=True) if keep)
    )


# Skill evidence


@dataclass(slots=True)
class _Evidence:
    name: str
    skill_id: str | None
    occurrences: list[dict[str, Any]] = field(default_factory=list)
    seen: set[tuple[Any, ...]] = field(default_factory=set)
    positions: set[int] = field(default_factory=set)
    last: int | None = None


@dataclass(frozen=True, slots=True)
class _Where:
    level: str
    source: str
    index: int | None
    section: str | None
    page: int | None
    position: int | None = None  # a professional job, whose months the skill shares
    last: int | None = None  # the last month the item covers


@lru_cache(maxsize=1)
def _curated_names() -> dict[str, str]:
    return {
        fold(spelling): skill.name
        for skill in curated_skills()
        for spelling in (skill.name, *skill.aliases)
    }


def curated_resolver(name: str) -> NormalisedSkill | None:
    """The curated spelling of `name`, or the name as written: `compute`'s resolver when no
    database is at hand (tests, evaluation)."""
    cleaned = " ".join(name.split())
    if not cleaned:
        return None
    return NormalisedSkill(_curated_names().get(fold(cleaned), cleaned), None)


class _Index:
    def __init__(self, resolve: Resolver) -> None:
        self.resolve = resolve
        self.skills: dict[str, _Evidence] = {}

    def add(self, skill: NormalisedSkill, where: _Where, field_name: str, quote: str) -> None:
        key = fold(skill.name)
        entry = self.skills.get(key)
        if entry is None:
            entry = self.skills[key] = _Evidence(skill.name, _id(skill))
        elif entry.skill_id is None:
            entry.skill_id = _id(skill)
        seen = (where.level, where.source, where.index, field_name, quote)
        if seen not in entry.seen:
            entry.seen.add(seen)
            entry.occurrences.append(
                {
                    "level": where.level,
                    "source": where.source,
                    "index": where.index,
                    "field": field_name,
                    "quote": quote,
                    "section": where.section,
                    "page": where.page,
                }
            )
        if where.position is not None and where.level == "professional":
            entry.positions.add(where.position)
        if where.last is not None and where.level != "mentioned":
            entry.last = where.last if entry.last is None else max(entry.last, where.last)

    def scan(self, where: _Where, field_name: str, quote: Any, located: Any = None) -> None:
        if not isinstance(quote, str) or not quote.strip():
            return
        if isinstance(located, Mapping):
            where = _Where(
                where.level,
                where.source,
                where.index,
                located.get("section") or where.section,
                located.get("page") or where.page,
                where.position,
                where.last,
            )
        for name in find_skills(quote):
            self.add(NormalisedSkill(name, None), where, field_name, quote)

    def listed(
        self, where: _Where, item: Mapping[str, Any], lines: Sequence[tuple[str, Any]]
    ) -> None:
        """The technologies a job or project lists, each with the line that names it."""
        fallback = item.get("technologies_quote") or item.get("quote") or ""
        for name in item.get("technologies") or []:
            if not isinstance(name, str):
                continue
            skill = self.resolve(name) or curated_resolver(name)
            if skill is None:
                continue
            field_name, quote = next(
                ((f, q) for f, q in lines if isinstance(q, str) and mentions([q], name)),
                ("technologies", fallback),
            )
            self.add(skill, where, field_name, str(quote))


def _id(skill: NormalisedSkill) -> str | None:
    return None if skill.skill_id is None else str(skill.skill_id)


def _items(profile: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    return [item for item in profile.get(key) or [] if isinstance(item, Mapping)]


def _last(item: Mapping[str, Any], as_of: date) -> int | None:
    end = _end(item, as_of)
    return None if end is None else min(end.last, _index(as_of.year, as_of.month))


def _evidence(
    profile: Mapping[str, Any],
    as_of: date,
    resolve: Resolver,
    professional: Mapping[int, _Interval],
) -> list[dict[str, Any]]:
    index = _Index(resolve)
    for at, position in enumerate(_items(profile, "positions")):
        level = "internship" if _is_internship(position) else "professional"
        where = _Where(
            level,
            "positions",
            at,
            position.get("section"),
            position.get("page"),
            at if at in professional else None,
            _last(position, as_of),
        )
        lines: list[tuple[str, Any]] = [("technologies", position.get("technologies_quote"))]
        for field_name in ("responsibilities", "achievements"):
            for entry in _items(position, field_name):
                lines.append((field_name, entry.get("quote")))
                index.scan(where, field_name, entry.get("quote"), entry)
        lines.append(("quote", position.get("quote")))
        index.scan(where, "quote", position.get("quote"))
        index.scan(where, "technologies", position.get("technologies_quote"))
        index.listed(where, position, lines)
    for at, project in enumerate(_items(profile, "projects")):
        where = _Where(
            "project",
            "projects",
            at,
            project.get("section"),
            project.get("page"),
            last=_last(project, as_of),
        )
        index.scan(where, "quote", project.get("quote"))
        index.scan(where, "technologies", project.get("technologies_quote"))
        lines = [
            ("technologies", project.get("technologies_quote")),
            ("quote", project.get("quote")),
        ]
        index.listed(where, project, lines)
    summary = profile.get("summary")
    if isinstance(summary, Mapping):
        where = _Where("mentioned", "summary", None, summary.get("section"), summary.get("page"))
        index.scan(where, "quote", summary.get("quote"))
    for source in ("achievements", "certifications"):
        for at, item in enumerate(_items(profile, source)):
            where = _Where("mentioned", source, at, item.get("section"), item.get("page"))
            index.scan(where, "quote", item.get("quote"))
    first_with: dict[str, int] = {}
    for at, item in enumerate(_items(profile, "skills")):
        quote = str(item.get("quote") or "")
        where = _Where(
            "mentioned",
            "skills",
            first_with.setdefault(quote, at),
            item.get("section"),
            item.get("page"),
        )
        skill = resolve(str(item.get("name") or "")) or curated_resolver(
            str(item.get("name") or "")
        )
        if skill is not None:
            index.add(skill, where, "quote", quote)
        if first_with[quote] == at:
            index.scan(where, "quote", quote)
    out = []
    for evidence in index.skills.values():
        occurrences = sorted(evidence.occurrences, key=lambda o: LEVELS.index(o["level"]))
        out.append(
            {
                "name": evidence.name,
                "skill_id": evidence.skill_id,
                "level": occurrences[0]["level"],
                "months": _months(professional[at].estimate for at in evidence.positions),
                "last_used": None if evidence.last is None else label(evidence.last),
                "occurrences": occurrences[:_MAX_OCCURRENCES],
            }
        )
    out.sort(key=lambda s: (LEVELS.index(s["level"]), -s["months"], s["name"].lower()))
    return out


def compute(
    profile: Mapping[str, Any], *, as_of: date, resolve: Resolver | None = None
) -> dict[str, Any]:
    """The intelligence of a parsed profile, as of the day its resume was uploaded. `resolve`
    gives the taxonomy's spelling of a listed name (`build` passes the database's)."""
    experience, professional = _experience(_items(profile, "positions"), as_of)
    return {
        "version": INTELLIGENCE_VERSION,
        "as_of": as_of.isoformat(),
        "experience": experience,
        "skills": _evidence(profile, as_of, resolve or curated_resolver, professional),
    }


def _listed_names(profile: Mapping[str, Any]) -> list[str]:
    names = [str(item.get("name") or "") for item in _items(profile, "skills")]
    for key in ("positions", "projects"):
        for item in _items(profile, key):
            names += [str(name) for name in item.get("technologies") or []]
    return sorted({name for name in names if name.strip()})


async def build_many(
    session: AsyncSession, profiles: Sequence[tuple[Mapping[str, Any], date]]
) -> list[dict[str, Any]]:
    """`compute` for each profile and its day, with the names resolved by the taxonomy, ESCO
    included, and each skill's id. The taxonomy is asked once, however many profiles there are."""
    listed = [_listed_names(profile) for profile, _ in profiles]
    names = sorted({name for some in listed for name in some})
    resolved = dict(zip(names, await resolve_skills(session, names), strict=True)) if names else {}
    results = []
    for (profile, as_of), some in zip(profiles, listed, strict=True):
        lookup = {fold(name): skill for name in some if (skill := resolved[name])}
        results.append(compute(profile, as_of=as_of, resolve=_resolver(lookup)))
    skills = [skill for result in results for skill in result["skills"]]
    missing = {skill["name"] for skill in skills if skill["skill_id"] is None}
    if missing:
        rows = await session.execute(select(Skill.name, Skill.id).where(Skill.name.in_(missing)))
        ids = {fold(name): str(skill_id) for name, skill_id in rows.all()}
        for skill in skills:
            skill["skill_id"] = skill["skill_id"] or ids.get(fold(skill["name"]))
    return results


def _resolver(lookup: Mapping[str, NormalisedSkill]) -> Resolver:
    return lambda name: lookup.get(fold(name))


async def build(
    session: AsyncSession, profile: Mapping[str, Any], *, as_of: date
) -> dict[str, Any]:
    """`build_many` for one profile."""
    return (await build_many(session, [(profile, as_of)]))[0]
