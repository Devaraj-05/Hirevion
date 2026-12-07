"""The interview's background apps (C8-27, owner 2026-12-06): what the candidate had open, when
each app opened and closed, which were blocked and how often the candidate switched to them.

Folded from what the desktop records:
- the process list at the start (`PROCESS_INVENTORY`): the apps with a window then, and the
  background apps (C8-29);
- `APPLICATION_OPENED` and `APPLICATION_CLOSED`: each app with a window, by its pid; with
  `background: true`, an app without a window, by its name (C8-29, ADR-0088);
- `BLOCKED_PROCESS_DETECTED`: a blocked app, with its category;
- `APPLICATION_FOCUS_CHANGE`: the apps the candidate switched to, and for how long.

A background app is a process without a window, outside the Windows directory and not the
interview's own. One that is also in the main list (it had a window, was blocked or switched to)
isn't repeated as a background app.

No window title and no path is returned: they can carry private text or the user's name."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import (
    AppCategory,
    Interview,
    ProctorEvent,
    ProctorEvidence,
    ProctorSession,
)

KINDS = (
    "PROCESS_INVENTORY",
    "APPLICATION_OPENED",
    "APPLICATION_CLOSED",
    "BLOCKED_PROCESS_DETECTED",
    "APPLICATION_FOCUS_CHANGE",
)


@dataclass(frozen=True, slots=True)
class AppRun:
    """One run of one app: from when it opened (or the start) to when it closed (or the end)."""

    name: str
    publisher: str | None
    opened_at: datetime | None
    """When it opened or showed its first window; None when it was open at the start, or when
    only a switch to it was recorded."""
    already_running: bool
    """It was running when monitoring started."""
    closed_at: datetime | None
    still_open: bool
    """It had a window and no close was recorded: open until the interview ended."""
    open_ms: int | None
    """How long it was open, when both ends are known (the end of the interview for one still
    open)."""
    blocked: bool
    category: str | None
    switches: int
    """How many times the candidate switched away from the interview to it."""
    away_ms: int
    """How long those switches lasted in all."""
    background: bool = False
    """An app that ran without a window (C8-29)."""


@dataclass(frozen=True, slots=True)
class Applications:
    monitored_from: datetime | None
    monitored_to: datetime | None
    processes_at_start: int | None
    runs: list[AppRun]
    category_names: dict[str, str] = field(default_factory=dict)
    """The blocked apps' categories by key, as the platform names them."""


@dataclass(slots=True)
class _Run:
    """One app while any of its windows is open. An app often runs as several processes (a
    browser, an Electron app), each reported on its own: they are one row."""

    name: str
    first_seen: datetime | None
    publisher: str | None = None
    opened_at: datetime | None = None
    already_running: bool = False
    windowed: bool = False
    closed_at: datetime | None = None
    blocked: bool = False
    category: str | None = None
    switches: int = 0
    away_ms: int = 0
    order: int = 0
    open_pids: set[int] = field(default_factory=set)
    """Its windowed processes still open, by pid."""
    open_at_start: int = 0
    """Its windowed processes in the start list (which has no pids) not yet closed."""
    background: bool = False
    """A background app's run, followed by name only (C8-29)."""


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _in_background(process: Mapping[str, Any]) -> bool:
    """A start-list process that is a background app: no window, a path outside the Windows
    directory (`X:\\Windows\\…`), and not the interview's own."""
    path = _text(process.get("path"))
    if path is None or process.get("window_titles") or process.get("interview_app") is True:
        return False
    return not path.lower()[1:].startswith(":\\windows\\")


def _pid(details: Mapping[str, Any]) -> int | None:
    value = details.get("pid")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None or end < start:
        return None
    return int((end - start).total_seconds() * 1000)


def fold(
    events: Sequence[Any],
    inventory: Sequence[Mapping[str, Any]] | None,
    *,
    monitored_from: datetime | None,
    monitored_to: datetime | None,
) -> list[AppRun]:
    """One row per app run, in the order the apps were first seen. `events` need `seq`, `event`,
    `started_at`, `duration_ms` and `details`; `inventory` is the start list's processes."""
    runs: list[_Run] = []
    by_pid: dict[int, _Run] = {}  # each process seen, to its run

    def add(run: _Run) -> _Run:
        run.order = len(runs)
        runs.append(run)
        return run

    def latest(name: str) -> _Run | None:
        named = [run for run in runs if run.name == name and not run.background]
        return named[-1] if named else None

    def current(pid: int | None, name: str) -> _Run | None:
        """The run a process belongs to: its own, else the app's run that hasn't closed."""
        if pid is not None:
            known = by_pid.get(pid)
            if known is not None and known.closed_at is None:
                return known
        open_runs = [
            run for run in runs if run.name == name and run.closed_at is None and not run.background
        ]
        return open_runs[-1] if open_runs else None

    def running(name: str) -> _Run | None:
        """A background app's run that hasn't closed, by name in any case."""
        key = name.lower()
        open_runs = [
            run
            for run in runs
            if run.background and run.closed_at is None and run.name.lower() == key
        ]
        return open_runs[-1] if open_runs else None

    for process in inventory or []:
        name = _text(process.get("name"))
        if name is None:
            continue
        if _in_background(process):
            if running(name) is None:
                add(
                    _Run(
                        name=name,
                        first_seen=None,
                        publisher=_text(process.get("publisher")),
                        already_running=True,
                        background=True,
                    )
                )
            continue
        if not process.get("window_titles"):
            continue
        run = current(None, name) or add(
            _Run(
                name=name,
                first_seen=None,
                publisher=_text(process.get("publisher")),
                already_running=True,
                windowed=True,
            )
        )
        run.open_at_start += 1

    ordered = sorted(
        (e for e in events if e.event in KINDS and e.event != "PROCESS_INVENTORY"),
        key=lambda e: (e.started_at, e.seq if e.seq is not None else 0),
    )
    for event in ordered:
        details: Mapping[str, Any] = event.details or {}
        name = _text(details.get("name"))
        pid = _pid(details)
        already = details.get("already_running") is True
        if (
            event.event in ("APPLICATION_OPENED", "APPLICATION_CLOSED")
            and details.get("background") is True
        ):
            if name is not None:
                found = running(name)
                if event.event == "APPLICATION_OPENED" and found is None:
                    add(
                        _Run(
                            name=name,
                            first_seen=event.started_at,
                            publisher=_text(details.get("publisher")),
                            opened_at=event.started_at,
                            already_running=already,
                            background=True,
                        )
                    )
                elif event.event == "APPLICATION_CLOSED":
                    if found is None:
                        # Closed with no start on record: it ran before monitoring began.
                        found = add(
                            _Run(name=name, first_seen=None, already_running=True, background=True)
                        )
                    found.closed_at = event.started_at
        elif event.event == "APPLICATION_OPENED" and name is not None:
            opening = current(pid, name)
            if opening is None:
                opening = add(
                    _Run(
                        name=name,
                        first_seen=event.started_at,
                        publisher=_text(details.get("publisher")),
                        opened_at=event.started_at,
                        already_running=already,
                    )
                )
            elif opening.opened_at is None and not opening.windowed:
                # Running before, without a window (a blocked app found at the start): its first
                # window is when it opened.
                opening.opened_at = event.started_at
            opening.windowed = True
            opening.publisher = opening.publisher or _text(details.get("publisher"))
            if pid is not None:
                opening.open_pids.add(pid)
                by_pid[pid] = opening
        elif event.event == "APPLICATION_CLOSED" and name is not None:
            closing = current(pid, name)
            if closing is None:
                # Closed with no start on record: it was open before monitoring began.
                closing = add(_Run(name=name, first_seen=None, already_running=True, windowed=True))
            elif pid is not None and pid in closing.open_pids:
                closing.open_pids.discard(pid)
            elif closing.open_at_start > 0:
                closing.open_at_start -= 1
            if not closing.open_pids and closing.open_at_start == 0:
                closing.closed_at = event.started_at
        elif event.event == "BLOCKED_PROCESS_DETECTED" and name is not None:
            blocked = current(pid, name)
            if blocked is None:
                blocked = add(
                    _Run(
                        name=name,
                        first_seen=event.started_at,
                        publisher=_text(details.get("publisher")),
                        # One running before monitoring began didn't open then.
                        opened_at=None if already else event.started_at,
                        already_running=already,
                    )
                )
            if details.get("window_titles") and pid is not None:
                # A desktop from before C8-27 sends no APPLICATION_OPENED for it.
                blocked.windowed = True
                blocked.open_pids.add(pid)
            if pid is not None:
                by_pid[pid] = blocked
            server = details.get("server")
            category = server.get("category") if isinstance(server, Mapping) else None
            blocked.blocked = True
            blocked.publisher = blocked.publisher or _text(details.get("publisher"))
            blocked.category = _text(category) or _text(details.get("category")) or blocked.category
        elif event.event == "APPLICATION_FOCUS_CHANGE":
            apps = details.get("apps")
            names = [n for n in apps if isinstance(n, str) and n] if isinstance(apps, list) else []
            for app in dict.fromkeys(names):
                run = latest(app) or add(_Run(name=app, first_seen=event.started_at))
                run.switches += 1
                run.away_ms += event.duration_ms or 0

    def start_of(run: _Run) -> datetime | None:
        return run.opened_at or (monitored_from if run.already_running else None)

    def key(run: _Run) -> tuple[int, datetime, int]:
        seen = run.first_seen or monitored_from
        return (0 if seen is None else 1, seen or datetime.min, run.order)

    # An app in the main list isn't repeated as a background app.
    listed = {run.name.lower() for run in runs if not run.background}
    result = []
    for run in sorted(runs, key=key):
        if run.background and run.name.lower() in listed:
            continue
        still_open = (run.windowed or run.background) and run.closed_at is None
        end = run.closed_at or (monitored_to if still_open else None)
        result.append(
            AppRun(
                name=run.name,
                publisher=run.publisher,
                opened_at=run.opened_at,
                already_running=run.already_running,
                closed_at=run.closed_at,
                still_open=still_open,
                open_ms=_ms(start_of(run), end),
                blocked=run.blocked,
                category=run.category,
                switches=run.switches,
                away_ms=run.away_ms,
                background=run.background,
            )
        )
    return result


async def interview_applications(session: AsyncSession, interview: Interview) -> Applications:
    """The interview's apps, read from its proctoring records."""
    proctor = await session.scalar(
        select(ProctorSession).where(ProctorSession.interview_id == interview.id)
    )
    events = (
        await session.scalars(
            select(ProctorEvent)
            .where(ProctorEvent.interview_id == interview.id, ProctorEvent.event.in_(KINDS))
            .order_by(ProctorEvent.started_at, ProctorEvent.id)
        )
    ).all()
    start = next((e for e in events if e.event == "PROCESS_INVENTORY"), None)
    inventory: list[Mapping[str, Any]] | None = None
    if start is not None:
        ref = await session.scalar(
            select(ProctorEvidence.ref).where(
                ProctorEvidence.proctor_event_id == start.id,
                ProctorEvidence.kind == "process_metadata",
            )
        )
        listed = (ref or {}).get("processes")
        inventory = (
            [p for p in listed if isinstance(p, Mapping)] if isinstance(listed, list) else []
        )
    monitored_from = (
        start.started_at
        if start is not None
        else (proctor.opened_at if proctor is not None else interview.started_at)
    )
    monitored_to = (
        interview.ended_at
        or interview.completed_at
        or (proctor.closed_at if proctor is not None else None)
    )
    count = start.details.get("count") if start is not None else None
    runs = fold(events, inventory, monitored_from=monitored_from, monitored_to=monitored_to)
    keys = {run.category for run in runs if run.category is not None}
    names = (
        dict(
            (
                await session.execute(
                    select(AppCategory.key, AppCategory.name).where(AppCategory.key.in_(keys))
                )
            )
            .tuples()
            .all()
        )
        if keys
        else {}
    )
    return Applications(
        monitored_from=monitored_from,
        monitored_to=monitored_to,
        processes_at_start=count if isinstance(count, int) else None,
        runs=runs,
        category_names=names,
    )
