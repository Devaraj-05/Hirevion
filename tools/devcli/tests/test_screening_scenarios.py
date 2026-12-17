"""The labelled screening scenarios (C8-41, ADR-0099)."""

from collections import Counter
from collections.abc import Iterator
from typing import Any

import pytest

from hirevion_core.documents.resume import ResumeExtraction
from hirevion_devcli.screening_scenarios import (
    FAMILIES,
    GRADES,
    JOB_BY_KEY,
    JOBS,
    Scenario,
    in_split,
    scenarios,
    write,
)

ITEMS = scenarios()


def one(job: str, family: str, variant: int = 0) -> Scenario:
    return next(
        item
        for item in ITEMS
        if item.job == job and item.family == family and item.variant == variant
    )


def quotes(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("quote", "technologies_quote") and isinstance(item, str):
                yield item
            else:
                yield from quotes(item)
    elif isinstance(value, list):
        for item in value:
            yield from quotes(item)


def test_the_same_seed_writes_the_same_set_and_another_seed_other_people() -> None:
    again = scenarios()
    assert [(item.id, item.text) for item in again] == [(item.id, item.text) for item in ITEMS]
    assert scenarios(seed=42)[0].name != ITEMS[0].name


def test_every_job_has_every_family_in_both_splits() -> None:
    assert len(ITEMS) == len(JOBS) * len(FAMILIES) * 4
    for job in JOBS:
        for split in ("dev", "test"):
            families = Counter(
                item.family for item in in_split(ITEMS, split) if item.job == job.key
            )
            assert families == dict.fromkeys(FAMILIES, 2)
    assert len(in_split(ITEMS, "both")) == len(ITEMS)
    assert len({item.email for item in ITEMS}) == len(ITEMS)


def test_each_job_has_a_gate_needing_work_and_three_duties() -> None:
    for job in JOBS:
        gates = [skill for skill in job.skills if skill.mandatory]
        assert len(gates) == 1 and gates[0].min_evidence == "professional"
        assert len(job.duties) == 3 and job.requirements
        assert job.preferred


def test_each_parse_is_valid_and_every_quote_is_in_its_resume() -> None:
    for item in ITEMS:
        ResumeExtraction.model_validate(item.profile)
        for quote in quotes(item.profile):
            assert quote in item.text, (item.id, quote)


def test_a_strong_candidate_shows_every_skill_at_work_and_every_duty() -> None:
    strong = one("backend", "strong")
    assert strong.grade == 3 and strong.eligibility == "pass"
    assert set(strong.skills.values()) == {"professional"}
    assert strong.duties == ["shown", "shown", "shown"]
    assert "Bengaluru" in strong.text and "Computer Science" in strong.text


def test_other_spellings_still_count_as_the_skill() -> None:
    aliases = one("backend", "aliases")
    assert "Postgres" in aliases.text and "PostgreSQL" not in aliases.text
    assert "RESTful" in aliases.text
    assert aliases.skills["PostgreSQL"] == "professional" and aliases.grade == 3
    assert aliases.duties == ["shown", "shown", "shown"]


def test_a_related_skill_is_not_the_skill_and_its_duty_is_partly_shown() -> None:
    related = one("backend", "related")
    assert "Podman" in related.text and "Docker" not in related.text
    assert related.skills["Docker"] is None and related.grade == 2
    assert related.duties == ["shown", "partly", "absent"]


def test_a_missing_gate_fails_and_its_skill_is_nowhere() -> None:
    missing = one("devops", "missing_gate")
    assert missing.eligibility == "fail" and missing.skills["Kubernetes"] is None
    assert "Kubernetes" not in missing.text and "Nomad" in missing.text
    assert missing.duties[0] == "partly" and missing.category == "partial"
    # Nor what implies the gate: Next.js would point to React.
    frontend = one("frontend", "missing_gate")
    assert "React" not in frontend.text and "Next.js" not in frontend.text


def test_stuffed_and_project_skills_are_only_listed_or_in_projects() -> None:
    stuffed = one("data", "stuffed")
    assert {stuffed.skills[name] for name in JOB_BY_KEY["data"].required} == {"mentioned"}
    assert stuffed.eligibility == "needs_review" and stuffed.duties == ["absent"] * 3
    projects = one("frontend", "projects")
    assert {projects.skills[name] for name in JOB_BY_KEY["frontend"].required} == {"project"}
    assert projects.profile["positions"] == [] and projects.eligibility == "needs_review"


def test_ambiguous_resumes_leave_out_the_place_the_degree_and_some_dates() -> None:
    ambiguous = one("backend", "ambiguous")
    assert "location" not in ambiguous.profile and ambiguous.profile["education"] == []
    starts = [position["start"] for position in ambiguous.profile["positions"]]
    assert starts == ["2024", None]
    assert ambiguous.eligibility == "needs_review" and ambiguous.grade == 2


def test_an_irrelevant_candidate_has_none_of_the_skills() -> None:
    irrelevant = one("frontend", "irrelevant")
    assert set(irrelevant.skills.values()) == {None}
    assert irrelevant.grade == 0 and irrelevant.eligibility == "fail"


@pytest.mark.parametrize("family", ["gap", "overlap"])
def test_gaps_and_overlaps_are_eligible(family: str) -> None:
    item = one("devops", family)
    assert item.eligibility == "pass" and item.grade == GRADES[family]
    assert item.skills["Kubernetes"] == "professional"


def test_the_set_is_written_for_reading(tmp_path) -> None:
    items = write(tmp_path)
    assert (tmp_path / "jobs.json").exists()
    assert len((tmp_path / "truth.jsonl").read_text(encoding="utf-8").splitlines()) == len(items)
    assert (tmp_path / "resumes" / f"{items[0].id}.txt").read_text(encoding="utf-8") == (
        items[0].text
    )
