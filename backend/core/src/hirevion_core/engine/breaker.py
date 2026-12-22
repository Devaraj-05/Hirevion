"""A breaker around the live models (ADR-0106; product audit Q62). When the provider fails several
times running, every further turn would wait out its whole budget before falling back, and the
candidate would sit through it. After `THRESHOLD` failures the models aren't asked for a while;
then one call is let through, and its result decides."""

from __future__ import annotations

import time
from collections.abc import Callable

THRESHOLD = 3
COOLDOWN_SECONDS = 60.0


class Breaker:
    def __init__(
        self,
        threshold: int = THRESHOLD,
        cooldown_seconds: float = COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._failures = 0
        self._until: float | None = None
        self._changed: str | None = None

    @property
    def open(self) -> bool:
        return self._until is not None and self._clock() < self._until

    def allows(self) -> bool:
        """Whether to ask the model now. Once the wait is over, one call may try."""
        if self._until is None:
            return True
        if self._clock() < self._until:
            return False
        self._until = self._clock() + self._cooldown  # the others wait for this one's result
        return True

    def succeeded(self) -> None:
        if self._until is not None:
            self._changed = "recovered"
        self._failures = 0
        self._until = None

    def failed(self) -> None:
        self._failures += 1
        if self._failures < self._threshold:
            return
        if self._until is None:
            self._changed = "unavailable"
        self._until = self._clock() + self._cooldown

    def change(self) -> str | None:
        """`unavailable` or `recovered`, once after each time it happened, for the record."""
        changed, self._changed = self._changed, None
        return changed
