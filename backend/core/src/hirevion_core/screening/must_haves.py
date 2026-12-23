"""A job's must-haves and whom they turn away (audit Q32, ADR-0133).

A must-have (a gate skill, or a requirement that isn't only flagged) takes somebody out of the
eligible ones by itself, whatever the rest of the resume says. Each one that asks for something
good people often leave out costs some of them, and the losses multiply: when every must-have is
met by 85 of 100 suitable people, six of them leave 38. So more than `LIMIT`, or must-haves that
turn away nearly everybody who applied, get a warning. It changes nothing by itself."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import Application, Job, JobRequirement, JobSkill, ScreeningResult
from hirevion_core.screening import config, eligibility
from hirevion_core.screening.engine import criteria_of
from hirevion_core.screening.verification import verifications

LIMIT = 5
MOST_SHARE = 0.8
MOST_LEAST = 10
"""Fewer people than this say nothing about the must-haves."""

Warning_ = Literal["too_many", "turns_most_away"]


@dataclass(frozen=True, slots=True)
class MustHave:
    key: str
    kind: str
    label: str
    on_fail: str
    """`not_eligible` turns people away; `review` asks a person to look."""
    failed: int = 0
    """People whose resume doesn't meet it."""
    alone: int = 0
    """Those of them who meet every other one that turns people away."""


@dataclass(frozen=True, slots=True)
class MustHaves:
    items: list[MustHave]
    checked: int = 0
    """People checked against the must-haves as they are now."""
    turned_away: int = 0
    warnings: list[Warning_] = field(default_factory=list)
    limit: int = LIMIT


def warnings_of(number: int, checked: int, turned_away: int) -> list[Warning_]:
    out: list[Warning_] = []
    if number > LIMIT:
        out.append("too_many")
    if checked >= MOST_LEAST and turned_away >= MOST_SHARE * checked:
        out.append("turns_most_away")
    return out


def count(gates: Sequence[Mapping[str, Any]], people: Iterable[Mapping[str, str]]) -> MustHaves:
    """`gates` are eligibility items as `eligibility.assess` lists them; each person is their
    status for each gate's key. Somebody screened before a gate was added hasn't been checked
    against it, so they don't count until they're screened again."""
    strict = {gate["key"] for gate in gates if gate["on_fail"] == "not_eligible"}
    failed: dict[str, int] = defaultdict(int)
    alone: dict[str, int] = defaultdict(int)
    checked = turned_away = 0
    for statuses in people:
        if any(gate["key"] not in statuses for gate in gates):
            continue
        checked += 1
        missed = [key for key, status in statuses.items() if status == "fail"]
        for key in missed:
            failed[key] += 1
        blocking = [key for key in missed if key in strict]
        turned_away += bool(blocking)
        if len(blocking) == 1:
            alone[blocking[0]] += 1
    items = [
        MustHave(
            key=gate["key"],
            kind=gate["kind"],
            label=gate["label"],
            on_fail=gate["on_fail"],
            failed=failed[gate["key"]],
            alone=alone[gate["key"]],
        )
        for gate in gates
    ]
    return MustHaves(items, checked, turned_away, warnings_of(len(items), checked, turned_away))


async def must_haves(session: AsyncSession, job: Job, *, people: bool = True) -> MustHaves:
    """The job's must-haves as they are now. `people` counts whom they turn away, with the
    recruiters' verifications, from what screening found."""
    skills = (
        await session.scalars(
            select(JobSkill).where(JobSkill.job_id == job.id).order_by(JobSkill.position)
        )
    ).all()
    requirements = (
        await session.scalars(
            select(JobRequirement)
            .where(JobRequirement.job_id == job.id)
            .order_by(JobRequirement.position)
        )
    ).all()
    settings = await config.effective(session, job.id)
    criteria = criteria_of(job, skills, requirements, gate_policy=settings.policies["gate_skills"])
    gates = [
        item
        for item in eligibility.assess(criteria, None)["items"]
        if item["mandatory"] and item["on_fail"] != "flag"
    ]
    if not gates or not people:
        return count(gates, [])
    item = func.jsonb_array_elements(ScreeningResult.eligibility["items"]).table_valued("value")
    key, status = item.c.value.op("->>")("key"), item.c.value.op("->>")("status")
    rows = await session.execute(
        select(Application.id, key, status)
        .select_from(Application)
        .join(ScreeningResult, ScreeningResult.id == Application.screening_result_id)
        .join(item, key.in_([gate["key"] for gate in gates]))
        .where(Application.job_id == job.id)
    )
    found: dict[UUID, dict[str, str]] = defaultdict(dict)
    for application_id, name, value in rows:
        found[application_id][name] = value
    for application_id, words in (await verifications(session, job_id=job.id)).items():
        for name, word in words.items():
            if name in found.get(application_id, {}):
                found[application_id][name] = word.status
    return count(gates, found.values())


__all__ = ["LIMIT", "MustHave", "MustHaves", "count", "must_haves", "warnings_of"]
