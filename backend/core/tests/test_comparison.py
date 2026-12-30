"""What the comparison of candidates makes of an interview's report."""

from __future__ import annotations

from hirevion_core.reports.comparison import _findings


def test_the_same_finding_from_several_answers_is_shown_once_at_its_first_moment() -> None:
    rows = [
        {"text": "Missed a concrete example.", "evidence": [{"start_ms": 61_000}]},
        {"text": "Explained caching well."},
        {"text": "Missed a concrete example.", "evidence": [{"start_ms": 95_000}]},
    ]
    found = _findings(rows)
    assert [item.text for item in found] == [
        "Missed a concrete example.",
        "Explained caching well.",
    ]
    assert found[0].at_ms == 61_000
