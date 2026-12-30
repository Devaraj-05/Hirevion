"""Which backups stay: the newest of each of the last days, weeks and months that have one."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

NAME = "%Y%m%dT%H%M%SZ"


def name_of(at: datetime) -> str:
    return at.astimezone(UTC).strftime(NAME)


def taken_at(name: str) -> datetime:
    return datetime.strptime(name, NAME).replace(tzinfo=UTC)


def kept(names: Iterable[str], *, daily: int, weekly: int, monthly: int) -> set[str]:
    """Counted over the days, weeks and months that have a backup, not back from today: after a
    pause the last ones there are stay. The newest two stay in any case: a second backup of one
    day doesn't take the place of the first before it was restored itself."""
    newest_first = sorted(names, reverse=True)
    rules: tuple[tuple[int, Callable[[datetime], Any]], ...] = (
        (daily, lambda at: at.date()),
        (weekly, lambda at: tuple(at.isocalendar())[:2]),
        (monthly, lambda at: (at.year, at.month)),
    )
    stay: set[str] = set(newest_first[:2])
    for wanted, period in rules:
        seen: dict[Any, str] = {}
        for name in newest_first:
            seen.setdefault(period(taken_at(name)), name)
        stay.update(list(seen.values())[:wanted])
    return stay
