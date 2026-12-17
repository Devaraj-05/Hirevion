"""The eligibility engine (C8-37, ADR-0095): each requirement and gate skill checked against what
the resume shows, the overall status, the keys, verifications laid over a result, and knock-outs."""

from datetime import date
from typing import Any

import pytest

from hirevion_core.candidates.intelligence import compute
from hirevion_core.screening.eligibility import (
    Criteria,
    Facts,
    Gate,
    Requirement,
    Verification,
    assess,
    effective,
    knockouts,
)

AS_OF = date(2026, 12, 1)


def quoted(value: str) -> dict[str, Any]:
    return {"value": value, "quote": value, "page": 1, "section": None}


def job(start: str | None, end: str | None, **more: Any) -> dict[str, Any]:
    return {
        "company": "Acme",
        "title": "Engineer",
        "start": start,
        "end": end,
        "quote": "x",
        **more,
    }


def facts(text: str = "", **profile: Any) -> Facts:
    profile.setdefault("positions", [])
    return Facts(profile, compute(profile, as_of=AS_OF), text)


def check(requirement: Requirement, given: Facts | None, **criteria: Any) -> dict[str, Any]:
    [item] = assess(Criteria(requirements=[requirement], **criteria), given)["items"]
    return item


def gate(given: Facts, name: str, **settings: Any) -> dict[str, Any]:
    [item] = assess(Criteria(gates=[Gate(name, **settings)]), given)["items"]
    return item


def outcome(item: dict[str, Any]) -> tuple[str, str]:
    return item["status"], item["code"]


# Experience

EXPERIENCE = Requirement("experience", "At least 5 years of experience", mandatory=True)


def test_experience_at_the_minimum_passes() -> None:
    item = check(EXPERIENCE, facts(positions=[job("2019-01", "2024-12")]), experience_min=5)
    assert outcome(item) == ("pass", "enough")
    assert "6 years" in item["reason"]


def test_approximate_dates_straddling_the_minimum_need_review() -> None:
    # "2015 - 2020" is at least 4 years 2 months and at most 6 years.
    item = check(EXPERIENCE, facts(positions=[job("2015", "2020")]), experience_min=5)
    assert outcome(item) == ("needs_review", "uncertain")


def test_too_little_experience_fails_and_internships_are_named_apart() -> None:
    positions = [
        job("2023-01", "2024-12"),
        job("2022-01", "2022-06", title="Software Intern", employment_type="internship"),
    ]
    item = check(EXPERIENCE, facts(positions=positions), experience_min=5)
    assert outcome(item) == ("fail", "below")
    assert "2 years" in item["reason"] and "internships" in item["reason"]


def test_a_job_without_dates_or_a_larger_stated_total_needs_review() -> None:
    undated = facts(positions=[job("2023-01", "2024-12"), job(None, "2022")])
    assert outcome(check(EXPERIENCE, undated, experience_min=5)) == ("needs_review", "undated")
    stated = facts(positions=[job("2023-01", "2024-12")], total_experience_years=8)
    assert outcome(check(EXPERIENCE, stated, experience_min=5)) == ("needs_review", "stated")


def test_no_work_listed_is_absent_and_if_absent_decides() -> None:
    assert outcome(check(EXPERIENCE, facts(), experience_min=5)) == ("unknown", "absent")
    # A stated total alone is the parse's reading, not evidence: never a failure.
    only_stated = facts(total_experience_years=2)
    assert outcome(check(EXPERIENCE, only_stated, experience_min=5)) == ("needs_review", "stated")
    strict = Requirement("experience", "At least 5 years", mandatory=True, if_absent="fail")
    assert outcome(check(strict, facts(), experience_min=5)) == ("fail", "absent")


def test_a_job_with_no_minimum_passes() -> None:
    assert outcome(check(EXPERIENCE, facts())) == ("pass", "no-minimum")


# Education


def degree(**fields: Any) -> dict[str, Any]:
    return {"institution": "Pune University", "quote": "B.Tech", **fields}


BACHELOR_CS = Requirement(
    "education",
    "Bachelor's degree in Computer Science",
    {"level": "bachelor", "fields": ["Computer Science"]},
    mandatory=True,
)


def test_a_degree_at_the_level_and_in_the_field_passes() -> None:
    given = facts(education=[degree(degree="B.Tech", field="Computer Science", level="bachelor")])
    assert outcome(check(BACHELOR_CS, given)) == ("pass", "met")


def test_the_level_is_read_from_the_degree_and_abbreviations_are_understood() -> None:
    given = facts(education=[degree(degree="M.Sc.", field="CSE", level=None)])
    assert outcome(check(BACHELOR_CS, given)) == ("pass", "met")


def test_a_lower_level_fails_unless_the_job_accepts_an_equivalent() -> None:
    given = facts(education=[degree(degree="Diploma", field="Computer Science", level="diploma")])
    assert outcome(check(BACHELOR_CS, given)) == ("fail", "level-below")
    lenient = Requirement(
        "education",
        "Bachelor's degree or equivalent experience",
        {"level": "bachelor"},
        mandatory=True,
    )
    assert outcome(check(lenient, given)) == ("needs_review", "equivalent")


def test_another_field_or_a_degree_in_progress_needs_review() -> None:
    other = facts(education=[degree(degree="B.E.", field="Mechanical", level="bachelor")])
    assert outcome(check(BACHELOR_CS, other)) == ("needs_review", "field-differs")
    ongoing = facts(
        education=[
            degree(degree="B.Tech", field="Computer Science", level="bachelor", status="ongoing")
        ]
    )
    assert outcome(check(BACHELOR_CS, ongoing)) == ("needs_review", "ongoing")
    graduating = facts(
        education=[degree(degree="B.Tech", field="Computer Science", level=None, end="2027")]
    )
    assert outcome(check(BACHELOR_CS, graduating)) == ("needs_review", "ongoing")


def test_an_unclear_level_needs_review_and_no_education_is_absent() -> None:
    unclear = facts(education=[degree(degree="Graduate", field="Computer Science", level=None)])
    assert outcome(check(BACHELOR_CS, unclear)) == ("needs_review", "level-unclear")
    assert outcome(check(BACHELOR_CS, facts())) == ("unknown", "absent")


# Certifications


def certification(name: str) -> Requirement:
    return Requirement("certification", name, {"name": name}, mandatory=True)


def holding(*names: str, issuer: str | None = None) -> Facts:
    return facts(certifications=[{"name": n, "issuer": issuer, "quote": n} for n in names])


@pytest.mark.parametrize(
    ("wanted", "held", "issuer"),
    [
        (
            "AWS Certified Solutions Architect",
            "AWS Certified Solutions Architect \u2013 Associate",
            None,
        ),
        ("PMP", "Project Management Professional (PMP)", None),
        ("Project Management Professional", "PMP", None),
        ("Certified Kubernetes Administrator", "CKA", None),
        ("AWS Developer", "Certified Developer \u2013 Associate", "Amazon Web Services"),
    ],
)
def test_a_certification_is_found_by_name_acronym_or_issuer(
    wanted: str, held: str, issuer: str | None
) -> None:
    item = check(certification(wanted), holding(held, issuer=issuer))
    assert outcome(item) == ("pass", "found")
    assert item["quote"] == held


def test_a_similar_certification_needs_review_and_a_missing_one_is_absent() -> None:
    similar = check(
        certification("AWS Solutions Architect Professional"),
        holding("AWS Solutions Architect Associate"),
    )
    assert outcome(similar) == ("needs_review", "similar")
    assert outcome(check(certification("CISSP"), holding("CCNA"))) == ("unknown", "absent")


# Location and relocation

ON_SITE = Requirement("location", "Based in Bengaluru", mandatory=True)


def based(place: str | None, text: str = "", **more: Any) -> Facts:
    return facts(text, location=quoted(place) if place else None, **more)


def test_a_remote_job_passes_anyone() -> None:
    assert outcome(check(ON_SITE, based("Chennai"), work_model="remote")) == ("pass", "remote")


def test_the_same_place_under_another_name_or_a_city_in_the_country_passes() -> None:
    item = check(ON_SITE, based("Bangalore, Karnataka"), location="Bengaluru, India")
    assert outcome(item) == ("pass", "in-place")
    india = Requirement("location", "Based in India", {"places": ["India"]}, mandatory=True)
    assert outcome(check(india, based("Pune, Maharashtra"))) == ("pass", "in-place")


def test_elsewhere_needs_review_unless_the_candidate_will_relocate() -> None:
    elsewhere = check(ON_SITE, based("Chennai"), location="Bengaluru")
    assert outcome(elsewhere) == ("needs_review", "elsewhere")
    moving = check(ON_SITE, based("Chennai", "Open to relocation."), location="Bengaluru")
    assert outcome(moving) == ("pass", "relocating")
    assert moving["quote"] == "Open to relocation."


def test_no_place_is_unknown_and_two_places_need_review() -> None:
    assert outcome(check(ON_SITE, based(None), location="Bengaluru")) == ("unknown", "absent")
    two = based(
        "Pune",
        field_status={"location": "ambiguous"},
        alternatives={"location": ["Mumbai"]},
    )
    assert outcome(check(ON_SITE, two, location="Bengaluru")) == ("needs_review", "ambiguous")


RELOCATION = Requirement("relocation", "Willing to relocate to Pune", mandatory=True)


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (based("Pune"), ("pass", "in-place")),
        (based("Delhi", "Willing to relocate anywhere in India"), ("pass", "relocating")),
        (based("Delhi", "Not willing to relocate."), ("needs_review", "declined")),
        (based("Delhi", "Relocation: No"), ("needs_review", "declined")),
        (based("Delhi"), ("unknown", "absent")),
    ],
)
def test_relocation(given: Facts, expected: tuple[str, str]) -> None:
    assert outcome(check(RELOCATION, given, location="Pune")) == expected


# Work authorisation


def authorised(country: str | None = "United States", statement: str = "") -> Requirement:
    return Requirement(
        "work_authorization",
        statement or "Authorised to work in the country",
        {"country": country} if country else {},
        mandatory=True,
    )


def test_an_explicit_right_to_work_in_the_country_passes() -> None:
    item = check(authorised(), facts("Summary\nAuthorized to work in the United States.\n"))
    assert outcome(item) == ("pass", "stated")
    assert item["quote"] == "Authorized to work in the United States."
    item = check(authorised("USA"), facts("Eligible to work in the U.S. without restrictions"))
    assert outcome(item) == ("pass", "stated")


def test_the_country_is_read_from_the_statement() -> None:
    requirement = authorised(None, "Must be authorized to work in the UK")
    item = check(requirement, facts("Right to work in the United Kingdom"))
    assert outcome(item) == ("pass", "stated")


def test_sponsorship_a_visa_or_another_country_needs_review() -> None:
    needs = check(authorised(), facts("Will require H-1B visa sponsorship"))
    assert outcome(needs) == ("needs_review", "unclear")
    elsewhere = check(authorised("Germany"), facts("Authorised to work in the UK"))
    assert outcome(elsewhere) == ("needs_review", "other-country")


def test_nationality_or_citizenship_is_never_read_as_a_right_to_work() -> None:
    given = facts("Nationality: Indian\nCitizenship: Indian citizen\n")
    assert outcome(check(authorised("India"), given)) == ("unknown", "absent")


# Languages


def speaking(*entries: tuple[str, str]) -> Facts:
    return facts(languages=[{"name": name, "quote": quote} for name, quote in entries])


def test_a_listed_language_at_the_level_passes() -> None:
    german_b2 = Requirement("language", "German, B2", {"language": "German", "level": "B2"})
    assert outcome(check(german_b2, speaking(("German", "German (C1)")))) == ("pass", "listed")
    german_c2 = Requirement("language", "German, C2", {"language": "German", "level": "C2"})
    assert outcome(check(german_c2, speaking(("German", "German (C1)")))) == (
        "needs_review",
        "level-below",
    )
    assert outcome(check(german_b2, speaking(("German", "German")))) == (
        "needs_review",
        "level-unstated",
    )


def test_the_language_and_level_are_read_from_the_statement() -> None:
    fluent = Requirement("language", "Fluent English is a must", mandatory=True)
    assert outcome(check(fluent, speaking(("English", "English - Fluent")))) == ("pass", "listed")
    assert outcome(check(fluent, speaking(("English", "English (basic)")))) == (
        "needs_review",
        "level-below",
    )
    assert outcome(check(fluent, speaking(("Hindi", "Hindi")))) == ("unknown", "absent")


# Custom requirements


def test_custom_requirements_wait_for_a_recruiter_unless_the_resume_says() -> None:
    other = Requirement("custom", "Security clearance", {"topic": "other"}, mandatory=True)
    assert outcome(check(other, facts("Holds a clearance"))) == ("unknown", "absent")
    travel = Requirement("custom", "Travel up to 50%", {"topic": "travel"}, mandatory=True)
    assert outcome(check(travel, facts("Willing to travel up to 50%"))) == ("pass", "stated")
    shifts = Requirement("custom", "Rotational shifts", {"topic": "shift"}, mandatory=True)
    assert outcome(check(shifts, facts("Open to rotational shifts"))) == ("pass", "stated")
    assert outcome(check(shifts, facts("Unable to work night shifts"))) == (
        "needs_review",
        "declined",
    )


# Gate skills


def at_work(*names: str, start: str = "2020-01", **more: Any) -> dict[str, Any]:
    return job(
        start, "2024-12", technologies=list(names), technologies_quote=", ".join(names), **more
    )


def test_a_gate_skill_used_at_work_passes() -> None:
    item = gate(facts(positions=[at_work("Kubernetes")]), "Kubernetes", min_evidence="professional")
    assert outcome(item) == ("pass", "professional")
    assert item["kind"] == "skill" and item["quote"] == "Kubernetes"


def test_weaker_evidence_than_the_gate_asks_needs_review() -> None:
    listed = facts(skills=[{"name": "Kubernetes", "quote": "Skills: Kubernetes"}])
    weak = gate(listed, "Kubernetes", min_evidence="professional")
    assert outcome(weak) == ("needs_review", "weak-evidence")
    assert outcome(gate(listed, "Kubernetes")) == ("pass", "mentioned")


def test_a_missing_gate_skill_fails_and_java_is_not_javascript() -> None:
    given = facts(positions=[at_work("JavaScript")])
    assert outcome(gate(given, "Java")) == ("fail", "missing")


def test_a_related_skill_needs_review_and_an_accepted_alternative_passes() -> None:
    assert outcome(gate(facts(positions=[at_work("Next.js")]), "React")) == (
        "needs_review",
        "related",
    )
    azure = facts(positions=[at_work("Azure")])
    assert outcome(gate(azure, "AWS")) == ("fail", "missing")
    assert outcome(gate(azure, "AWS", alternatives=("Azure",))) == ("pass", "alternative")


def test_another_spelling_is_the_same_skill() -> None:
    assert outcome(gate(facts(positions=[at_work("JavaScript")]), "JS")) == (
        "pass",
        "professional",
    )


def test_a_gate_skill_only_in_the_text_needs_review_and_a_soft_skill_is_never_failed() -> None:
    text = "Experience\nBuilt trading tools on Murex for treasury desks.\n"
    item = gate(facts(text), "Murex")
    assert outcome(item) == ("needs_review", "in-text")
    assert item["quote"] == "Built trading tools on Murex for treasury desks."
    assert outcome(gate(facts(), "Stakeholder management", soft=True)) == ("unknown", "absent")


def test_too_few_years_with_a_gate_skill_need_review() -> None:
    given = facts(positions=[at_work("Go", start="2023-01")])
    assert outcome(gate(given, "Go", min_years=5)) == ("needs_review", "years")
    assert outcome(gate(given, "Go", min_years=1)) == ("pass", "professional")


# The overall status


def gated(on_fail: str = "not_eligible", *, mandatory: bool = True) -> Requirement:
    return Requirement(
        "certification",
        "CISSP",
        {"name": "CISSP"},
        mandatory=mandatory,
        on_fail=on_fail,
        if_absent="fail",
    )


@pytest.mark.parametrize(
    ("requirement", "expected"),
    [
        (gated(), "fail"),
        (gated("review"), "needs_review"),
        (gated("flag"), "pass"),
        (gated(mandatory=False), "pass"),
    ],
)
def test_only_a_failed_not_eligible_gate_makes_a_candidate_not_eligible(
    requirement: Requirement, expected: str
) -> None:
    result = assess(Criteria(requirements=[requirement]), facts())
    assert result["items"][0]["status"] == "fail"
    assert result["status"] == expected


def test_a_gate_not_yet_known_needs_review_and_no_gates_pass() -> None:
    unknown = Requirement("custom", "Clearance", {"topic": "other"}, mandatory=True)
    assert assess(Criteria(requirements=[unknown]), facts())["status"] == "needs_review"
    assert assess(Criteria(), facts()) == {"version": 1, "status": "pass", "items": []}


def test_an_unread_resume_is_never_a_failure() -> None:
    criteria = Criteria(
        requirements=[gated(), EXPERIENCE],
        gates=[Gate("Python")],
        experience_min=5,
    )
    result = assess(criteria, None)
    assert {(item["status"], item["code"]) for item in result["items"]} == {("unknown", "unread")}
    assert result["status"] == "needs_review"


# Keys, verifications and knock-outs


def test_keys_follow_what_is_checked() -> None:
    def key(requirement: Requirement, **criteria: Any) -> str:
        return str(check(requirement, facts(), **criteria)["key"])

    assert key(EXPERIENCE, experience_min=5) == key(EXPERIENCE, experience_min=5)
    assert key(EXPERIENCE, experience_min=5) != key(EXPERIENCE, experience_min=6)
    assert key(certification("CISSP")) != key(certification("CISM"))
    # A policy is not what is checked: a verification still holds when it changes.
    assert key(gated()) == key(gated("review"))
    twice = assess(Criteria(requirements=[gated(), gated()]), facts())
    assert len(twice["items"]) == 1
    skill = gate(facts(), "Python")["key"]
    assert skill.startswith("s-") and skill != gate(facts(), "Python", min_years=3)["key"]


def test_a_verification_overrides_the_resume_and_the_overall_follows() -> None:
    stored = assess(Criteria(gates=[Gate("Kubernetes")]), facts())
    [item] = stored["items"]
    assert (stored["status"], knockouts(stored)) == ("fail", ["Kubernetes: Not on the resume"])

    verified = Verification("pass", "Ran our clusters for two years", "user-1", "2026-12-17")
    view = effective(stored, {item["key"]: verified, "s-unknown": verified})
    assert view is not None
    [shown] = view["items"]
    assert (shown["status"], shown["assessed"], shown["reason"]) == (
        "pass",
        "fail",
        "Not on the resume",
    )
    assert shown["verification"] == {
        "status": "pass",
        "reason": "Ran our clusters for two years",
        "verified_by": "user-1",
        "verified_at": "2026-12-17",
    }
    assert (view["status"], knockouts(view)) == ("pass", [])
    assert effective(stored, {})["items"][0]["verification"] is None  # type: ignore[index]
    assert effective(None, {item["key"]: verified}) is None
