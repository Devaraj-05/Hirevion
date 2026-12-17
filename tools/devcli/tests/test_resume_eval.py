"""The synthetic resume set and the evaluation's scoring (SP-04b Task 10)."""

import json
import random
from datetime import date
from pathlib import Path

from hirevion_core.documents.files import sniff
from hirevion_core.documents.pii import find
from hirevion_devcli.resume_eval import (
    FieldScore,
    Report,
    months_error,
    score_detail,
    score_list,
    score_resume,
    score_value,
    true_professional_months,
)
from hirevion_devcli.synthetic_resumes import MONTH_NAMES, generate, lines


def test_the_set_is_the_same_for_the_same_seed(tmp_path: Path) -> None:
    first = generate(tmp_path / "a", count=12, seed=3)
    second = generate(tmp_path / "b", count=12, seed=3)
    assert [t.name for t in first] == [t.name for t in second]
    assert (tmp_path / "a" / "truth.jsonl").read_text() == (
        tmp_path / "b" / "truth.jsonl"
    ).read_text()


def test_files_are_what_they_say_and_identity_numbers_are_valid(tmp_path: Path) -> None:
    truths = generate(tmp_path, count=12, seed=3)
    for truth in truths:
        data = (tmp_path / truth.file).read_bytes()
        expected = {"jpg": "jpeg"}.get(truth.file.rsplit(".", 1)[1], truth.file.rsplit(".", 1)[1])
        assert sniff(data) == expected, truth.file
        if truth.aadhaar:
            assert [m.kind for m in find(truth.personal["Aadhaar"])] == ["aadhaar"]
        assert truth.email.endswith("@example.test")
    assert (tmp_path / "bundle.zip").exists()
    assert not (tmp_path / "eicar.txt").exists()  # a desktop anti-virus would take it
    rows = (tmp_path / "truth.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 12 and json.loads(rows[0])["file"] == "resume-001.pdf"


def test_the_f1_arithmetic() -> None:
    score = FieldScore(tp=8, fp=2, fn=2)
    assert (score.precision, score.recall, round(score.f1, 3)) == (0.8, 0.8, 0.8)
    assert FieldScore().f1 == 1.0  # nothing expected, nothing given


def test_values_and_lists_are_matched_fuzzily_once_each() -> None:
    same = lambda a, b: a.lower() == b.lower()  # noqa: E731
    assert score_value("Asha Rao", "asha rao", same) == FieldScore(tp=1)
    assert score_value("Asha Rao", "Ravi", same) == FieldScore(fp=1, fn=1)
    assert score_value("Asha Rao", None, same) == FieldScore(fn=1)
    assert score_list(["Go", "Python"], ["python", "Rust", "python"], same) == FieldScore(
        tp=1, fp=1, fn=1
    )


def test_a_resume_is_scored_field_by_field() -> None:
    truth = {
        "name": "Asha Rao",
        "email": "asha@example.test",
        "phone": "9876543210",
        "location": "Pune",
        "skills": ["Python", "Kubernetes"],
        "positions": [{"title": "Backend Engineer", "company": "Acme Labs", "start": 2021}],
        "institutions": ["Pune Institute of Technology"],
        "degrees": ["B.Tech"],
        "certifications": [],
        "languages": ["English"],
        "links": ["linkedin.com/in/asha"],
        "projects": [],
    }
    extraction = {
        "name": {"value": "Asha Rao"},
        "email": {"value": "ASHA@example.test"},
        "phone": {"value": "+91 98765 43210"},
        "location": {"value": "Pune, Maharashtra"},
        "skills": [{"name": "py"}, {"name": "k8s"}],
        "positions": [{"title": "Backend Engineer", "company": "Acme Labs", "start": "2021-04"}],
        "education": [{"institution": "Pune Institute of Technology", "degree": "BTech"}],
        "languages": [{"name": "English"}],
        "links": [{"url": "https://www.linkedin.com/in/asha/"}],
    }
    scores = score_resume(truth, extraction)
    assert all(score.f1 == 1.0 for score in scores.values()), {
        name: score for name, score in scores.items() if score.f1 < 1
    }


def test_jobs_show_their_months_and_technologies(tmp_path: Path) -> None:
    """C8-36: what each job used, when, and sometimes a contract or an internship."""
    truths = generate(tmp_path, count=40, seed=3)
    assert any(truth.internships for truth in truths)
    assert any(job.employment_type == "contract" for t in truths for job in t.positions)
    assert any(job.months_shown for t in truths for job in t.positions)
    assert any(not job.months_shown for t in truths for job in t.positions)
    for truth in truths:
        text = "\n".join(lines(truth, random.Random(0)))  # noqa: S311 (made-up data)
        for job in [*truth.positions, *truth.internships]:
            assert job.technologies and all(tech in text for tech in job.technologies)
            if job.months_shown:
                assert f"{MONTH_NAMES[job.start_month - 1]} {job.start}" in text
        assert ("\nInternships\n" in text) == bool(truth.internships)


def test_jobs_are_scored_in_detail() -> None:
    as_of = date(2026, 12, 17)
    truth = {
        "positions": [
            {
                "company": "Acme Labs",
                "start": 2021,
                "end": None,
                "start_month": 3,
                "months_shown": True,
                "technologies": ["Python", "Docker"],
            },
            {
                "company": "Globex Systems",
                "start": 2018,
                "end": 2021,
                "start_month": 7,
                "end_month": 2,
                "employment_type": "contract",
                "technologies": ["Go"],
            },
        ],
        "internships": [
            {
                "company": "Nair Labs",
                "start": 2017,
                "end": 2017,
                "start_month": 5,
                "end_month": 7,
                "months_shown": True,
                "employment_type": "internship",
                "technologies": ["SQL"],
            }
        ],
    }
    extraction = {
        "positions": [
            {
                "company": "Acme Labs",
                "start": "2021-03",
                "end": None,
                "current": True,
                "technologies": ["py", "Docker", "Kubernetes"],
            },
            {
                "company": "Globex Systems",
                "start": "2018",
                "end": "2021",
                "employment_type": "contract",
                "technologies": ["golang"],
            },
            {
                "company": "Nair Labs",
                "start": "May 2017",
                "end": "2017-08",
                "employment_type": "internship",
                "technologies": ["SQL"],
            },
        ],
        "intelligence": {"experience": {"professional": {"estimate": 100}}},
    }
    scores = score_detail(truth, extraction, as_of)
    # The internship's end is a month out; Globex shows years alone, read as years.
    assert scores["position_dates"] == FieldScore(tp=2, fp=1, fn=1)
    assert scores["employment_types"] == FieldScore(tp=2)
    assert scores["technologies"] == FieldScore(tp=4, fp=1)
    # July 2018 to February 2021, then March 2021 to December 2026.
    assert true_professional_months(truth, as_of) == 102
    assert months_error(truth, extraction, as_of) == 2
    assert months_error(truth, {}, as_of) is None


def test_the_report_has_the_detail_apart() -> None:
    report = Report(total=1)
    report.month_errors = [0, 2, 7]
    text = report.markdown("mock", "mock-model")
    assert "## Jobs in detail" in text
    assert "mean error 3.0 months over 3 resumes; 67% within three months" in text
    assert "prompt `resume-parse-v2`" in text
