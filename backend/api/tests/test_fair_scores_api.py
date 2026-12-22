"""Fair and explained scores over HTTP (ADR-0107): a score that is withheld reads as "not enough
to score" to every reader, unanswered questions and unclear recordings are marked, people score
blind before they see the AI's, and a recruiter previews what a candidate will read."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.evaluation.offline import offline_llm
from hirevion_core.evaluation.service import evaluate_interview

pytestmark = pytest.mark.db


def url(scene: Any, tail: str = "") -> str:
    return f"/api/v1/interviews/{scene.interview_id}{tail}"


async def evaluated(app_db: Database, scene: Any) -> None:
    llm, _ = offline_llm()
    await evaluate_interview(app_db, llm, scene.organization_id, scene.interview_id)


async def run(engine: AsyncEngine, sql: str, **values: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), values)


async def take_answers(engine: AsyncEngine, scene: Any, *keys: str, status: str, end: bool) -> None:
    """The questions closed without an answer; with `end`, as the interview stopped."""
    for key in keys:
        question = scene.questions[key]
        await run(
            engine,
            "DELETE FROM transcript_segments WHERE question_id = :q AND speaker = 'candidate'",
            q=question,
        )
        await run(engine, "DELETE FROM interview_answers WHERE question_id = :q", q=question)
        await run(
            engine,
            "UPDATE interview_questions q SET status = :status, "
            "asked_at = i.completed_at - interval '22 minutes', closed_at = CASE WHEN :end "
            "THEN i.completed_at ELSE i.completed_at - interval '20 minutes' END "
            "FROM interviews i WHERE q.id = :q AND i.id = :iv",
            q=question,
            status=status,
            end=end,
            iv=scene.interview_id,
        )


async def withheld_interview(app_db: Database, engine: AsyncEngine, make: Any, org: Any) -> Any:
    """An interview our side cut short: only Python, 40 percent of the weight, was assessed."""
    scene = await make(org)
    await take_answers(engine, scene, "postgres", "follow_up", status="skipped", end=True)
    # Python was asked first, so the PostgreSQL question was the one the failure closed.
    await run(
        engine,
        "UPDATE interview_questions SET position = position - 10 WHERE id = :q",
        q=scene.questions["python"],
    )
    await run(
        engine,
        "UPDATE interviews SET ended_reason = 'technical' WHERE id = :iv",
        iv=scene.interview_id,
    )
    await run(
        engine,
        "UPDATE applications SET hiring_status = 'interview_completed' WHERE id = :id",
        id=scene.hiring.application_id,
    )
    await evaluated(app_db, scene)
    return scene


async def test_a_withheld_score_is_never_shown_as_a_number(
    app_db: Database,
    signed_in: Any,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await withheld_interview(app_db, admin_engine, make_completed_interview, org)
    client = await signed_in(org, scene.hiring.recruiter_id)

    body = (await client.get(url(scene, "/evaluation"))).json()["evaluation"]
    assert body["overall_score"] is None and body["withheld_reason"] == "low_coverage"
    provisional = body["overall_parts"]["provisional"]
    assert provisional is not None
    assert body["coverage"]["skill_weight"] == 0.4 and body["coverage"]["minimum"] == 0.6
    assert body["coverage"]["not_assessed"] == ["PostgreSQL"]
    assert {item["excused"] for item in body["coverage"]["excused"]} == {"technical"}

    scores = (await client.get(url(scene, "/scores"))).json()
    assert scores["overall"]["value"] is None and scores["withheld_reason"] == "low_coverage"
    assert scores["provisional_score"] == provisional

    [row] = (await client.get("/api/v1/interviews")).json()["items"]
    assert (row["overall_score"], row["withheld_reason"]) == (None, "low_coverage")
    [waiting] = (await client.get("/api/v1/reviews/pending")).json()["items"]
    assert waiting["evaluated"] is True and waiting["overall_score"] is None
    assert waiting["withheld_reason"] == "low_coverage"

    analytics = (await client.get(url(scene, "/analytics"))).json()
    assert (analytics["overall"], analytics["withheld_reason"]) == (None, "low_coverage")
    report = (await client.get(url(scene, "/reports/interview"))).json()
    summary = next(s for s in report["sections"] if s["key"] == "executive_summary")
    facts = {
        fact["label"]: fact["value"]
        for block in summary["blocks"]
        if block["type"] == "facts"
        for fact in block["rows"]
    }
    assert facts["Overall score"] == "Not enough to score"
    assert "provisional" in str(summary) and "Not assessed: PostgreSQL" in str(summary)
    file = (await client.get(f"/api/v1/candidates/{scene.hiring.candidate_id}/360")).json()
    brief = file["interviews"][0]["evaluation"]
    assert brief["overall"]["value"] is None and brief["withheld_reason"] == "low_coverage"
    whole = (await client.get(f"/api/v1/candidates/{scene.hiring.candidate_id}/report")).json()
    assert "Not enough to score" in str(whole)
    figures = (await client.get("/api/v1/analytics")).json()
    quality = next(k for k in figures["kpis"] if k["key"] == "screening_quality")
    assert quality["details"]["shortlisted_interview_score"] is None

    # A person may still give a score, with the reason; then there is one.
    changed = await client.post(
        url(scene, "/score-changes"),
        json={"scope": "overall", "new_score": 6.5, "reason": "Watched the recording."},
    )
    assert changed.status_code == 201
    assert changed.json()["overall"]["value"] == 6.5 and changed.json()["withheld_reason"] is None


async def test_an_unanswered_question_is_marked_and_counts_zero(
    app_db: Database,
    signed_in: Any,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    await take_answers(admin_engine, scene, "python", status="timed_out", end=False)
    await evaluated(app_db, scene)
    client = await signed_in(org, scene.hiring.recruiter_id)
    body = (await client.get(url(scene, "/evaluation"))).json()["evaluation"]
    by_id = {q["question_id"]: q for q in body["questions"]}
    silent = by_id[str(scene.questions["python"])]
    assert silent["answered"] is False and silent["overall_score"] == 0
    assert "not_answered" in silent["flags"] and set(silent["scores"].values()) == {0.0}
    python = next(s for s in body["skills"] if s["skill"] == "Python")
    assert python["score"] == 0 and python["not_answered"] == 1
    assert body["overall_score"] is not None and body["coverage"]["not_answered"] == 1
    detail = await client.get(url(scene, f"/evaluation/questions/{scene.questions['python']}"))
    assert detail.status_code == 200 and detail.json()["answered"] is False
    assert not any(d["evidence"] for d in detail.json()["dimensions"])
    report = (await client.get(url(scene, "/reports/interview"))).json()
    assert "Questions that were asked and not answered" in str(report)


async def test_an_answer_heard_badly_reaches_the_review_queue(
    app_db: Database,
    signed_in: Any,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    question = str(scene.questions["postgres"])
    await run(
        admin_engine,
        "UPDATE transcript_segments SET confidence = CASE WHEN question_id = :q THEN 0.5 "
        "ELSE 0.96 END WHERE interview_id = :iv AND speaker = 'candidate'",
        q=scene.questions["postgres"],
        iv=scene.interview_id,
    )
    await run(
        admin_engine,
        "UPDATE applications SET hiring_status = 'interview_completed' WHERE id = :id",
        id=scene.hiring.application_id,
    )
    await evaluated(app_db, scene)
    client = await signed_in(org, scene.hiring.recruiter_id)
    [waiting] = (await client.get("/api/v1/reviews/pending")).json()["items"]
    assert waiting["listen_to"] == 1 and waiting["overall_score"] is not None
    body = (await client.get(url(scene, "/evaluation"))).json()["evaluation"]
    assert body["transcript_confidence"] == {"minimum": 0.8, "low": [question]}
    heard = {q["question_id"]: q["transcript_confidence"] for q in body["questions"]}
    assert heard[question] == 0.5 and heard[str(scene.questions["python"])] == 0.96
    report = (await client.get(url(scene, "/reports/interview"))).json()
    assert "should listen to the recording" in str(report)


async def test_someone_scoring_blind_sees_no_score_until_they_submit(
    app_db: Database,
    signed_in: Any,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_user: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    await run(
        admin_engine,
        "UPDATE applications SET hiring_status = 'interview_completed' WHERE id = :id",
        id=scene.hiring.application_id,
    )
    await evaluated(app_db, scene)
    recruiter = await signed_in(org, scene.hiring.recruiter_id)
    first_id = await make_user(org, roles=["recruiter"])
    second_id = await make_user(org, roles=["interviewer"])
    first, second = await signed_in(org, first_id), await signed_in(org, second_id)
    assert (await second.get(url(scene))).status_code == 404  # not one of their interviews

    # Asking someone else needs `interviews.manage`; starting your own doesn't.
    mine = await first.post(url(scene, "/score-sheets"), json={})
    assert mine.status_code == 201 and mine.json()["requested_by_name"] is None
    asked = await recruiter.post(url(scene, "/score-sheets"), json={"reviewer_id": str(second_id)})
    assert asked.status_code == 201 and asked.json()["status"] == "open"
    refused = await second.post(url(scene, "/score-sheets"), json={"reviewer_id": str(first_id)})
    assert refused.status_code == 403
    listed = (await recruiter.get(url(scene, "/score-sheets"))).json()
    assert listed["can_ask"] is True and len(listed["items"]) == 2
    assert "dimensions" not in str(listed)  # who, never what
    todo = (await second.get("/api/v1/evaluation/score-sheets")).json()["items"]
    assert [item["interview_id"] for item in todo] == [str(scene.interview_id)]

    question = scene.questions["postgres"]
    candidate = f"/api/v1/candidates/{scene.hiring.candidate_id}"
    hidden = [
        await first.get(url(scene, "/evaluation")),
        await first.get(url(scene, f"/evaluation/questions/{question}")),
        await first.get(url(scene, "/scores")),
        await first.get(url(scene, "/analytics")),
        await first.get(url(scene, "/reports/interview")),
        await first.get(url(scene, "/reports/coding")),
        await first.get(url(scene, "/candidate-report")),
        await first.get(f"{candidate}/report"),
        await first.post(
            url(scene, "/score-changes"), json={"scope": "overall", "new_score": 9, "reason": "x"}
        ),
    ]
    assert {(r.status_code, r.json()["code"]) for r in hidden} == {(409, "scoring-open")}
    [row] = (await first.get("/api/v1/interviews")).json()["items"]
    assert row["overall_score"] is None and row["score_hidden"] is True
    [waiting] = (await first.get("/api/v1/reviews/pending")).json()["items"]
    assert waiting["overall_score"] is None and waiting["score_hidden"] is True
    file = (await first.get(f"{candidate}/360")).json()["interviews"][0]["evaluation"]
    assert file["overall"] is None and file["score_hidden"] is True and file["strengths"] == []
    timeline = (await first.get(f"{candidate}/timeline")).json()
    assert "evaluation" not in {entry["source"] for entry in timeline["items"]}
    # Everyone else still sees it.
    assert (await recruiter.get(url(scene, "/evaluation"))).json()["state"] == "ready"

    sheet = (await first.get(url(scene, "/score-sheets/mine"))).json()
    assert len(sheet["questions"]) == 3 and len(sheet["dimensions"]) == 8
    assert sheet["scores"] == [] and len(sheet["missing"]) == 3
    early = await first.post(url(scene, "/score-sheets/mine/submit"))
    assert early.status_code == 409 and early.json()["code"] == "scores-missing"
    for item in sheet["questions"]:
        saved = await first.put(
            url(scene, f"/questions/{item['question_id']}/human-scores"),
            json={"dimensions": {"correctness": 7, "communication": 6}},
        )
        assert saved.status_code == 200
    done = await first.post(url(scene, "/score-sheets/mine/submit"))
    assert done.status_code == 200 and done.json()["status"] == "submitted"
    # Settled: the AI's opens, and the scores can't move towards it.
    assert (await first.get(url(scene, "/evaluation"))).status_code == 200
    late = await first.put(
        url(scene, f"/questions/{question}/human-scores"), json={"dimensions": {"correctness": 9}}
    )
    assert late.status_code == 409 and late.json()["code"] == "already-scored"

    # The recruiter has seen the AI's, so can't score blind any more.
    seen = await recruiter.post(url(scene, "/score-sheets"), json={})
    assert seen.status_code == 409 and seen.json()["code"] == "already-seen"
    agreement = (await recruiter.get("/api/v1/evaluation/agreement")).json()
    assert agreement["interviews"] == 1 and agreement["open_sheets"] == 1
    assert agreement["human_ai"]["answers"] == 3 and agreement["human_ai"]["enough"] is False
    assert agreement["human_ai"]["weighted_kappa"] is None

    taken = await recruiter.delete(url(scene, f"/score-sheets/{asked.json()['id']}"))
    assert taken.status_code == 204
    assert (await second.get("/api/v1/evaluation/score-sheets")).json()["items"] == []
    kept = await recruiter.delete(url(scene, f"/score-sheets/{mine.json()['id']}"))
    assert kept.status_code == 409 and kept.json()["code"] == "already-scored"


async def test_the_recruiter_previews_exactly_what_the_candidate_will_read(
    app_db: Database, signed_in: Any, make_organization: Any, make_completed_interview: Any
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    await evaluated(app_db, scene)
    client = await signed_in(org, scene.hiring.recruiter_id)
    path = url(scene, "/candidate-report")
    first = (await client.get(path)).json()
    assert [item["key"] for item in first["preview"]] == ["completion", "next_step"]
    assert first["can_release"] is True
    assert all(item["text"] == item["suggested"] for item in first["items"])
    assert all(item["warnings"] == [] for item in first["items"])

    saved = (
        await client.put(
            path,
            json={
                "items": {
                    "completion": {
                        "text": "You scored 7/10 and your accent was clear.",
                        "include": True,
                    },
                    "next_step": {
                        "text": "We would like to move forward with you. Your recruiter will "
                        "contact you.",
                        "include": True,
                    },
                    "general_feedback": {"text": "Good work.", "include": True},
                }
            },
        )
    ).json()
    items = {item["key"]: item for item in saved["items"]}
    assert items["completion"]["warnings"] == ["score", "speech"]
    # That is what a selected candidate is told, and nobody has decided yet.
    assert items["next_step"]["warnings"] == ["outdated"]
    assert items["next_step"]["suggested"] != items["next_step"]["text"]
    assert items["general_feedback"]["allowed"] is False
    preview = saved["preview"]
    assert [item["key"] for item in preview] == ["completion", "next_step"]

    released = (await client.post(f"{path}/approve")).json()
    assert released["released"] == preview
    assert released["preview"] == [] and released["can_release"] is False


async def test_an_evaluation_that_failed_says_when_it_is_tried_again(
    app_db: Database,
    signed_in: Any,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    now = datetime.now(UTC)
    await run(
        admin_engine,
        "INSERT INTO evaluations (id, organization_id, interview_id, sequence, kind, status, "
        "prompt_version, rubric_version, evaluation_version, completed_at) VALUES "
        "(gen_random_uuid(), :org, :iv, 1, 'initial', 'failed', 'p', 'r', 'e', :now)",
        org=org,
        iv=scene.interview_id,
        now=now,
    )
    await run(
        admin_engine,
        "UPDATE interviews SET completed_at = :now WHERE id = :iv",
        now=now,
        iv=scene.interview_id,
    )
    client = await signed_in(org, scene.hiring.recruiter_id)
    body = (await client.get(url(scene, "/evaluation"))).json()
    assert body["state"] == "failed" and body["evaluation"] is None
    assert datetime.fromisoformat(body["next_try_at"]) > now
