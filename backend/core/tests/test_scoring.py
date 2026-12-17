"""Scoring (C8-39, ADR-0097): evidence-backed credits, the six categories with their weights and
contributions, categories with nothing to judge left out, the match category, and the lines a
recruiter reads."""

from typing import Any

import pytest

from hirevion_core.screening.config import built_in
from hirevion_core.screening.scoring import SCORING_VERSION, credit, score, summary_lines

SETTINGS = built_in()


def skill(name: str, status: str = "match", **more: Any) -> dict[str, Any]:
    return {
        "key": name.lower(),
        "name": name,
        "importance": "required",
        "kind": "technical",
        "weight": 1,
        "min_years": None,
        "match": "direct" if status in ("match", "partial") else "none",
        "via": name,
        "relation": None,
        "level": "professional",
        "months": 36,
        "last_used": "2026-06",
        "meets_evidence": True,
        "meets_years": True,
        "status": status,
        "source": "rules",
        "verdict": None,
        **more,
    }


def judged(kind: str, status: str, ordinal: int | None = None, **more: Any) -> dict[str, Any]:
    return {
        "id": "C1",
        "kind": kind,
        "ordinal": ordinal,
        "text": f"{kind} {ordinal}",
        "status": status,
        "level": "professional" if status in ("match", "partial") else None,
        "evidence": [{"kind": "position", "ordinal": 0}] if status in ("match", "partial") else [],
        "review": False,
        "flags": [],
        **more,
    }


def matching(
    skills: list[dict[str, Any]] | None = None,
    criteria: list[dict[str, Any]] | None = None,
    **experience: Any,
) -> dict[str, Any]:
    return {
        "version": 1,
        "as_of": "2026-12-01",
        "skills": skills or [],
        "criteria": criteria or [],
        "experience": {
            "relevant_months": 48,
            "total_months": 60,
            "best_title_similarity": 0.8,
            "seniority": None,
            **experience,
        },
        "warnings": [],
    }


def scored(record: dict[str, Any], **more: Any) -> dict[str, Any]:
    return score(record, None, experience_min=4, settings=SETTINGS, **more)


# Credits


@pytest.mark.parametrize(
    ("level", "expected"),
    [("professional", 1.0), ("internship", 0.85), ("project", 0.7), ("mentioned", 0.35)],
)
def test_a_credit_starts_from_the_evidence_level(level: str, expected: float) -> None:
    assert credit(skill("Python", level=level), SETTINGS.credits, now=24323) == expected


def test_too_little_evidence_or_too_few_years_count_less() -> None:
    below = skill("Python", "partial", level="project", meets_evidence=False)
    assert credit(below, SETTINGS.credits, now=24323) == 0.5
    short = skill("Go", "partial", months=24, min_years=5, meets_years=False)
    assert credit(short, SETTINGS.credits, now=24323) == 0.5  # 24 of 60 months, never under half
    shorter = skill("Go", "partial", months=48, min_years=5, meets_years=False)
    assert credit(shorter, SETTINGS.credits, now=24323) == 0.8


def test_a_skill_last_used_over_five_years_ago_counts_less() -> None:
    stale = skill("Perl", last_used="2019-01")
    assert credit(stale, SETTINGS.credits, now=24323) == 0.8


def test_related_and_judged_skills_are_capped() -> None:
    implied = skill("React", "partial", match="related", relation="implies", via="Next.js")
    related = skill("MariaDB", "partial", match="related", relation="related", via="MySQL")
    assert credit(implied, SETTINGS.credits, now=24323) == 0.25
    assert credit(related, SETTINGS.credits, now=24323) == 0.3
    partly = skill(
        "Terraform",
        "partial",
        match="none",
        source="llm",
        verdict={"status": "partial", "level": "professional"},
    )
    assert credit(partly, SETTINGS.credits, now=24323) == 0.5
    shown = skill(
        "Terraform",
        "match",
        match="none",
        source="llm",
        verdict={"status": "match", "level": "project"},
    )
    assert credit(shown, SETTINGS.credits, now=24323) == 0.7
    for status in ("no_match", "unknown"):
        assert credit(skill("Rust", status), SETTINGS.credits, now=24323) == 0.0


# Categories


def test_must_haves_are_a_weighted_mean_and_preferred_skills_cannot_make_up_for_them() -> None:
    record = matching(
        [
            skill("Python", weight=3),
            skill("Kubernetes", "no_match", weight=1),
            skill("Go", importance="preferred"),
        ]
    )
    result = scored(record)
    assert result["categories"]["must_have"]["score"] == 0.75  # (3 x 1 + 1 x 0) / 4
    assert result["categories"]["preferred"]["score"] == 0.75  # 1 x the must-have score
    assert (result["must_have_score"], result["required_coverage"]) == (0.75, 0.5)


def test_experience_is_relevant_months_blended_with_the_title_and_seniority() -> None:
    full = scored(matching(relevant_months=48, best_title_similarity=0.8))
    assert full["categories"]["experience"]["score"] == 1.0
    half = scored(matching(relevant_months=24, best_title_similarity=0.2))
    assert half["categories"]["experience"]["score"] == 0.4  # 0.8 x 0.5 + 0.2 x 0
    below = scored(
        matching(
            relevant_months=48,
            best_title_similarity=0.8,
            seniority={"alignment": "below", "candidate": "mid", "job": "senior"},
        )
    )
    assert below["categories"]["experience"]["score"] == 0.9
    no_minimum = score(
        matching(relevant_months=6, best_title_similarity=None),
        None,
        experience_min=None,
        settings=SETTINGS,
    )
    assert no_minimum["categories"]["experience"]["score"] == 0.4  # 0.8 x 6 / 12


def test_responsibilities_and_domain_count_a_match_whole_and_a_partial_half() -> None:
    criteria = [
        judged("responsibility", "match", 0),
        judged("responsibility", "partial", 1),
        judged("responsibility", "unknown", 2),
        judged("domain", "match"),
    ]
    result = scored(matching(criteria=criteria))
    assert result["categories"]["responsibilities"]["score"] == 0.625  # (1 + 0.5 + 0 + 1) / 4
    assert result["responsibilities_score"] == 0.625


def test_projects_weigh_professional_work_more_and_jobs_stand_in_without_them() -> None:
    personal = judged(
        "projects", "match", evidence=[{"kind": "project", "ordinal": 0, "level": "project"}]
    )
    result = scored(matching(criteria=[personal]), project_contexts={0: "personal"})
    assert result["categories"]["projects"]["score"] == 0.85
    at_work = scored(matching(criteria=[personal]), project_contexts={0: "professional"})
    assert at_work["categories"]["projects"]["score"] == 1.0
    none = scored(matching(criteria=[judged("responsibility", "partial", 0)]))
    assert none["categories"]["projects"]["score"] == 0.5  # the responsibilities stand in


def test_education_comes_from_the_eligibility_check() -> None:
    eligibility = {
        "items": [
            {"kind": "education", "status": "pass"},
            {"kind": "education", "status": "needs_review"},
            {"kind": "certification", "status": "fail"},
        ]
    }
    result = score(matching(), eligibility, experience_min=4, settings=SETTINGS)
    assert result["categories"]["education"]["score"] == 0.75


def test_a_category_with_nothing_to_judge_is_left_out_and_the_rest_scale_up() -> None:
    result = scored(matching([skill("Python")]))
    categories = result["categories"]
    assert [name for name, c in categories.items() if c["applicable"]] == [
        "must_have",
        "experience",
    ]
    assert categories["education"] == {
        "score": None,
        "weight": 10,
        "contribution": 0.0,
        "applicable": False,
    }
    assert result["score"] == 100
    assert sum(c["contribution"] for c in categories.values()) == pytest.approx(100)


def test_contributions_add_up_and_the_category_follows_the_thresholds() -> None:
    record = matching(
        [skill("Python"), skill("Kubernetes", "no_match")],
        [judged("responsibility", "match", 0), judged("responsibility", "no_match", 1)],
        relevant_months=24,
        best_title_similarity=0.5,
    )
    result = scored(record)
    assert result["version"] == SCORING_VERSION == 2
    total = sum(c["contribution"] for c in result["categories"].values())
    assert round(total) == result["score"]
    # must-have 0.5 x 35, experience 0.5 x 25, responsibilities 0.5 x 15, projects (stands in)
    # 0.5 x 10: all at half, so 50: "partial" (45 to 64).
    assert (result["score"], result["match_category"]) == (50, "partial")
    strong = scored(matching([skill("Python")], [judged("responsibility", "match", 0)]))
    assert strong["match_category"] == "strong"


def test_review_when_little_could_be_judged_or_the_resume_was_unread() -> None:
    unsure = matching(
        [skill("Python")],
        [judged("responsibility", "unknown", at) for at in range(3)],
    )
    result = scored(unsure)
    assert result["evidence_coverage"] == 0.25
    assert result["match_category"] == "review"
    unread = {**matching(), "experience": None, "warnings": [{"reason": "resume-unread"}]}
    nothing = score(unread, None, experience_min=4, settings=SETTINGS)
    assert (nothing["score"], nothing["match_category"]) == (0, "review")


def test_the_lines_a_recruiter_reads() -> None:
    record = matching(
        [
            skill("Python", months=48),
            skill("Kubernetes", "partial", level="mentioned", meets_evidence=False),
            skill("Terraform", "no_match"),
        ],
        [
            judged("responsibility", "match", 0, text="Build payment APIs"),
            judged("responsibility", "unknown", 1, text="Run on-call"),
            judged("seniority", "match", flags=["contradiction"], review=True, text="Senior"),
        ],
    )
    strengths, concerns, missing = summary_lines(record, scored(record))
    assert strengths[:2] == ["Python: used at work for 4 years", "Shown: Build payment APIs"]
    assert "Kubernetes: only listed, not shown in use" in concerns
    assert "Check: Senior (contradiction)" in concerns
    assert missing == ["Required skill: Terraform", "Not shown: Run on-call"]
