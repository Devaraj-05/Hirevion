"""`hv eval-interviews`, `hv eval-consistency`, `hv eval-agreement` and `hv eval-rerun` (SP-10,
ADR-0031, ADR-0107).

`eval-interviews` runs the interview evaluator over the labelled synthetic set and applies the
gate: thresholds, the committed baseline and the prompt lint. By default it uses the mock
profile, whose deterministic grader follows the prompt as written, so it needs no keys and no
database and runs in CI; `--live` sends the same sets through the same gate with the configured
vendor. A candidate prompt (`--prompt-version`, `--prompt-file`) is tried against the baseline of
the one in force.

`eval-consistency` scores the same synthetic interviews several times and reports how far the
scores move. `eval-agreement` compares the scores people gave blind, with each other and with the
AI's, from the database.

A live run always leaves a report that names its models. A mock report can't be written over a
live one, nor the other way round (`report_target`), so nobody mistakes one for the other.

`eval-rerun` repeats an interview's evaluation with the prompt, rubric weights and skill plan it
recorded and reports the difference.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import text

from hirevion_core.ai import build_ai
from hirevion_core.ai.openai_compat import OpenAICompatible
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.ai.types import LLMService
from hirevion_core.db.session import Database, create_database
from hirevion_core.evaluation import registry
from hirevion_core.evaluation.compare import Tolerance
from hirevion_core.evaluation.consistency import ConsistencyRun, run_consistency
from hirevion_core.evaluation.harness import (
    MOCK,
    EvalRun,
    GateResult,
    Thresholds,
    baseline_document,
    baseline_name,
    gate,
    load_baseline,
    profile_of_report,
    run_eval,
)
from hirevion_core.evaluation.human_agreement import agreement_report
from hirevion_core.evaluation.offline import MemoryRecorder, offline_llm
from hirevion_core.evaluation.service import rerun_pinned
from hirevion_core.governance.retention import organizations
from hirevion_core.models import Evaluation, Organization
from hirevion_core.settings import load_core_settings


class NotUsable(Exception):
    """The command can't run as asked (an unknown prompt name, a mock profile with --live)."""


@dataclass(frozen=True, slots=True)
class GateRun:
    run: EvalRun
    result: GateResult
    profile: str


LIVE_CONCURRENCY = 4
"""How many live calls run at once; the mock's order is kept simple with one."""


def baseline_path(profile: str = MOCK) -> Path:
    folder = files("hirevion_core.evaluation") / "eval_set"
    return Path(str(folder / baseline_name(profile)))


def report_target(
    report: Path | None, *, live: bool, kind: str, root: Path, today: datetime | None = None
) -> Path | None:
    """Where the report goes: the file asked for, or `docs/evals/<date>-<kind>-live.md` for a
    live run, which always leaves one. Refuses, before anything is spent, a file that holds the
    other kind of run."""
    if report is None:
        if not live:
            return None
        report = root / "docs" / "evals" / f"{(today or datetime.now(UTC)):%Y-%m-%d}-{kind}-live.md"
    target = report if report.is_absolute() else Path.cwd() / report
    if target.is_file():
        profile = profile_of_report(target.read_text(encoding="utf-8"))
        if live and profile == MOCK:
            raise NotUsable(f"{target} holds a mock report; give the live one its own file")
        if not live and profile is not None and profile != MOCK:
            raise NotUsable(f"{target} holds a live report; a mock run can't replace it")
    return target


def write_report(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


@asynccontextmanager
async def evaluator_llm(live: bool) -> AsyncIterator[tuple[LLMService, MemoryRecorder, str]]:
    """The model the harness talks to, its recorded calls and the profile's name."""
    if not live:
        mock, recorder = offline_llm()
        yield mock, recorder, MOCK
        return
    settings = load_ai_settings()
    if settings.profile == MOCK:
        raise NotUsable("HV_AI_PROFILE is mock; choose dev or production for --live")
    recorder = MemoryRecorder(settings)
    # The interview route's provider: the model that evaluates real interviews (ADR-0034).
    provider = settings.interview_provider if settings.profile == "dev" else "openai"
    compat = OpenAICompatible(settings, recorder, provider)
    try:
        yield compat, recorder, settings.profile
    finally:
        await compat.aclose()


async def run_gate(
    *,
    live: bool = False,
    prompt_version: str | None = None,
    prompt_file: Path | None = None,
    rubric_version: str | None = None,
    use_baseline: bool = True,
    thresholds: Thresholds | None = None,
    coding_prompt_version: str | None = None,
) -> GateRun:
    name = prompt_version or registry.ACTIVE_QUESTION_PROMPT
    text_override: str | None = None
    if prompt_file is not None:
        text_override, name = prompt_file.read_text(encoding="utf-8"), prompt_file.stem
    async with evaluator_llm(live) as (llm, recorder, profile):
        try:
            run = await run_eval(
                llm,
                prompt_version=name,
                prompt_text=text_override,
                rubric_base=rubric_version or registry.ACTIVE_RUBRIC,
                recorder_rows=recorder.rows,
                coding_prompt_version=coding_prompt_version or registry.ACTIVE_CODING_PROMPT,
                concurrency=LIVE_CONCURRENCY if live else 1,
            )
        except registry.UnknownVersion as error:
            raise NotUsable(str(error)) from error
    result = gate(run, thresholds, load_baseline(profile) if use_baseline else None)
    return GateRun(run, result, profile)


async def check_consistency(*, live: bool, runs: int) -> tuple[ConsistencyRun, str]:
    async with evaluator_llm(live) as (llm, recorder, profile):
        run = await run_consistency(
            llm,
            runs=runs,
            recorder_rows=recorder.rows,
            concurrency=LIVE_CONCURRENCY if live else 1,
        )
    return run, profile


def update_baseline(run: EvalRun, profile: str = MOCK) -> Path:
    path = baseline_path(profile)
    path.write_text(
        json.dumps(baseline_document(run, profile), indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


async def agreement_of(db: Database, slug: str | None = None) -> dict[str, dict[str, Any]]:
    """Each organisation's human agreement by its slug; only `slug`'s when one is given."""
    found: dict[str, dict[str, Any]] = {}
    for organization_id in await organizations(db):
        async with db.tenant(organization_id) as session:
            organization = await session.get(Organization, organization_id)
            if organization is None or (slug is not None and organization.slug != slug):
                continue
            found[organization.slug] = await agreement_report(session)
    if slug is not None and not found:
        raise NotUsable(f"No active organisation {slug}")
    return found


async def human_agreement(slug: str | None) -> dict[str, dict[str, Any]]:
    db = create_database(load_core_settings(), "app")
    try:
        return await agreement_of(db, slug)
    finally:
        await db.dispose()


async def rerun(interview_id: UUID, tolerance: Tolerance) -> Evaluation:
    """Repeats the interview's evaluation with its pinned versions, as the system."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    ai = build_ai(load_ai_settings(), db)
    try:
        async with admin.unscoped() as session:
            organization = await session.scalar(
                text("SELECT organization_id FROM interviews WHERE id = :id"), {"id": interview_id}
            )
        if organization is None:
            raise NotUsable(f"No interview {interview_id}")
        return await rerun_pinned(
            db, ai.llm, UUID(str(organization)), interview_id, None, tolerance
        )
    finally:
        await ai.aclose()
        await db.dispose()
        await admin.dispose()
