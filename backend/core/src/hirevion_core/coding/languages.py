"""Which coding languages suit a question (C9; ADR-0108). A query is answered in SQL and in
nothing else; a function is answered in any general-purpose language, and in the skill's own one
when the skill has one (a Spring Boot question isn't offered in Go)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence

from hirevion_core.jobs.synonyms import fold, related_terms
from hirevion_core.models.coding import CODING_LANGUAGES, LANGUAGE_NAMES

GENERAL_LANGUAGES: tuple[str, ...] = tuple(lang for lang in CODING_LANGUAGES if lang != "sql")
"""Everything but SQL: the languages a function can be written in."""

# Skills whose code is written in particular languages. A skill that isn't here (algorithms,
# Docker, system design) suits every general-purpose language.
_SKILLS: dict[tuple[str, ...], tuple[str, ...]] = {
    ("sql",): (
        "SQL",
        "PostgreSQL",
        "MySQL",
        "MariaDB",
        "SQLite",
        "SQL Server",
        "Microsoft SQL Server",
        "Oracle",
        "Oracle Database",
        "T-SQL",
        "PL/SQL",
        "Snowflake",
        "BigQuery",
        "Amazon Redshift",
        "dbt",
    ),
    ("python",): (
        "Python",
        "Django",
        "FastAPI",
        "Flask",
        "pandas",
        "NumPy",
        "PyTorch",
        "TensorFlow",
        "scikit-learn",
        "Celery",
        "pytest",
    ),
    ("javascript", "typescript"): (
        "JavaScript",
        "Node.js",
        "Express",
        "React",
        "Vue.js",
        "Next.js",
        "Svelte",
        "jQuery",
    ),
    ("typescript",): ("TypeScript", "Angular", "NestJS"),
    ("java",): ("Java", "Spring", "Spring Boot", "Hibernate", "JUnit", "Maven", "Gradle"),
    ("csharp",): ("C#", ".NET", ".NET Core", "ASP.NET", "ASP.NET Core", "Entity Framework"),
    ("cpp",): ("C++", "Qt", "STL"),
    ("go",): ("Go", "Golang"),
}


def _by_skill() -> dict[str, tuple[str, ...]]:
    out: dict[str, tuple[str, ...]] = {}
    for languages, names in _SKILLS.items():
        for name in names:
            for spelling in {fold(name), *related_terms(name)}:
                out.setdefault(spelling, languages)
    return out


_BY_SKILL = _by_skill()

_QUERY = re.compile(
    r"\b(sql|select statement|(write|give|build|show)\s+(me\s+)?(a|an|the|one)\s+"
    r"(\w+\s+){0,2}(query|view)|query\s+that|with (a|one) query)\b",
    re.IGNORECASE,
)
_FUNCTION = re.compile(
    r"\b((function|method|class|implement|algorithm)\b|write\s+\w+\()", re.IGNORECASE
)


def supported(languages: Iterable[object]) -> list[str]:
    """`languages` as stored ids, once each, less any the console doesn't have."""
    folded = dict.fromkeys(str(lang).strip().lower() for lang in languages)
    return [lang for lang in folded if lang in CODING_LANGUAGES]


def names(languages: Iterable[str]) -> str:
    """The languages as people read them: `Python, Java and C#`."""
    shown = [LANGUAGE_NAMES.get(lang, lang) for lang in languages]
    if len(shown) < 2:
        return "".join(shown)
    return f"{', '.join(shown[:-1])} and {shown[-1]}"


def skill_languages(skill: str | None) -> tuple[str, ...]:
    """The languages `skill` is written in; empty when it isn't tied to any."""
    return _BY_SKILL.get(fold(skill), ()) if skill else ()


def is_query(text: str, skill: str | None = None) -> bool:
    """Whether the question asks for a database query rather than a function."""
    if _QUERY.search(text):
        return True
    return skill_languages(skill) == ("sql",) and not _FUNCTION.search(text)


def suited(
    languages: Sequence[str], *, text: str = "", skill: str | None = None, query: bool | None = None
) -> list[str]:
    """Those of `languages` the question can sensibly be answered in, in the order given; empty
    when none is. `query` says what the question asks for when that is known; otherwise its
    words and its skill do. With neither words nor a skill nothing is known, so all are kept."""
    known = supported(languages)
    if query is None:
        if not text and not skill:
            return known
        query = is_query(text, skill)
    if query:
        return [lang for lang in known if lang == "sql"]
    general = [lang for lang in known if lang != "sql"]
    own = [lang for lang in general if lang in skill_languages(skill)]
    return own or general


def offer(
    own: Iterable[object], chosen: Iterable[object], *, text: str = "", skill: str | None = None
) -> list[str]:
    """The languages a question is offered in: its own that the recruiter chose, else its own
    (it can't be answered in any other); for a question that names none, the chosen ones that
    suit it, else any that suit it. Never empty."""
    mine, wanted = supported(own), supported(chosen)
    if mine:
        return [lang for lang in mine if lang in wanted] or mine
    return (
        suited(wanted, text=text, skill=skill)
        or suited(CODING_LANGUAGES, text=text, skill=skill)
        or list(CODING_LANGUAGES)
    )
