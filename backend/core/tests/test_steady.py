"""A process that serves people looks only through what it makes itself (ADR-0132): a full garbage
collection over the loaded code stopped the whole API for 0.2 to 0.3 s, every twenty seconds."""

import subprocess
import sys

CHECK = """
import gc
import hirevion_core.models
from hirevion_core.steady import settle
before = len(gc.get_objects())
cycle = []
cycle.append(cycle)
del cycle
settle()
once = gc.get_freeze_count()
kept = [[] for _ in range(1000)]
settle()  # a second runner in the same process
print(before, once, gc.get_freeze_count() - once, len(gc.get_objects()) - len(kept))
"""


def test_the_loaded_code_is_left_out_of_every_later_collection() -> None:
    # A process of its own: freezing would hide the test run's own garbage.
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", CHECK], capture_output=True, text=True, timeout=120, check=True
    )
    before, frozen, frozen_again, left = map(int, done.stdout.split())
    assert before > 50_000
    assert frozen > 0.9 * before
    assert frozen_again <= 0
    assert left < 1_000
