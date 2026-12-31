"""Support tools over HTTP (SP-23, ADR-0174): the candidate reports a technical problem from the
interview app, and the hiring team reads it with the interview's technical history."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.support.reports import LOG_MAX
from hirevion_interview_simulator.client import SimulatorError

from .test_live_help_api import Help, api, live

__all__ = ["api", "live"]
pytestmark = pytest.mark.db

LOG = "09:00:00Z recording: screen-1 stopped: device lost"


async def test_from_the_candidates_report_to_its_end(live: Help) -> None:
    sent = await live.desktop.report_problem(live.interview, "The screen went black", LOG)
    assert sent["reference"].startswith("IV-") and sent["reference"].endswith("-1")
    kept = datetime.fromisoformat(sent["kept_until"]) - datetime.now(UTC)
    assert timedelta(days=29) < kept <= timedelta(days=30)

    path = f"/interviews/{live.interview}/diagnostics"
    found = await live.recruiter.ok("GET", path)
    (report,) = found["reports"]
    assert (report["reference"], report["note"]) == (sent["reference"], "The screen went black")
    assert report["log_characters"] == len(LOG) and report["closed_at"] is None
    # The log itself is asked for, so that opening it is on record.
    assert "device lost" not in json.dumps(found)
    assert (found["app_version"], found["os"]) == ("1.0.0", "Windows 11")
    assert [entry["area"] for entry in found["history"]][-1] == "report"

    one = f"/problem-reports/{report['id']}"
    assert (await live.recruiter.ok("GET", f"{one}/log"))["log"] == LOG
    closed = await live.recruiter.ok("POST", f"{one}/close")
    assert closed["closed_at"] and closed["closed_by"]
    assert (await live.recruiter.ok("GET", path))["reports"][0]["closed_by"] == closed["closed_by"]

    news = await live.recruiter.ok("GET", "/notifications")
    (told,) = [row for row in news["items"] if row["kind"] == "problem_reported"]
    assert told["link"] == f"/interviews?technical={live.interview}"


async def test_the_file_for_support(live: Help) -> None:
    await live.desktop.report_problem(live.interview, "Please call me", LOG)
    answer = await live.recruiter.call("GET", f"/interviews/{live.interview}/diagnostics/file")
    assert answer.status_code == 200
    assert answer.headers["content-disposition"].startswith('attachment; filename="IV-')
    assert answer.headers["cache-control"] == "no-store"
    file = answer.json()
    assert file["reports"][0]["log"] == LOG and file["reports"][0]["has_note"]
    assert "call me" not in answer.text and live.interview not in answer.text


async def test_a_log_as_long_as_it_may_be_arrives(live: Help) -> None:
    await live.desktop.report_problem(live.interview, "", "é" * LOG_MAX)
    with pytest.raises(SimulatorError) as refused:
        await live.desktop.report_problem(live.interview, "", "x" * (LOG_MAX + 1))
    assert refused.value.status == 422


async def test_without_agreement_nothing_is_kept(live: Help) -> None:
    with pytest.raises(SimulatorError) as refused:
        await live.desktop.report_problem(live.interview, "Help", LOG, agreed_to="no")
    assert (refused.value.status, refused.value.code) == (422, "not-agreed")
    found = await live.recruiter.ok("GET", f"/interviews/{live.interview}/diagnostics")
    assert found["reports"] == []


async def test_a_colleague_without_the_interview_sees_nothing(
    live: Help, make_user: Any, admin_engine: AsyncEngine
) -> None:
    await live.desktop.report_problem(live.interview, "", LOG)
    found = await live.recruiter.ok("GET", f"/interviews/{live.interview}/diagnostics")
    report = found["reports"][0]["id"]
    other = await make_user(live.org, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": other}
        )
    colleague = await live.sign_in(live.org, other)
    for method, path in (
        ("GET", f"/interviews/{live.interview}/diagnostics"),
        ("GET", f"/interviews/{live.interview}/diagnostics/file"),
        ("GET", f"/problem-reports/{report}/log"),
        ("POST", f"/problem-reports/{report}/close"),
    ):
        assert (await colleague.call(method, path)).status_code == 404, path
