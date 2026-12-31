"""The chaos drills' side of the stack (B5, ADR-0106): a fresh interview for the desktop app,
and what the server holds afterwards. Development only; it refuses production.

    uv run python ai-interviewer-desktop/e2e/drills/stack.py config
    uv run python ai-interviewer-desktop/e2e/drills/stack.py seed <label>
    uv run python ai-interviewer-desktop/e2e/drills/stack.py verify <interview id>
    uv run python ai-interviewer-desktop/e2e/drills/stack.py abandon <interview id>
    uv run python ai-interviewer-desktop/e2e/drills/stack.py say <interview id> <words>

Each prints one JSON object. `config` names the blob storage account and where the server
reaches it, for the drill's storage proxy. `seed` makes the test candidate's
interview (`hv test-interview --no-coding`) and gives its job a unique title, so the
app's list shows which one the drill takes; it also lists the candidate's interviews still
running, since the app rejoins the first of them after a restart. `verify` reads the
interview's status, its questions and answers, every recording track's segments (what is
acknowledged, what is missing) and the proctoring events, straight from the database.
`abandon` ends a drill's interview that a failed drill left running.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import pairwise
from typing import Any
from uuid import UUID

from sqlalchemy import select, text

RUNNING = ("in_progress", "interrupted")


def _admin() -> Any:
    from hirevion_core.db.session import create_database
    from hirevion_core.settings import load_core_settings

    return create_database(load_core_settings(), "admin")


def config() -> dict[str, Any]:
    from hirevion_core.storage.service import load_storage_settings

    storage = load_storage_settings()
    return {
        "storage_account": storage.azure_storage_account,
        "storage_endpoint": storage.internal_endpoint,
    }


async def seed(label: str) -> dict[str, Any]:
    from hirevion_devcli.cli import (
        TEST_CANDIDATE_EMAIL,
        TEST_CANDIDATE_PASSWORD,
        seed_test_interview,
    )

    interview_id = await seed_test_interview(coding=False, browser=False)
    title = f"Drill {label} {secrets.token_hex(3)}"
    database = _admin()
    try:
        async with database.unscoped() as session:
            running = (
                await session.scalars(
                    text(
                        "SELECT i.id FROM interviews i "
                        "JOIN applications a ON a.id = i.application_id "
                        "JOIN candidates c ON c.id = a.candidate_id "
                        "WHERE lower(c.email) = :email AND i.status = ANY(:running)"
                    ),
                    {"email": TEST_CANDIDATE_EMAIL, "running": list(RUNNING)},
                )
            ).all()
            await session.execute(
                text(
                    "UPDATE jobs SET title = :title "
                    "WHERE id = (SELECT job_id FROM interviews WHERE id = :interview)"
                ),
                {"title": title, "interview": UUID(interview_id)},
            )
    finally:
        await database.dispose()
    return {
        "interview_id": interview_id,
        "job_title": title,
        "email": TEST_CANDIDATE_EMAIL,
        "password": TEST_CANDIDATE_PASSWORD,
        "running": [str(found) for found in running],
    }


async def say(interview_id: str, text_: str) -> dict[str, Any]:
    """Speaks for the candidate, as the voice agent would hear it: no agent runs in a drill
    (ADR-0104: every answer is spoken). The first words are met by the greeting."""
    from hirevion_core.models import InterviewQuestion
    from hirevion_devcli.interview_sim import interviewer

    wanted = UUID(interview_id)
    database = _admin()
    try:
        async with database.unscoped() as session:
            organization_id = await session.scalar(
                text("SELECT organization_id FROM interviews WHERE id = :i"), {"i": wanted}
            )
            asked = await session.scalar(
                select(InterviewQuestion.id)
                .where(InterviewQuestion.interview_id == wanted)
                .limit(1)
            )
    finally:
        await database.dispose()
    async with interviewer(organization_id, wanted) as room:
        if asked is None:
            await room.begin()
        await room.hears(text_)
    return {"interview_id": interview_id, "said": len(text_)}


async def abandon(interview_id: str) -> dict[str, Any]:
    """Ends a drill's interview left running (or never started), through its lifecycle."""
    from hirevion_core.interviews.lifecycle import By, transition
    from hirevion_core.models.interview import Interview

    database = _admin()
    try:
        async with database.unscoped() as session:
            interview = await session.get_one(Interview, UUID(interview_id))
            before = interview.status
            target = "abandoned" if before in RUNNING else "cancelled"
            if before in (*RUNNING, "invited"):
                await transition(
                    session,
                    interview,
                    target,
                    target,
                    By("system", "chaos-drill"),
                    reason="chaos drill ended",
                )
    finally:
        await database.dispose()
    return {"interview_id": interview_id, "before": before, "status": interview.status}


def _skipped(segments: list[tuple[int, Any, int]]) -> list[dict[str, float]]:
    """Where the numbers jump, and the seconds without footage there. A recording that starts
    again goes on one number further for each ten-second window that passed (ADR-0110), so a
    number no segment ever had isn't a lost one; the judge compares it with the time."""
    ordered = sorted(segments)
    return [
        {"after": seq, "numbers": later - seq - 1, "seconds": (at - ended).total_seconds()}
        for (seq, began, ms), (later, at, _) in pairwise(ordered)
        if later - seq > 1
        for ended in (began + timedelta(milliseconds=ms),)
    ]


async def verify(interview_id: str) -> dict[str, Any]:
    wanted = UUID(interview_id)
    database = _admin()
    try:
        async with database.unscoped() as session:
            interview = (
                await session.execute(
                    text("SELECT status, started_at, completed_at FROM interviews WHERE id = :i"),
                    {"i": wanted},
                )
            ).one()
            questions = (
                await session.execute(
                    text(
                        "SELECT q.position, q.status, "
                        "(SELECT count(*) FROM interview_answers a WHERE a.question_id = q.id), "
                        "(SELECT max(a.created_at) FROM interview_answers a "
                        "WHERE a.question_id = q.id) "
                        "FROM interview_questions q WHERE q.interview_id = :i ORDER BY q.position"
                    ),
                    {"i": wanted},
                )
            ).all()
            segments = (
                await session.execute(
                    text(
                        "SELECT track, seq, state, started_at, duration_ms "
                        "FROM recording_segments "
                        "WHERE interview_id = :i ORDER BY track, seq"
                    ),
                    {"i": wanted},
                )
            ).all()
            events = (
                await session.execute(
                    text(
                        "SELECT event, origin, seq FROM proctor_events "
                        "WHERE interview_id = :i ORDER BY started_at"
                    ),
                    {"i": wanted},
                )
            ).all()
            lifecycle = (
                await session.execute(
                    text(
                        "SELECT to_status, action FROM interview_events "
                        "WHERE interview_id = :i ORDER BY created_at"
                    ),
                    {"i": wanted},
                )
            ).all()
    finally:
        await database.dispose()
    tracks: dict[str, dict[str, Any]] = defaultdict(lambda: {"seqs": [], "states": Counter()})
    for track, seq, state, _, _ in segments:
        tracks[track]["seqs"].append(seq)
        tracks[track]["states"][state] += 1
    recordings = {}
    for track, found in tracks.items():
        acknowledged = {
            seq for (t, seq, state, _, _) in segments if t == track and state == "acknowledged"
        }
        recordings[track] = {
            "segments": len(found["seqs"]),
            # What each segment covers, in order: shows a recording that stopped or has a hole.
            "spans": [
                [at.isoformat(), (at + timedelta(milliseconds=ms)).isoformat()]
                for at, ms in sorted((at, ms) for (t, _, _, at, ms) in segments if t == track)
            ],
            "acknowledged": len(acknowledged),
            "missing": sorted(set(found["seqs"]) - acknowledged),
            "skipped": _skipped([(seq, at, ms) for (t, seq, _, at, ms) in segments if t == track]),
            "states": dict(found["states"]),
        }
    client_seqs = [seq for (_, origin, seq) in events if origin == "client" and seq is not None]
    return {
        "interview_id": interview_id,
        "status": interview.status,
        "started": interview.started_at is not None,
        "completed": interview.completed_at is not None,
        "started_at": interview.started_at.isoformat() if interview.started_at else None,
        "completed_at": interview.completed_at.isoformat() if interview.completed_at else None,
        "questions": [
            {
                "position": position,
                "status": status,
                "answers": answers,
                "answered_at": at.isoformat() if at else None,
            }
            for position, status, answers, at in questions
        ],
        "recordings": recordings,
        "events": dict(Counter(event for (event, _, _) in events)),
        "duplicate_client_seqs": sorted(
            seq for seq, count in Counter(client_seqs).items() if count > 1
        ),
        "lifecycle": [{"status": status, "action": action} for status, action in lifecycle],
    }


def _production() -> bool:
    from hirevion_devcli.cli import _require_env, repo_root

    values = _require_env(repo_root())
    return (os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT")) == "production"


COMMANDS = {"seed": seed, "verify": verify, "abandon": abandon}


def main(argv: list[str]) -> int:
    if _production():
        print(json.dumps({"error": "refusing production"}))
        return 1
    if argv[1:] == ["config"]:
        print(json.dumps(config()))
        return 0
    if len(argv) == 4 and argv[1] == "say":
        print(json.dumps(asyncio.run(say(argv[2], argv[3]))))
        return 0
    if len(argv) != 3 or argv[1] not in COMMANDS:
        print(__doc__)
        return 2
    result = asyncio.run(COMMANDS[argv[1]](argv[2]))
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
