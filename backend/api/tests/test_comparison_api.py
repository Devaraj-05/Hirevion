"""Candidates side by side over HTTP (Q84): in the reader's order, with what is missing said as
such, only for candidates of the job, and never past the reader's permissions."""

from __future__ import annotations

import csv
import io
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database

from .test_fair_scores_api import evaluated, withheld_interview

pytestmark = pytest.mark.db


async def same_job(engine: AsyncEngine, first: Any, second: Any) -> None:
    """Puts the second scene's candidate in the first one's job."""
    async with engine.begin() as conn:
        await conn.execute(text("SET session_replication_role = replica"))
        for table in ("applications", "interviews"):
            await conn.execute(
                text(f"UPDATE {table} SET job_id = :job WHERE candidate_id = :who"),  # noqa: S608
                {"job": first.hiring.job_id, "who": second.hiring.candidate_id},
            )
        await conn.execute(text("SET session_replication_role = DEFAULT"))


async def pair(app_db: Database, engine: AsyncEngine, make: Any, org: Any) -> tuple[Any, Any]:
    """One candidate with a score, and one whose score is withheld, in one job."""
    whole = await make(org)
    await evaluated(app_db, whole)
    part = await withheld_interview(app_db, engine, make, org)
    await same_job(engine, whole, part)
    return whole, part


def path(scene: Any, tail: str = "") -> str:
    return f"/api/v1/jobs/{scene.hiring.job_id}/comparison{tail}"


def chosen(*scenes: Any) -> list[tuple[str, str]]:
    return [("application", str(scene.hiring.application_id)) for scene in scenes]


async def test_two_candidates_side_by_side_in_the_order_asked_for(
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    whole, part = await pair(app_db, admin_engine, make_completed_interview, org)
    client = await signed_in(org, whole.hiring.recruiter_id)
    response = await client.get(path(whole), params=chosen(part, whole))
    assert response.status_code == 200, response.text
    body = response.json()
    assert [c["application_id"] for c in body["candidates"]] == [
        str(part.hiring.application_id),
        str(whole.hiring.application_id),
    ]
    withheld, scored = body["candidates"]
    # A withheld score is said to be withheld; it is never a number and never a zero.
    assert withheld["interview"]["overall"] == {
        "state": "withheld",
        "value": None,
        "changed": False,
    }
    assert withheld["interview"]["withheld_reason"] == "low_coverage"
    assert withheld["interview"]["coverage"] == 0.4
    assert scored["interview"]["overall"]["state"] == "scored"
    assert scored["interview"]["overall"]["value"] > 0
    assert {s["name"] for s in scored["interview"]["skills"]} == {"PostgreSQL", "Python"}
    skills = {s["name"]: s["score"]["state"] for s in withheld["interview"]["skills"]}
    assert skills.get("PostgreSQL", "not_measured") == "not_measured"
    # Quotes come with their moment in the recording.
    assert scored["interview"]["quotes"]
    assert all(quote["at_ms"] is not None for quote in scored["interview"]["quotes"])
    assert scored["interview"]["coding"]["state"] == "not_asked"
    assert scored["interview"]["integrity"]["watched"] is False
    assert scored["resume"] is None  # these two were never screened: said, not made up
    # Nothing says who is ahead.
    assert not {"rank", "best", "winner", "recommended"} & (set(body) | set(scored))


async def test_it_takes_two_to_four_different_candidates_of_the_job(
    signed_in: Any, make_organization: Any, make_hiring: Any
) -> None:
    org = await make_organization("Acme")
    first, other_job = await make_hiring(org), await make_hiring(org)
    client = await signed_in(org, first.recruiter_id)
    url = f"/api/v1/jobs/{first.job_id}/comparison"
    one = [("application", str(first.application_id))]
    assert (await client.get(url)).status_code == 422
    assert (await client.get(url, params=one)).status_code == 422
    assert (await client.get(url, params=one * 2)).json()["code"] == "same-candidate-twice"
    wrong = [*one, ("application", str(other_job.application_id))]
    missing = await client.get(url, params=wrong)
    assert (missing.status_code, missing.json()["code"]) == (404, "application-not-found")


async def test_another_organisation_and_a_reader_out_of_reach_get_nothing(
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    make_organization: Any,
    make_user: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    whole, part = await pair(app_db, admin_engine, make_completed_interview, org)
    other = await make_organization("Globex")
    stranger = await signed_in(other, await make_user(other, roles=["recruiter"]))
    assert (await stranger.get(path(whole), params=chosen(whole, part))).status_code == 404


async def test_whoever_scores_one_of_them_blind_sees_nothing_of_that_interview(
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    make_organization: Any,
    make_user: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    whole, part = await pair(app_db, admin_engine, make_completed_interview, org)
    reviewer = await signed_in(org, await make_user(org, roles=["org_admin"]))
    opened = await reviewer.post(f"/api/v1/interviews/{whole.interview_id}/score-sheets", json={})
    assert opened.status_code in (200, 201), opened.text
    body = (await reviewer.get(path(whole), params=chosen(whole, part))).json()
    blind, open_ = body["candidates"]
    assert blind["interview"]["overall"] == {"state": "hidden", "value": None, "changed": False}
    assert blind["interview"]["skills"] == [] and blind["interview"]["quotes"] == []
    assert blind["interview"]["strengths"] == [] and blind["interview"]["integrity"] is None
    assert blind["people_hidden"] is True and blind["people"] == []
    assert open_["interview"]["overall"]["state"] == "withheld"


async def test_the_sheet_lines_up_the_same_rows_and_can_leave_out_the_names(
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    audit_count: Any,
    make_organization: Any,
    make_completed_interview: Any,
) -> None:
    org = await make_organization("Acme")
    whole, part = await pair(app_db, admin_engine, make_completed_interview, org)
    client = await signed_in(org, whole.hiring.recruiter_id)
    response = await client.get(path(whole, "/export"), params=chosen(whole, part))
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == ["Compared", "Asha Rao", "Asha Rao"]
    sheet = {row[0]: row[1:] for row in rows[1:]}
    assert all(len(row) == 3 for row in rows)
    assert sheet["Interview score"][1].startswith("Withheld")
    assert float(sheet["Interview score"][0]) > 0
    assert sheet["Interview skill: PostgreSQL"][1] == "Not measured"
    assert sheet["Resume score"] == ["Not screened yet", "Not screened yet"]
    assert await audit_count(org, "comparison.exported") == 1
    unnamed = await client.get(
        path(whole, "/export"), params=[*chosen(whole, part), ("names", "false")]
    )
    assert unnamed.text.splitlines()[0] == "Compared,Candidate 1,Candidate 2"
    # An export needs a recent password.
    stale = await signed_in(org, whole.hiring.recruiter_id, stepped_up=False)
    refused = await stale.get(path(whole, "/export"), params=chosen(whole, part))
    assert (refused.status_code, refused.json()["code"]) == (403, "step-up-required")
