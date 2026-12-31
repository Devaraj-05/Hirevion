"""Short pauses only, for a process that serves people (ADR-0132).

From time to time Python looks through every object it knows for ones that only point at each other,
and nothing else runs meanwhile. A process with the API loaded has half a million of them, which
took 0.2 to 0.3 s: every twenty seconds or so everybody's requests waited, and a voice has a hole.
Nearly all of them are code and settings, which stay until the process ends."""

from __future__ import annotations

import gc
from functools import cache


@cache
def settle() -> None:
    """Leaves everything there is now out of later collections. Call it once a process has loaded
    what it needs, before its work begins. A second call does nothing: on Windows several
    interviews share one process, and what they hold must stay free to go."""
    gc.collect()  # or garbage of the start would stay for good
    gc.freeze()
