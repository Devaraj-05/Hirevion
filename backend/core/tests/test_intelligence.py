"""The resume intelligence (C8-36, ADR-0094): dates read, experience counted in months, and each
skill's evidence found and graded, deterministically and with no AI."""

from datetime import date
from typing import Any

import pytest

from hirevion_core.candidates.intelligence import INTELLIGENCE_VERSION, compute, parse_month

AS_OF = date(2026, 12, 17)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2019-03", ("2019-03", "2019-03")),
        ("2019/3", ("2019-03", "2019-03")),
        ("03/2019", ("2019-03", "2019-03")),
        ("3-2019", ("2019-03", "2019-03")),
        ("2019-03-15", ("2019-03", "2019-03")),
        ("Mar 2019", ("2019-03", "2019-03")),
        ("March 2019", ("2019-03", "2019-03")),
        ("Sept. 2019", ("2019-09", "2019-09")),
        ("Mar '19", ("2019-03", "2019-03")),
        ("2019", ("2019-01", "2019-12")),
        ("Summer 2017", ("2017-06", "2017-08")),
        ("Q3 2019", ("2019-07", "2019-09")),
        ("Present", ("2026-12", "2026-12")),
        ("till date", ("2026-12", "2026-12")),
        ("Current", ("2026-12", "2026-12")),
    ],
)
def test_dates_are_read(value: str, expected: tuple[str, str]) -> None:
    span = parse_month(value, as_of=AS_OF)
    assert span is not None
    assert span.labels == expected


@pytest.mark.parametrize("value", [None, "", "soon", "13/2019", "1890", "Marchember 2019"])
def test_what_isnt_a_date_is_none(value: str | None) -> None:
    assert parse_month(value, as_of=AS_OF) is None


def job(
    start: str | None,
    end: str | None = None,
    *,
    current: bool = False,
    kind: str | None = None,
    company: str = "Acme",
    title: str = "Engineer",
    **more: Any,
) -> dict[str, Any]:
    return {
        "company": company,
        "title": title,
        "start": start,
        "end": end,
        "current": current,
        "employment_type": kind,
        "quote": f"{title}, {company}",
        "section": "experience",
        "page": 1,
        "responsibilities": [],
        "achievements": [],
        "technologies": [],
        "technologies_quote": None,
        **more,
    }


def experience(*positions: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = compute({"positions": list(positions)}, as_of=AS_OF)["experience"]
    return result


def test_overlapping_jobs_count_once() -> None:
    found = experience(
        job("2019-01", "2020-12", company="A"), job("2020-07", "2021-06", company="B")
    )
    assert found["professional"] == {"estimate": 30, "min": 30, "max": 30}
    assert (found["first"], found["last"]) == ("2019-01", "2021-06")


def test_ongoing_work_counts_to_the_upload() -> None:
    for position in (job("2021-03", current=True), job("Mar 2021", "Present")):
        found = experience(position)
        assert found["professional"]["estimate"] == 70  # March 2021 to December 2026
        assert found["current_months"] == 70


def test_internships_are_kept_apart() -> None:
    found = experience(
        job("2019-07", "2020-06"), job("2018-05", "2018-07", kind="internship", title="Intern")
    )
    assert found["professional"]["estimate"] == 12
    assert found["internship"]["estimate"] == 3
    # A title or an internships section says so too.
    for position in (
        job("2018-05", "2018-07", title="Software Intern"),
        job("2018-05", "2018-07", section="internships"),
    ):
        found = experience(position)
        assert (found["professional"]["estimate"], found["internship"]["estimate"]) == (0, 3)


def test_a_year_alone_is_uncertain() -> None:
    found = experience(job("2016", "2018"))
    assert found["professional"] == {"estimate": 25, "min": 14, "max": 36}
    [position] = found["positions"]
    assert (position["start"], position["end"], position["exact"]) == ("2016-06", "2018-06", False)


def test_gaps_are_listed_not_judged() -> None:
    found = experience(
        job("2019-09", "2021-12", company="B"),
        job("2017-01", "2018-12", company="A"),
        job("2022-03", current=True, company="C"),
    )
    # The two months early in 2022 are too short to list.
    assert found["gaps"] == [{"from": "2019-01", "to": "2019-08", "months": 8}]
    # Years alone can't show a gap for certain.
    assert experience(job("2016", "2017"), job("2018", "2019"))["gaps"] == []


def test_an_unknown_duration_is_flagged_not_counted() -> None:
    found = experience(job("2019-01"), job(None, "2020-01"), job("2021-05", "2020-01"))
    assert found["professional"]["estimate"] == 0
    assert found["unknown"] == [
        {"index": 0, "reason": "no-end"},
        {"index": 1, "reason": "no-start"},
        {"index": 2, "reason": "end-before-start"},
    ]


def test_current_tenure_runs_through_promotions() -> None:
    found = experience(
        job("2023-01", current=True, title="Senior Engineer"),
        job("2020-01", "2022-12"),
        job("2018-01", "2019-12", company="Globex"),
    )
    assert found["current_months"] == 84  # January 2020 to December 2026, all at Acme


def line(quote: str, section: str = "experience") -> dict[str, Any]:
    return {"text": quote, "quote": quote, "section": section, "page": 1}


PROFILE: dict[str, Any] = {
    "summary": {"value": "Backend engineer", "quote": "Backend engineer who runs Kubernetes"},
    "skills": [
        {"name": name, "years": None, "quote": "Java, Docker, C, Excel"}
        for name in ("Java", "Docker")
    ],
    "positions": [
        job(
            "2021-03",
            current=True,
            title="Senior Engineer",
            responsibilities=[line("Developed REST APIs in Java 17 with Spring Boot")],
            technologies=["Java", "Spring Boot", "PostgreSQL"],
            technologies_quote="Tech stack: Java, Spring Boot, PostgreSQL",
        ),
        job(
            "2018-07",
            "2021-02",
            company="Globex",
            responsibilities=[line("Built reporting services in Python 3.10 and JavaScript")],
            technologies=["Python"],
        ),
        job(
            "2017-05",
            "2017-07",
            kind="internship",
            company="Initech",
            title="Software Intern",
            responsibilities=[line("Wrote unit tests in JUnit", "internships")],
            technologies=["JUnit"],
        ),
    ],
    "projects": [
        {
            "name": "Expense Tracker",
            "quote": "Expense Tracker (academic, 2017)",
            "context": "academic",
            "start": "2017",
            "end": "2017",
            "technologies": ["React"],
            "technologies_quote": "Built with React and Node.js",
            "section": "projects",
            "page": 1,
        }
    ],
}


def skills(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {skill["name"]: skill for skill in compute(profile, as_of=AS_OF)["skills"]}


def test_it_is_versioned_and_dated() -> None:
    found = compute(PROFILE, as_of=AS_OF)
    assert (found["version"], found["as_of"]) == (INTELLIGENCE_VERSION, "2026-12-17")


def test_each_skill_has_its_best_evidence() -> None:
    found = skills(PROFILE)
    levels = {name: skill["level"] for name, skill in found.items()}
    assert levels["Java"] == levels["Spring Boot"] == levels["PostgreSQL"] == "professional"
    assert levels["Python"] == levels["JavaScript"] == "professional"
    assert levels["JUnit"] == "internship"
    # The project's own line names Node.js, though its list left it out.
    assert levels["React"] == levels["Node.js"] == "project"
    assert levels["Docker"] == levels["Kubernetes"] == levels["C"] == levels["Excel"] == "mentioned"
    # REST is named in the job's lines.
    assert levels["REST"] == "professional"


def test_months_and_last_use_come_from_the_jobs() -> None:
    found = skills(PROFILE)
    assert (found["Java"]["months"], found["Java"]["last_used"]) == (70, "2026-12")
    assert (found["Python"]["months"], found["Python"]["last_used"]) == (32, "2021-02")
    assert (found["JUnit"]["months"], found["JUnit"]["last_used"]) == (0, "2017-07")
    assert (found["React"]["months"], found["React"]["last_used"]) == (0, "2017-12")
    assert (found["Docker"]["months"], found["Docker"]["last_used"]) == (0, None)


def test_each_occurrence_says_where_it_is() -> None:
    java = skills(PROFILE)["Java"]
    assert {
        "level": "professional",
        "source": "positions",
        "index": 0,
        "field": "responsibilities",
        "quote": "Developed REST APIs in Java 17 with Spring Boot",
        "section": "experience",
        "page": 1,
    } in java["occurrences"]
    assert java["occurrences"][0]["level"] == "professional"
    assert java["occurrences"][-1]["source"] == "skills"


def mentioned(*quotes: str) -> set[str]:
    return set(skills({"achievements": [line(quote) for quote in quotes]}))


def test_java_is_not_javascript() -> None:
    found = mentioned("Front end in JavaScript")
    assert "JavaScript" in found
    assert "Java" not in found


def test_a_letter_counts_only_in_a_list_of_skills() -> None:
    assert "C" not in mentioned("Scored grade C in maths")
    assert {"C", "C++"} <= mentioned("Wrote drivers in C and C++")
    assert {"Python", "Go", "Rust"} <= mentioned("Services in Python, Go and Rust")
    assert "Go" not in mentioned("Go live was in March")


def test_a_case_term_counts_only_written_so() -> None:
    assert "REST" in mentioned("Designed REST endpoints")
    assert "REST" not in mentioned("Mentored the rest of the team")
    assert "UI design" not in mentioned("The ui looked dated")


def test_a_word_counts_written_as_a_skill_and_mid_sentence() -> None:
    assert "Spring Framework" in mentioned("Built services on Spring and Kafka")
    assert "Spring Framework" not in mentioned("Spring 2019 hiring drive")
    assert "Excel" in mentioned("Monthly reports in Excel")
    assert "Excel" not in mentioned("Helped juniors excel at testing")


def test_versions_in_prose_still_name_the_skill() -> None:
    assert {"Python", "Java", "C++"} <= mentioned("Moved Python3 jobs, Java8 services and C++17")


def test_listed_names_are_resolved_and_unknown_ones_kept() -> None:
    profile = {
        "positions": [
            job(
                "2020-01",
                "2020-12",
                technologies=["golang", "Temporal"],
                technologies_quote="Stack: golang, Temporal",
            )
        ]
    }
    found = skills(profile)
    assert found["Go"]["level"] == "professional"
    assert found["Temporal"]["skill_id"] is None
