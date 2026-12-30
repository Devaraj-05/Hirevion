"""What one interview costs (C9, audit Q161; ADR-0138): from what it really used.

| Part | Used, as measured | Price |
|---|---|---|
| `questions` | the AI calls that prepared its questions | the call's own, from when it was made |
| `conversation` | the AI calls while the candidate spoke | the same |
| `evaluation` | the AI calls that evaluated it, repeats too | the same |
| `voice` | characters the interviewer spoke | the same |
| `hearing` | seconds of the candidate's speech listened to | the same |
| `call` | minutes each side was in the call | an estimate (`prices.yaml`, services) |
| `recording` | minutes of recorded conversation | an estimate |
| `storage` | gigabytes kept, for as long as the organisation keeps them | an estimate |

An AI call belongs to an interview when it says so in its `input_refs`. A part whose price is an
estimate, or a call nobody has a price for, is named as such: neither is hidden in the total.

`CostKeeper` writes each finished interview's cost down, so the averages per job and month are
quick, and the cost of keeping files is still known once retention has deleted them. Reading and
scoring the resume isn't in it: that belongs to the application, whoever is interviewed."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, cast, exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.ai.budget import LIVE_PURPOSES
from hirevion_core.ai.prices import PriceBook
from hirevion_core.db.session import Database
from hirevion_core.governance.retention import get_policy, organizations
from hirevion_core.models import (
    AiInvocation,
    Evaluation,
    Interview,
    InterviewCost,
    Job,
    OrganizationSettings,
    Recording,
    RecordingSegment,
    ThirdEyePairing,
)

log = logging.getLogger(__name__)

PARTS = (
    "questions",
    "conversation",
    "voice",
    "hearing",
    "evaluation",
    "call",
    "recording",
    "storage",
)
GIGABYTE = Decimal(1024**3)
DAYS_IN_MONTH = Decimal("30.4375")
# An interview's figures still move for a while: its evaluation runs, its files are assembled.
SETTLES_AFTER = timedelta(days=2)
LOOK_AGAIN = timedelta(hours=1)
BATCH = 100
MONTHS = 12
_CENT_PARTS = Decimal("0.000001")
_BELONGS = text(
    "COALESCE(ai_invocations.input_refs ->> 'interview_id', "
    "ai_invocations.input_refs ->> 'interview') = :interview"
)
_NAMES_ONE = text("ai_invocations.input_refs ?| ARRAY['interview_id', 'interview']")


def part_of(service: str, purpose: str) -> str:
    if service == "tts":
        return "voice"
    if service == "stt":
        return "hearing"
    if purpose in LIVE_PURPOSES:
        return "conversation"
    return "evaluation" if purpose.startswith("evaluation.") else "questions"


@dataclass(slots=True)
class Line:
    """One part of an interview's cost."""

    part: str
    quantity: Decimal
    unit: str
    usd: Decimal
    estimated_usd: Decimal = Decimal(0)
    calls: int = 0
    unpriced_calls: int = 0
    models: tuple[str, ...] = ()

    @property
    def basis(self) -> str:
        """`unpriced` when some of it has no price, `estimated` when some rests on an estimate."""
        if self.unpriced_calls:
            return "unpriced"
        return "estimated" if self.estimated_usd else "priced"

    def as_json(self) -> dict[str, Any]:
        return {
            "part": self.part,
            "quantity": float(round(self.quantity, 6)),
            "unit": self.unit,
            "usd": str(self.usd.quantize(_CENT_PARTS)),
            "estimated_usd": str(self.estimated_usd.quantize(_CENT_PARTS)),
            "basis": self.basis,
            "calls": self.calls,
            "unpriced_calls": self.unpriced_calls,
            "models": list(self.models),
        }


@dataclass(frozen=True, slots=True)
class Costed:
    lines: tuple[Line, ...]
    price_version: str
    stored_bytes: Mapping[str, int]

    @property
    def usd(self) -> Decimal:
        return sum((line.usd for line in self.lines), Decimal(0)).quantize(_CENT_PARTS)

    @property
    def estimated_usd(self) -> Decimal:
        return sum((line.estimated_usd for line in self.lines), Decimal(0)).quantize(_CENT_PARTS)

    @property
    def unpriced_calls(self) -> int:
        return sum(line.unpriced_calls for line in self.lines)


def ai_lines(rows: Sequence[Any]) -> tuple[list[Line], set[str]]:
    """A line per part from the calls grouped by service, purpose, model and price."""
    lines: dict[str, Line] = {}
    versions: set[str] = set()
    for row in rows:
        part = part_of(row.service, row.purpose)
        amount, unit = {
            "voice": (Decimal(row.characters), "characters"),
            "hearing": (Decimal(row.seconds) / 60, "minutes"),
        }.get(part, (Decimal(row.tokens), "tokens"))
        line = lines.setdefault(part, Line(part, Decimal(0), unit, Decimal(0)))
        usd = Decimal(row.usd or 0)
        line.quantity += amount
        line.usd += usd
        line.calls += int(row.calls)
        line.unpriced_calls += int(row.unpriced)
        if row.cost_basis == "estimate":
            line.estimated_usd += usd
        line.models = tuple(sorted({*line.models, row.model}))
        if row.price_version:
            versions.add(row.price_version)
    return [lines[part] for part in PARTS if part in lines], versions


def call_lines(
    book: PriceBook, minutes: Decimal, *, phone: bool, recorded_minutes: Decimal
) -> list[Line]:
    """The call and its recording. The candidate and the interviewer are in it, and the phone as
    a third camera when there was one."""
    sides = 3 if phone else 2
    in_call = minutes * sides
    call = in_call * book.service("call.participant_minute")
    call += minutes * book.service("call.interviewer_minute")
    recording = recorded_minutes * book.service("call.recording_minute")
    return [
        Line("call", in_call, "minutes", call, call),
        Line("recording", recorded_minutes, "minutes", recording, recording),
    ]


def storage_line(book: PriceBook, stored: Mapping[str, int], days: Mapping[str, int]) -> Line:
    """What keeping the files costs, over the whole time the organisation keeps each class."""
    gb_months = sum(
        (
            Decimal(size) / GIGABYTE * Decimal(days.get(kind, 0)) / DAYS_IN_MONTH
            for kind, size in stored.items()
        ),
        Decimal(0),
    )
    usd = gb_months * book.service("storage.gb_month")
    return Line("storage", gb_months, "gb_months", usd, usd)


def file_class(track: str) -> str:
    """The retention class a recording's track belongs to (`governance/retention.py`)."""
    if track.startswith("screen-"):
        return "screen_recordings"
    return "third_eye_recordings" if track.startswith("third-eye-") else "camera_recordings"


async def _ai_rows(session: AsyncSession, interview: Interview) -> Sequence[Any]:
    return (
        await session.execute(
            select(
                AiInvocation.service,
                AiInvocation.purpose,
                AiInvocation.model,
                AiInvocation.cost_basis,
                AiInvocation.price_version,
                func.count().label("calls"),
                func.count()
                .filter(
                    AiInvocation.cost_usd.is_(None),
                    AiInvocation.status == "ok",
                    AiInvocation.provider != "mock",
                )
                .label("unpriced"),
                func.sum(AiInvocation.cost_usd).label("usd"),
                func.sum(
                    cast(AiInvocation.input_tokens, BigInteger) + AiInvocation.output_tokens
                ).label("tokens"),
                func.sum(AiInvocation.audio_seconds).label("seconds"),
                func.sum(cast(AiInvocation.characters, BigInteger)).label("characters"),
            )
            .where(
                AiInvocation.organization_id == interview.organization_id,
                _NAMES_ONE,
                _BELONGS.bindparams(interview=str(interview.id)),
            )
            .group_by(
                AiInvocation.service,
                AiInvocation.purpose,
                AiInvocation.model,
                AiInvocation.cost_basis,
                AiInvocation.price_version,
            )
        )
    ).all()


async def _stored(session: AsyncSession, interview_id: UUID) -> tuple[dict[str, int], Decimal]:
    """The bytes each class of recording takes now, and the minutes of recorded conversation."""
    stored: dict[str, int] = {}
    minutes = Decimal(0)
    recordings = (
        await session.execute(
            select(Recording.track, Recording.assembled_bytes, Recording.duration_ms).where(
                Recording.interview_id == interview_id
            )
        )
    ).all()
    for track, size, duration in recordings:
        kind = file_class(track)
        stored[kind] = stored.get(kind, 0) + int(size or 0)
        if track.startswith("conversation-audio-"):
            minutes += Decimal(duration or 0) / 60_000
    segments = (
        await session.execute(
            select(RecordingSegment.track, func.sum(RecordingSegment.bytes))
            .where(
                RecordingSegment.interview_id == interview_id,
                RecordingSegment.state == "acknowledged",
            )
            .group_by(RecordingSegment.track)
        )
    ).all()
    for track, size in segments:
        kind = file_class(track)
        stored[kind] = stored.get(kind, 0) + int(size)
    return stored, minutes


async def interview_cost(session: AsyncSession, interview_id: UUID, book: PriceBook) -> Costed:
    """What the interview has cost up to now, in the session's tenant."""
    interview = await session.get(Interview, interview_id)
    if interview is None:
        raise NotFound("interview-not-found", "No such interview")
    kept = await session.get(InterviewCost, interview_id)
    lines, versions = ai_lines(await _ai_rows(session, interview))
    stored, recorded = await _stored(session, interview_id)
    for kind, size in (kept.stored_bytes if kept is not None else {}).items():
        stored[kind] = max(stored.get(kind, 0), size)  # deleted since, but it was kept
    if kept is not None and not recorded:
        recorded = next(
            (Decimal(str(line["quantity"])) for line in kept.lines if line["part"] == "recording"),
            Decimal(0),
        )
    ended = interview.ended_at or interview.completed_at
    if interview.started_at is not None and ended is not None:
        minutes = Decimal(str((ended - interview.started_at).total_seconds())) / 60
        phone = await session.scalar(
            select(
                exists().where(
                    ThirdEyePairing.interview_id == interview_id,
                    ThirdEyePairing.status != "issued",
                )
            )
        )
        lines += call_lines(book, minutes, phone=bool(phone), recorded_minutes=recorded)
        days = await get_policy(session, interview.organization_id)
        lines.append(storage_line(book, stored, days))
        versions.add(book.version)
    return Costed(tuple(lines), ", ".join(sorted(versions)) or book.version, stored)


async def keep(session: AsyncSession, interview_id: UUID, book: PriceBook, now: datetime) -> Costed:
    """Works the cost out and writes it down."""
    costed = await interview_cost(session, interview_id, book)
    organization_id = await session.scalar(
        select(Interview.organization_id).where(Interview.id == interview_id)
    )
    values: dict[str, Any] = {
        "computed_at": now,
        "price_version": costed.price_version,
        "usd": costed.usd,
        "estimated_usd": costed.estimated_usd,
        "unpriced_calls": costed.unpriced_calls,
        "lines": [line.as_json() for line in costed.lines],
        "stored_bytes": dict(costed.stored_bytes),
    }
    await session.execute(
        pg_insert(InterviewCost)
        .values(organization_id=organization_id, interview_id=interview_id, **values)
        .on_conflict_do_update(index_elements=["interview_id"], set_=values)
    )
    return costed


class CostKeeper:
    """Writes down what each finished interview cost, and again while its figures still move."""

    def __init__(self, db: Database, book: PriceBook, interval: float = 600) -> None:
        self._db, self._book, self._interval = db, book, interval

    async def due(self, session: AsyncSession, now: datetime) -> Sequence[UUID]:
        ended = func.coalesce(Interview.ended_at, Interview.completed_at)
        evaluated_since = exists().where(
            Evaluation.interview_id == Interview.id,
            Evaluation.completed_at > InterviewCost.computed_at,
        )
        return (
            await session.scalars(
                select(Interview.id)
                .outerjoin(InterviewCost, InterviewCost.interview_id == Interview.id)
                .where(
                    Interview.started_at.is_not(None),
                    ended.is_not(None),
                    or_(
                        InterviewCost.interview_id.is_(None),
                        evaluated_since,
                        (InterviewCost.computed_at < ended + SETTLES_AFTER)
                        & (InterviewCost.computed_at < now - LOOK_AGAIN),
                    ),
                )
                .order_by(ended.desc())
                .limit(BATCH)
            )
        ).all()

    async def run_once(self, now: datetime | None = None) -> int:
        kept = 0
        for organization_id in await organizations(self._db):
            at = now or datetime.now(UTC)
            try:
                async with self._db.tenant(organization_id) as session:
                    for interview_id in await self.due(session, at):
                        await keep(session, interview_id, self._book, at)
                        kept += 1
            except Exception:
                log.exception("Interview costs of organisation %s weren't kept", organization_id)
        return kept

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("Keeping the interviews' costs failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)


# The organisation's money


@dataclass(frozen=True, slots=True)
class Currency:
    """What the costs are shown in. The rate is the administrator's own, with its date: no rate is
    looked up anywhere, so none is shown as if it were today's."""

    code: str = "USD"
    usd_rate: Decimal = Decimal(1)
    rate_date: date | None = None

    def of(self, usd: Decimal | float) -> float:
        return float(round(Decimal(str(usd)) * self.usd_rate, 4))


async def currency_of(session: AsyncSession, organization_id: UUID) -> Currency:
    row = await session.get(OrganizationSettings, organization_id)
    stored = (row.ai if row is not None else {}).get("currency")
    if not isinstance(stored, dict):
        return Currency()
    return Currency(
        str(stored["code"]), Decimal(str(stored["usd_rate"])), date.fromisoformat(stored["date"])
    )


async def set_currency(
    session: AsyncSession, actor: Actor, *, code: str, usd_rate: Decimal, on: date, today: date
) -> Currency:
    """How many of the organisation's currency a US dollar is, as of a day; audited."""
    from hirevion_core.proctoring.admin import locked_settings

    if len(code) != 3 or not (code.isascii() and code.isupper() and code.isalpha()):
        raise Invalid("currency", "Give a currency's three letters, like INR", field="code")
    if not Decimal("0.0001") <= usd_rate <= Decimal(1_000_000):
        raise Invalid("rate", "Give how much one US dollar is worth", field="usd_rate")
    if code == "USD" and usd_rate != 1:
        raise Invalid("rate", "A US dollar is worth one US dollar", field="usd_rate")
    if on > today + timedelta(days=1):  # a day ahead somewhere on earth is still today
        raise Invalid("date", "The rate's date can't be in the future", field="rate_date")
    row = await locked_settings(session, actor.organization_id)
    before = dict(row.ai or {})
    after = {
        **before,
        "currency": {"code": code, "usd_rate": str(usd_rate), "date": on.isoformat()},
    }
    row.ai, row.updated_by = after, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "costs.currency_changed",
        "organization",
        actor.organization_id,
        details={"before": before.get("currency"), "after": after["currency"]},
    )
    return Currency(code, usd_rate, on)


async def by_job_and_month(session: AsyncSession, since: datetime) -> list[dict[str, Any]]:
    """The kept costs of the interviews that began since then, per month and job."""
    month = func.to_char(func.timezone("UTC", Interview.started_at), "YYYY-MM").label("month")
    rows = await session.execute(
        select(
            month,
            Job.id,
            Job.number,
            Job.title,
            func.count(),
            func.avg(InterviewCost.usd),
            func.sum(InterviewCost.usd),
            func.sum(InterviewCost.estimated_usd),
            func.sum(InterviewCost.unpriced_calls),
        )
        .join(Interview, Interview.id == InterviewCost.interview_id)
        .join(Job, Job.id == Interview.job_id)
        .where(Interview.started_at >= since)
        .group_by(month, Job.id, Job.number, Job.title)
        .order_by(month.desc(), Job.number.desc())
    )
    return [
        {
            "month": in_month,
            "job_id": job_id,
            "number": number,
            "title": title,
            "interviews": int(count),
            "average_usd": float(average),
            "total_usd": float(total),
            "estimated_usd": float(estimated),
            "unpriced_calls": int(unpriced or 0),
        }
        for in_month, job_id, number, title, count, average, total, estimated, unpriced in rows
    ]


async def each_interview(session: AsyncSession, since: datetime) -> list[dict[str, Any]]:
    """The export: every interview's kept cost, part by part, without the candidate's name."""
    rows = await session.execute(
        select(InterviewCost, Interview.number, Interview.started_at, Job.number, Job.title)
        .join(Interview, Interview.id == InterviewCost.interview_id)
        .join(Job, Job.id == Interview.job_id)
        .where(Interview.started_at >= since)
        .order_by(Interview.started_at.desc())
    )
    return [
        {
            "interview": number,
            "started_at": started_at,
            "job": job_number,
            "title": title,
            "usd": float(kept.usd),
            "estimated_usd": float(kept.estimated_usd),
            "unpriced_calls": kept.unpriced_calls,
            "price_version": kept.price_version,
            "parts": {line["part"]: float(line["usd"]) for line in kept.lines},
        }
        for kept, number, started_at, job_number, title in rows
    ]
