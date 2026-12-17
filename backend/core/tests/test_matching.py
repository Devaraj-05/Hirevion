"""The hybrid matching engine's deterministic parts (C8-38, ADR-0096): the passages a resume and a
job are cut into, skill matching against the evidence index, and experience relevance."""

from datetime import date
from typing import Any

import pytest

from hirevion_core.candidates.intelligence import compute
from hirevion_core.jobs.taxonomy_data import curated_relations
from hirevion_core.models import Job, JobSkill
from hirevion_core.screening.matching import (
    SkillCriterion,
    experience_relevance,
    match_skills,
    needs_judgement,
    relations_from,
)
from hirevion_core.screening.passages import job_passages, resume_passages

AS_OF = date(2026, 12, 1)
RELATIONS = relations_from(curated_relations())


def job(title: str, start: str, end: str, *technologies: str, **more: Any) -> dict[str, Any]:
    return {
        "company": "Acme",
        "title": title,
        "start": start,
        "end": end,
        "quote": f"{title}, Acme ({start} - {end})",
        "technologies": list(technologies),
        "technologies_quote": ", ".join(technologies) or None,
        **more,
    }


def intelligence(**profile: Any) -> dict[str, Any]:
    profile.setdefault("positions", [])
    return compute(profile, as_of=AS_OF)


def matched(name: str, **settings: Any) -> SkillCriterion:
    return SkillCriterion(name, **settings)


def one(criterion: SkillCriterion, **profile: Any) -> dict[str, Any]:
    [record] = match_skills([criterion], intelligence(**profile)["skills"], RELATIONS)
    return record


# Passages


def test_a_resume_is_cut_into_its_summary_jobs_and_projects_in_its_own_words() -> None:
    profile = {
        "summary": {"value": "Backend engineer", "quote": "Backend engineer for payments"},
        "positions": [
            {
                **job("Backend Engineer", "2021-01", "2024-12", "Python", "Kafka"),
                "page": 1,
                "section": "experience",
                "responsibilities": [{"text": "x", "quote": "Built the UPI payments gateway"}],
                "achievements": [{"text": "y", "quote": "Cut settlement time by 40%"}],
            }
        ],
        "projects": [
            {
                "name": "Ledger",
                "quote": "Ledger: a double-entry ledger in Go",
                "technologies_quote": "Go, PostgreSQL",
                "page": 2,
            }
        ],
    }
    cut = resume_passages(profile)
    assert [(p.kind, p.ordinal, p.page) for p in cut] == [
        ("summary", 0, None),
        ("position", 0, 1),
        ("project", 0, 2),
    ]
    assert cut[1].text.splitlines() == [
        "Backend Engineer, Acme (2021-01 - 2024-12)",
        "Built the UPI payments gateway",
        "Cut settlement time by 40%",
        "Python, Kafka",
    ]
    assert cut[1].section == "experience"
    assert cut[2].text == "Ledger: a double-entry ledger in Go\nGo, PostgreSQL"


def test_a_job_is_cut_into_its_title_responsibilities_skills_and_domain() -> None:
    posting = Job(
        title="Backend Engineer",
        alternative_titles=["API Engineer"],
        responsibilities=["Design payment APIs", "Run Kafka in production"],
        domain=["Payments"],
        industry="Fintech",
    )
    skills = [
        JobSkill(position=0, name="Python", quote="Strong Python"),
        JobSkill(position=1, name="Kafka", quote=None),
    ]
    cut = job_passages(posting, skills)
    assert [(p.kind, p.ordinal, p.text) for p in cut] == [
        ("title", 0, "Backend Engineer / API Engineer"),
        ("responsibility", 0, "Design payment APIs"),
        ("responsibility", 1, "Run Kafka in production"),
        ("skill", 0, "Python: Strong Python"),
        ("skill", 1, "Kafka"),
        ("domain", 0, "Payments; Fintech"),
    ]


# Skills: the deterministic matrix


@pytest.mark.parametrize(
    ("wanted", "used", "match", "via"),
    [
        ("Kubernetes", "K8s", "direct", "Kubernetes"),  # an alias is the same skill
        ("REST", "RESTful web services", "direct", "REST"),  # the owner's synonyms
        ("React", "Next.js", "related", "Next.js"),  # implies: weaker, kept apart
        ("Java", "JavaScript", "none", None),
        ("React", "Angular", "none", None),
        ("PostgreSQL", "MongoDB", "none", None),
        ("AWS", "Azure", "none", None),
    ],
)
def test_the_deterministic_matrix(wanted: str, used: str, match: str, via: str | None) -> None:
    record = one(matched(wanted), positions=[job("Engineer", "2021-01", "2024-12", used)])
    assert (record["match"], record["via"]) == (match, via)


def test_an_alternative_the_job_accepts_matches_and_relations_keep_their_kind() -> None:
    azure = {"positions": [job("Engineer", "2021-01", "2024-12", "Azure")]}
    record = one(matched("AWS", alternatives=("Azure",)), **azure)
    assert (record["match"], record["via"], record["status"]) == (
        "alternative",
        "Microsoft Azure",
        "match",
    )
    related = one(matched("React"), positions=[job("Engineer", "2021-01", "2024-12", "Next.js")])
    assert (related["relation"], related["status"]) == ("implies", "partial")


def test_a_skill_counts_once_however_often_it_is_written() -> None:
    positions = [
        job("Engineer", "2019-01", "2020-12", "Python"),
        job("Engineer", "2020-07", "2022-12", "Python"),  # overlaps: its months count once
    ]
    skills = [{"name": "Python", "quote": "Python"}, {"name": "Python", "quote": "Python 3"}]
    records = match_skills(
        [matched("Python"), matched("python")],
        intelligence(positions=positions, skills=skills)["skills"],
        RELATIONS,
    )
    assert len(records) == 1
    [record] = records
    assert (record["match"], record["level"], record["months"]) == ("direct", "professional", 48)
    assert record["positions"] == [0, 1]
    assert len(record["evidence"]) <= 3


def test_evidence_and_years_below_what_the_skill_asks_make_a_partial_match() -> None:
    listed = {"skills": [{"name": "Kubernetes", "quote": "Skills: Kubernetes"}]}
    weak = one(matched("Kubernetes", min_evidence="professional"), **listed)
    assert (weak["level"], weak["meets_evidence"], weak["status"]) == (
        "mentioned",
        False,
        "partial",
    )
    short = one(matched("Go", min_years=5), positions=[job("Engineer", "2023-01", "2024-12", "Go")])
    assert (short["months"], short["meets_years"], short["status"]) == (24, False, "partial")
    enough = one(
        matched("Go", min_years=2), positions=[job("Engineer", "2023-01", "2024-12", "Go")]
    )
    assert (enough["meets_years"], enough["status"]) == (True, "match")


def test_what_rules_cannot_settle_goes_to_the_llm() -> None:
    positions = [job("Engineer", "2021-01", "2024-12", "Python", "Next.js")]
    records = match_skills(
        [
            matched("Python"),
            matched("React"),
            matched("Terraform"),
            matched("Communication", kind="soft"),
        ],
        intelligence(positions=positions)["skills"],
        RELATIONS,
    )
    assert [(r["name"], r["status"], needs_judgement(r)) for r in records] == [
        ("Python", "match", False),
        ("React", "partial", True),
        ("Terraform", "no_match", True),
        ("Communication", "unknown", True),
    ]


# Experience relevance


POSITIONS = [
    job("Backend Engineer", "2021-01", "2024-12", "Python"),
    job("Support Engineer", "2018-01", "2020-12", "Excel"),
    job("Payments Engineer", "2020-06", "2021-06"),
    job("Software Intern", "2017-06", "2017-12", "Python", employment_type="internship"),
]


def relevance(**more: Any) -> dict[str, Any]:
    known = intelligence(positions=POSITIONS)
    skills = match_skills([matched("Python")], known["skills"], RELATIONS)
    verdicts = [
        {
            "kind": "responsibility",
            "status": "match",
            "evidence": [{"kind": "position", "ordinal": 2}],
        },
        {
            "kind": "responsibility",
            "status": "no_match",
            "evidence": [{"kind": "position", "ordinal": 1}],
        },
    ]
    return experience_relevance(
        known,
        skills,
        verdicts,
        {0: 0.91, 1: 0.2, 2: 0.64},
        **{"seniority": "senior", **more},
    )


def test_relevant_months_are_the_jobs_showing_a_must_have_or_a_matched_responsibility() -> None:
    found = relevance()
    # Backend (2021-01..2024-12) and Payments (2020-06..2021-06) overlap: 2020-06..2024-12.
    assert (found["relevant_months"], found["total_months"]) == (55, 84)
    assert found["relevant_positions"] == [0, 2]
    assert found["reasons"] == {"0": ["must-have skill"], "2": ["responsibility"]}
    assert (found["last_relevant"], found["months_since_relevant"]) == ("2024-12", 24)
    assert found["title_similarity"] == {"0": 0.91, "1": 0.2, "2": 0.64}
    assert found["best_title_similarity"] == 0.91


def test_seniority_comes_from_the_latest_title_or_else_the_years() -> None:
    by_years = relevance()["seniority"]
    assert by_years == {
        "job": "senior",
        "candidate": "senior",
        "from": "years",
        "alignment": "aligned",
    }
    lead = relevance(seniority="lead")["seniority"]
    assert (lead["candidate"], lead["alignment"]) == ("senior", "below")
    known = intelligence(positions=[job("Senior Backend Engineer", "2023-01", "2024-12", "Python")])
    titles = {0: "Senior Backend Engineer"}
    titled = experience_relevance(known, [], [], {}, titles=titles, seniority="mid")["seniority"]
    assert (titled["candidate"], titled["from"], titled["alignment"]) == (
        "senior",
        "title",
        "above",
    )
    assert (
        experience_relevance(known, [], [], {}, titles=titles, seniority=None)["seniority"] is None
    )
