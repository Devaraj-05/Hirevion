"""The screening evaluation's measures, stand-in AI and calibration (C8-41, ADR-0099)."""

from typing import Any

import pytest

from hirevion_core.screening import config
from hirevion_core.screening.evidence import Criterion, SentPassage, _message
from hirevion_devcli.screening_eval import (
    Calibration,
    LexicalReader,
    Measures,
    Outcome,
    Row,
    agreement,
    bag,
    calibrate,
    category_of,
    duty_counts,
    kendall_tau,
    markdown,
    measure,
    ndcg_at,
    offline_order,
    precision_at,
    recall_at,
    skill_counts,
    top_overlap,
)
from hirevion_devcli.screening_scenarios import Scenario, scenarios

ITEMS = {item.id: item for item in scenarios()}


def test_a_perfect_ranking_scores_one_and_a_reversed_one_less() -> None:
    grades = [3, 3, 2, 1, 0]
    assert ndcg_at(grades) == pytest.approx(1.0)
    assert ndcg_at(list(reversed(grades))) < 0.7
    assert ndcg_at([0, 0]) == 1.0  # nothing relevant to find


def test_precision_and_recall_count_good_and_strong_in_the_top() -> None:
    assert precision_at([3, 1, 2, 0], k=4) == 0.5
    assert recall_at([3, 1, 2, 0, 2], k=2) == pytest.approx(1 / 3)
    assert precision_at([], k=10) == 0.0 and recall_at([0, 1]) == 1.0


def test_two_rankings_are_compared_by_order_and_by_their_tops() -> None:
    assert kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0
    assert kendall_tau(["a", "b", "c"], ["c", "b", "a"]) == -1.0
    assert top_overlap(["a", "b", "c"], ["b", "a", "d"], k=2) == 1.0
    assert top_overlap(["a", "b"], ["c", "d"], k=2) == 0.0


def test_skill_matches_are_counted_against_the_truth() -> None:
    truth = {"Python": "professional", "Docker": None, "Redis": "mentioned", "Kafka": None}
    records = [
        {"name": "Python", "status": "match", "level": "professional"},
        {"name": "Docker", "status": "match", "level": "professional"},  # not on the resume
        {"name": "Redis", "status": "match", "level": "professional"},  # only listed, really
        {"name": "Kafka", "status": "partial", "match": "related"},  # not the skill itself
        {"name": "Go", "status": "partial", "match": "direct", "level": "project"},  # below asked
    ]
    truth["Go"] = "project"
    counts, right, judged = skill_counts(truth, records)
    assert (counts.tp, counts.fp, counts.fn) == (3, 1, 0)
    assert (right, judged) == (2, 3)
    assert counts.precision == pytest.approx(3 / 4) and counts.recall == 1.0


def test_responsibilities_partly_shown_count_as_found() -> None:
    criteria = [
        {"kind": "responsibility", "ordinal": 0, "status": "match"},
        {"kind": "responsibility", "ordinal": 1, "status": "partial"},
        {"kind": "responsibility", "ordinal": 2, "status": "match"},
        {"kind": "projects", "ordinal": None, "status": "match"},
    ]
    counts = duty_counts(["shown", "partly", "absent"], criteria)
    assert (counts.tp, counts.fp, counts.fn) == (2, 1, 0)


def test_bags_of_words_put_texts_sharing_words_close() -> None:
    near, far, query = bag(
        ["Tuned PostgreSQL queries", "Wrote unit tests with Jest", "Tune PostgreSQL queries"]
    )

    def cosine(a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert cosine(query, near) > 0.8 > cosine(query, far)


def reader_message(criteria: list[Criterion], lines: list[str]) -> list[dict[str, str]]:
    sent = [
        SentPassage(f"P{at + 1}", "position", at, "professional", line)
        for at, line in enumerate(lines)
    ]
    return [
        {"role": "system", "content": ""},
        {"role": "user", "content": _message(criteria, sent)},
    ]


def test_the_lexical_reader_judges_and_quotes_what_the_passages_say() -> None:
    criteria = [
        Criterion("C1", "responsibility", "Tune PostgreSQL queries for performance", ("P1",)),
        Criterion("C2", "responsibility", "Run production Kubernetes clusters", ("P1",)),
        Criterion("C3", "skill", "Docker (required)", ("P2",)),
        Criterion("C4", "skill", "Kafka (required)", ("P1",)),
        Criterion("C5", "projects", "Projects relevant to the work of a DevOps Engineer", ("P3",)),
    ]
    answer: Any = LexicalReader()(
        reader_message(
            criteria,
            [
                "Backend Engineer, Acme\n- Tuned PostgreSQL queries for performance",
                "- Ran services on Podman",
                "Cluster Tracker: a personal project built with K8s, Terraform",
            ],
        )
    )
    verdicts = {verdict["criterion"]: verdict for verdict in answer["verdicts"]}
    assert verdicts["C1"]["status"] == "match"
    assert verdicts["C1"]["evidence"] == [
        {"passage": "P1", "quote": "- Tuned PostgreSQL queries for performance"}
    ]
    assert verdicts["C2"]["status"] == "no_match" and verdicts["C2"]["evidence"] == []
    assert verdicts["C3"]["status"] == "partial"  # Podman is related to Docker
    assert verdicts["C4"]["status"] == "no_match"
    assert verdicts["C5"]["status"] == "match"  # K8s and Terraform are the job's skills


def row(item: Scenario, score: int, *, bucket: str = "eligible", rank: int = 1) -> Row:
    return Row(
        scenario=item,
        rank=rank,
        bucket=bucket,
        score=score,
        category=None,
        eligibility=item.eligibility,
        coverage=1.0,
        relevant_months=24,
        seconds=0.1,
    )


def test_the_offline_ranking_puts_the_buckets_first_then_the_score() -> None:
    strong, partial, missing = (
        ITEMS["backend-strong-0"],
        ITEMS["backend-partial-0"],
        ITEMS["backend-missing_gate-0"],
    )
    rows = [row(missing, 90, bucket="not_eligible"), row(partial, 40), row(strong, 80)]
    scores = {
        strong.id: {"score": 80},
        partial.id: {"score": 40},
        missing.id: {"score": 90},
    }
    order = [r.scenario.family for r in offline_order(rows, scores)]
    assert order == ["strong", "partial", "missing_gate"]


def test_categories_follow_the_thresholds_and_review_low_coverage() -> None:
    thresholds = {"strong": 80, "good": 65, "partial": 45, "coverage": 0.4}
    assert category_of(81, 0.9, thresholds) == "strong"
    assert category_of(50, 0.9, thresholds) == "partial"
    assert category_of(30, 0.9, thresholds) == "limited"
    assert category_of(90, 0.2, thresholds) == "review"
    rows = [row(ITEMS["backend-strong-0"], 82), row(ITEMS["backend-good-0"], 50)]
    scores = {r.scenario.id: {"score": r.score, "evidence_coverage": 1.0} for r in rows}
    assert agreement(rows, scores, thresholds) == 0.5  # the good match scored as partial


def test_measures_add_up_a_run(monkeypatch: pytest.MonkeyPatch) -> None:
    strong = ITEMS["frontend-strong-0"]
    missing = ITEMS["frontend-missing_gate-0"]
    rows = [
        Row(
            strong,
            1,
            "eligible",
            88,
            "strong",
            "pass",
            0.9,
            60,
            0.2,
            matching={
                "skills": [
                    {"name": name, "status": "match", "level": "professional"}
                    for name in strong.skills
                ],
                "criteria": [
                    {"kind": "responsibility", "ordinal": at, "status": "match"} for at in range(3)
                ],
            },
        ),
        Row(missing, 2, "not_eligible", 70, "good", "fail", 0.8, 50, 0.4),
    ]
    measures = measure(rows)
    assert measures.screened == 2 and measures.eligibility == 1.0
    assert measures.skills.tp == len(strong.skills)
    assert measures.skills.fn == sum(level is not None for level in missing.skills.values())
    assert measures.per_job["frontend"][0] == pytest.approx(1.0)
    assert measures.categories[("strong", "strong")] == 1
    assert measures.categories[("partial", "good")] == 1  # no gate: partial, however good


def test_calibration_keeps_the_settings_when_nothing_is_better() -> None:
    base = config.built_in()
    rows = [row(ITEMS["backend-strong-0"], 90), row(ITEMS["backend-irrelevant-0"], 10, rank=2)]
    for item in rows:
        item.matching = {"skills": [], "criteria": [], "experience": None, "warnings": []}
    calibration = calibrate(rows, base)
    assert calibration.settings.credits == base.credits  # every setting ranks the same
    assert len(calibration.credits_table) == 27  # the whole grid keeps work >= project >= mention
    assert calibration.thresholds_table and calibration.ndcg_after == calibration.ndcg_before


def test_the_report_says_what_stood_in_for_the_ai_and_whether_targets_were_met() -> None:
    base = config.built_in()
    outcome = Outcome(
        ai="stand-ins",
        dev=Measures(screened=0),
        calibration=Calibration(base, [(dict(base.credits), 0.9, 0.5)], [], 0.8, 0.9, 0.4, 0.5),
        test=Measures(screened=0),
        stable=(1.0, 1.0),
        base=base,
    )
    report = markdown(outcome)
    assert "lexical reader stand in for the AI" in report
    assert "**not met**" in report
    assert "## Calibration, on dev only" in report and "## Test, once" in report
