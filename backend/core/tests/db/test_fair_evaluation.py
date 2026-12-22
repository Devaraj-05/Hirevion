"""Fair scores against the database (ADR-0107): unanswered questions, coverage and a withheld
overall, the coding weight, answers heard badly or judged by the live backup, a pinned re-run of
an older evaluation, and the retries of one the model couldn't finish."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiUnavailable
from hirevion_core.db.session import Database
from hirevion_core.evaluation.coding import PURPOSE as CODING_PURPOSE
from hirevion_core.evaluation.runner import (
    RETRY_EVENT,
    RETRY_FIRST,
    RETRY_FOR,
    RETRY_MOST,
    UnfinishedEvaluations,
    give_up_evaluation,
    handle_evaluation_event,
    next_try_at,
)
from hirevion_core.evaluation.scoring import PURPOSE
from hirevion_core.evaluation.service import evaluate_interview, rerun_pinned
from hirevion_core.ids import uuid7
from hirevion_core.models import Evaluation, Interview, InterviewEvent, QuestionEvaluation

pytestmark = pytest.mark.db

CODE = """def solve(nums, target):
    # One pass with a hash map.
    if not nums:
        return []
    seen = {}
    for index, value in enumerate(nums):
        if target - value in seen:
            return [seen[target - value], index]
        seen[value] = index
    return []
"""


def mock_ai(app_db: Database) -> AiServices:
    return build_ai(AiSettings(profile="mock"), app_db)  # type: ignore[call-arg]


def mock_llm(ai: AiServices) -> MockLLM:
    assert isinstance(ai.llm, MockLLM)
    return ai.llm


async def unanswer(
    engine: AsyncEngine, scene: Any, *keys: str, status: str = "timed_out", at_end: bool = False
) -> None:
    """Takes the answers to these questions away. `at_end`: the interview's end closed them."""
    async with engine.begin() as conn:
        for key in keys:
            ids = {"q": scene.questions[key], "status": status, "iv": scene.interview_id}
            await conn.execute(
                text(
                    "DELETE FROM transcript_segments WHERE question_id = :q "
                    "AND speaker = 'candidate'"
                ),
                ids,
            )
            await conn.execute(text("DELETE FROM interview_answers WHERE question_id = :q"), ids)
            closed = "i.completed_at" if at_end else "i.completed_at - interval '20 minutes'"
            await conn.execute(
                text(
                    f"UPDATE interview_questions q SET status = :status, closed_at = {closed}, "  # noqa: S608
                    "asked_at = i.completed_at - interval '22 minutes' FROM interviews i "
                    "WHERE q.id = :q AND i.id = :iv"
                ),
                ids,
            )


async def set_interview(engine: AsyncEngine, scene: Any, **values: Any) -> None:
    async with engine.begin() as conn:
        for column, value in values.items():
            cast = "CAST(:value AS jsonb)" if column == "policy" else ":value"
            await conn.execute(
                text(f"UPDATE interviews SET {column} = {cast} WHERE id = :id"),  # noqa: S608
                {
                    "value": json.dumps(value) if column == "policy" else value,
                    "id": scene.interview_id,
                },
            )


async def policy_of(app_db: Database, scene: Any) -> dict[str, Any]:
    async with app_db.tenant(scene.organization_id) as session:
        return dict((await session.get_one(Interview, scene.interview_id)).policy)


async def add_coding(
    engine: AsyncEngine, scene: Any, code: str | None, *, status: str = "answered"
) -> None:
    question = uuid7()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO interview_questions (id, organization_id, interview_id, position, "
                "kind, stage, skill, difficulty, type, text, source, workspace, languages, "
                "status, asked_at, closed_at) SELECT :id, organization_id, id, 90, 'coding', "
                "'coding', 'Python', 'medium', 'coding', 'Return the two indices.', 'pinned', "
                "'code', ARRAY['python'], :status, completed_at - interval '15 minutes', "
                "completed_at FROM interviews WHERE id = :iv"
            ),
            {"id": question, "iv": scene.interview_id, "status": status},
        )
        if code is not None:
            await conn.execute(
                text(
                    "INSERT INTO workspace_snapshots (id, organization_id, interview_id, "
                    "question_id, kind, language, content, size) VALUES (:id, :org, :iv, :q, "
                    "'code', 'python', :code, :size)"
                ),
                {
                    "id": uuid7(),
                    "org": scene.organization_id,
                    "iv": scene.interview_id,
                    "q": question,
                    "code": code,
                    "size": len(code),
                },
            )


async def evaluate(app_db: Database, scene: Any) -> Evaluation:
    evaluation = await evaluate_interview(
        app_db, mock_ai(app_db).llm, scene.organization_id, scene.interview_id
    )
    assert evaluation is not None and evaluation.status == "ready"
    return evaluation


async def rows_of(app_db: Database, scene: Any, evaluation: Evaluation) -> dict[Any, Any]:
    async with app_db.tenant(scene.organization_id) as session:
        rows = await session.scalars(
            select(QuestionEvaluation).where(QuestionEvaluation.evaluation_id == evaluation.id)
        )
        return {row.question_id: row for row in rows}


async def test_a_question_the_candidate_let_pass_is_stored_as_not_answered(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await unanswer(admin_engine, scene, "python")
    evaluation = await evaluate(app_db, scene)

    rows = await rows_of(app_db, scene, evaluation)
    silent = rows[scene.questions["python"]]
    assert float(silent.overall_score) == 0 and silent.flags == ["not_answered"]
    assert silent.model == "none" and evaluation.model == "mock-llm"
    assert "none" not in evaluation.pinned["models"]
    skills = {item["skill"]: item for item in evaluation.skills}
    assert (skills["Python"]["score"], skills["Python"]["not_answered"]) == (0.0, 1)
    assert evaluation.withheld_reason is None and evaluation.overall_score is not None
    assert float(evaluation.overall_score) == pytest.approx(
        0.6 * skills["PostgreSQL"]["score"], abs=0.01
    )
    coverage = evaluation.summary["coverage"]
    assert (coverage["skill_weight"], coverage["answered"], coverage["not_answered"]) == (1.0, 1, 1)
    assert "skill_not_answered:Python" in evaluation.flags


async def test_silence_scores_less_than_a_weak_try(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    organization = await make_organization("Acme")
    tried = await make_completed_interview(organization)  # its Python answer is a weak one
    quiet = await make_completed_interview(organization)
    await unanswer(admin_engine, quiet, "python")
    one, other = await evaluate(app_db, tried), await evaluate(app_db, quiet)
    assert one.overall_score is not None and other.overall_score is not None
    assert one.overall_score > other.overall_score


async def test_too_little_assessed_stores_no_overall_score_but_the_reason(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    # Our side failed at the PostgreSQL question: it and its follow-up are nobody's fault.
    await unanswer(admin_engine, scene, "postgres", "follow_up", status="skipped", at_end=True)
    await set_interview(admin_engine, scene, ended_reason="technical")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interview_questions SET position = position - 10 WHERE id = :q"),
            {"q": scene.questions["python"]},
        )
        await conn.execute(text("DELETE FROM outbox_events"))
    evaluation = await evaluate(app_db, scene)

    assert evaluation.overall_score is None and evaluation.withheld_reason == "low_coverage"
    overall, coverage = evaluation.summary["overall"], evaluation.summary["coverage"]
    assert overall["withheld_reason"] == "low_coverage" and overall["provisional"] is not None
    assert coverage["skill_weight"] == 0.4 and coverage["not_assessed"] == ["PostgreSQL"]
    assert {item["excused"] for item in coverage["excused"]} == {"technical"}
    rows = await rows_of(app_db, scene, evaluation)
    assert set(rows) == {scene.questions["python"]}  # an excused question has no score at all
    async with admin_engine.begin() as conn:
        payload = await conn.scalar(
            text(
                "SELECT payload FROM outbox_events WHERE topic = 'evaluation.completed' "
                "AND payload->>'interview_id' = :id"
            ),
            {"id": str(scene.interview_id)},
        )
    assert payload["overall_score"] is None and payload["withheld_reason"] == "low_coverage"
    assert "provisional" not in json.dumps(payload)


async def test_an_ending_on_the_open_question_excuses_it(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await unanswer(admin_engine, scene, "python", status="skipped", at_end=True)
    await set_interview(admin_engine, scene, ended_reason="candidate_ended")
    evaluation = await evaluate(app_db, scene)
    # 60 percent of the weight was assessed: just enough for a score.
    assert evaluation.withheld_reason is None and evaluation.overall_score is not None
    [excused] = evaluation.summary["coverage"]["excused"]
    assert excused["excused"] == "interview_ended"
    assert excused["question_id"] == str(scene.questions["python"])


@pytest.mark.parametrize(("weight", "counted"), [(None, False), (30, True)])
async def test_the_coding_score_counts_by_the_interviews_weight(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
    weight: int | None,
    counted: bool,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    coding = {"enabled": True} | ({"weight": weight} if weight is not None else {})
    await set_interview(
        admin_engine, scene, policy={**await policy_of(app_db, scene), "coding": coding}
    )
    await add_coding(admin_engine, scene, CODE)
    evaluation = await evaluate(app_db, scene)
    overall = evaluation.summary["overall"]
    assert overall["coding_counted"] is counted and overall["coding_weight"] == (weight or 0)
    assert evaluation.pinned["coding_weight"] == (weight or 0)
    share = (weight or 0) / 100
    expected = (1 - share) * overall["answers"] + share * overall["coding_points"] / 10
    assert float(evaluation.overall_score or 0) == pytest.approx(expected, abs=0.01)

    # A pinned re-run uses the weight it was made with, whatever the interview says now.
    await set_interview(
        admin_engine,
        scene,
        policy={**await policy_of(app_db, scene), "coding": {"enabled": True, "weight": 50}},
    )
    rerun = await rerun_pinned(
        app_db, mock_ai(app_db).llm, scene.organization_id, scene.interview_id, None
    )
    assert rerun.overall_score == evaluation.overall_score


async def test_a_coding_question_with_no_code_counts_zero(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    policy = {**await policy_of(app_db, scene), "coding": {"enabled": True, "weight": 50}}
    await set_interview(admin_engine, scene, policy=policy)
    await add_coding(admin_engine, scene, None, status="timed_out")
    evaluation = await evaluate(app_db, scene)
    overall = evaluation.summary["overall"]
    assert overall["coding_points"] == 0.0 and "coding_not_answered" in evaluation.flags
    assert float(evaluation.overall_score or 0) == pytest.approx(overall["answers"] / 2, abs=0.01)


async def test_an_answer_heard_badly_is_flagged_for_a_person(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    question = scene.questions["postgres"]
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE transcript_segments SET confidence = CASE WHEN question_id = :q "
                "THEN 0.55 ELSE 0.97 END WHERE interview_id = :iv AND speaker = 'candidate'"
            ),
            {"q": question, "iv": scene.interview_id},
        )
    evaluation = await evaluate(app_db, scene)
    assert "low_transcript_confidence" in evaluation.flags
    transcript = evaluation.summary["transcript_confidence"]
    assert transcript["low"] == [str(question)]
    assert transcript["questions"][str(question)] == 0.55
    rows = await rows_of(app_db, scene, evaluation)
    assert "low_transcript_confidence" in rows[question].flags
    assert "low_transcript_confidence" not in rows[scene.questions["python"]].flags


async def test_answers_judged_by_the_live_backup_are_judged_again_by_the_full_model(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    question = scene.questions["postgres"]
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE interview_answers SET quality = 'weak', analysis = "
                '\'{"source": "heuristic", "completeness": 0.1}\' WHERE question_id = :q'
            ),
            {"q": question},
        )
    ai = mock_ai(app_db)
    tiers: list[str] = []
    llm = mock_llm(ai)
    complete = llm.complete

    async def watched(ctx: Any, messages: Any, schema: Any, **options: Any) -> Any:
        if ctx.purpose in (PURPOSE, CODING_PURPOSE):
            tiers.append(options.get("tier", "fast"))
        return await complete(ctx, messages, schema, **options)

    llm.complete = watched  # type: ignore[method-assign]
    evaluation = await evaluate_interview(app_db, llm, scene.organization_id, scene.interview_id)
    assert evaluation is not None and tiers == ["strong"] * 3
    assert evaluation.summary["live_fallback"] == [str(question)]
    rows = await rows_of(app_db, scene, evaluation)
    assert rows[question].model == "mock-llm" and float(rows[question].overall_score) > 6


async def test_an_older_evaluation_is_repeated_by_its_own_rules(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    """`evaluation-v1` left unanswered questions out and never withheld a score. A pinned re-run
    still does exactly that, with the prompts and the rubric of its day."""
    scene = await make_completed_interview(await make_organization("Acme"))
    await unanswer(admin_engine, scene, "python")
    evaluation = await evaluate(app_db, scene)
    old = {
        **evaluation.pinned,
        "rubric": {**evaluation.pinned["rubric"], "base": "dimensions-v1"},
        "synthesis_prompt_version": "evaluation-synthesis-v1",
        "coding_prompt_version": "evaluation-coding-v2",
    }
    old.pop("coding_weight")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE evaluations SET evaluation_version = 'evaluation-v1', "
                "rubric_version = replace(rubric_version, 'dimensions-v2', 'dimensions-v1'), "
                "pinned = CAST(:pinned AS jsonb) WHERE id = :id"
            ),
            {"pinned": json.dumps(old), "id": evaluation.id},
        )
    rerun = await rerun_pinned(
        app_db, mock_ai(app_db).llm, scene.organization_id, scene.interview_id, None
    )
    assert rerun.evaluation_version == "evaluation-v1"
    assert rerun.rubric_version.startswith("dimensions-v1+w")
    skills = {item["skill"]: item["score"] for item in rerun.skills}
    assert skills["Python"] is None and float(rerun.overall_score or 0) == skills["PostgreSQL"]
    assert rerun.withheld_reason is None and "coverage" not in rerun.summary
    assert scene.questions["python"] not in await rows_of(app_db, scene, rerun)


# The full model is away: the interview waits for it.


async def give_up(app_db: Database, scene: Any) -> None:
    ai = mock_ai(app_db)
    payload = {"action": "evaluate", "interview_id": str(scene.interview_id)}
    for _ in range(5):
        mock_llm(ai).failures.append(AiUnavailable("down"))
        with pytest.raises(AiUnavailable):
            await handle_evaluation_event(app_db, ai, scene.organization_id, payload)
    await give_up_evaluation(app_db, scene.organization_id, payload)


async def queued(engine: AsyncEngine, scene: Any) -> int:
    async with engine.begin() as conn:
        return int(
            await conn.scalar(
                text(
                    "SELECT count(*) FROM outbox_events WHERE topic = 'evaluation' "
                    "AND payload->>'interview_id' = :id"
                ),
                {"id": str(scene.interview_id)},
            )
            or 0
        )


async def test_an_evaluation_the_model_could_not_finish_waits_and_is_asked_for_again(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await give_up(app_db, scene)
    async with app_db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        assert interview.status == "completed"
        # Nothing was stored as a score, rough or not.
        assert (await session.scalars(select(QuestionEvaluation))).all() == []
    # The worker looks in every organisation, and other tests leave theirs: count this interview's.
    worker, now = UnfinishedEvaluations(app_db), datetime.now(UTC)
    before = await queued(admin_engine, scene)
    await worker.run_once(now + RETRY_FIRST - timedelta(minutes=1))
    assert await queued(admin_engine, scene) == before
    await worker.run_once(now + RETRY_FIRST + timedelta(minutes=1))
    assert await queued(admin_engine, scene) == before + 1
    # Asked once, and not again while that request waits.
    await worker.run_once(now + RETRY_FIRST + timedelta(minutes=2))
    assert await queued(admin_engine, scene) == before + 1
    async with app_db.tenant(scene.organization_id) as session:
        trail = await session.scalars(
            select(InterviewEvent.action).where(InterviewEvent.interview_id == scene.interview_id)
        )
        assert list(trail).count(RETRY_EVENT) == 1
    evaluation = await evaluate(app_db, scene)  # the model is back
    assert evaluation.overall_score is not None
    asked = await queued(admin_engine, scene)
    await worker.run_once(now + timedelta(hours=8))
    assert await queued(admin_engine, scene) == asked


async def test_after_a_week_a_person_has_to_ask(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    scene = await make_completed_interview(await make_organization("Acme"))
    await give_up(app_db, scene)
    late = datetime.now(UTC) + RETRY_FOR + timedelta(hours=1)
    before = await queued(admin_engine, scene)
    await UnfinishedEvaluations(app_db).run_once(late)
    assert await queued(admin_engine, scene) == before


def test_the_wait_doubles_after_each_round_up_to_a_limit() -> None:
    start = datetime(2026, 12, 22, tzinfo=UTC)
    waits = [next_try_at(start, failures) - start for failures in (1, 5, 6, 10, 15, 20, 25, 500)]
    half = timedelta(minutes=30)
    assert waits == [half, half, half * 2, half * 2, half * 4, half * 8, RETRY_MOST, RETRY_MOST]
