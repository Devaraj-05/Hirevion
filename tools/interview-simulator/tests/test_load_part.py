"""What the processes of a load test share (audit Q154): their parts, their notes, and that they
end with the run."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from hirevion_interview_simulator.child import (
    FORGOTTEN_SECONDS,
    Notes,
    forgotten,
    read_notes,
    resident_bytes,
)
from hirevion_interview_simulator.load_part import Part, read_parts, write_parts


def test_the_parts_come_back_as_they_were_written(tmp_path: Path) -> None:
    parts = [
        Part("i1", "o", "a@example.test", "pw", seed=1, after=0.5, seconds=60, drops=True),
        Part("i2", "o", "b@example.test", "pw", seed=2, after=1.5, seconds=60, patience=9),
    ]
    write_parts(tmp_path / "parts.json", parts)
    assert read_parts(tmp_path / "parts.json") == parts


def test_notes_are_lines_and_a_half_written_one_is_left_out(tmp_path: Path) -> None:
    notes = Notes(tmp_path, "agent")
    notes.note("job", interview="i1")
    notes.used()
    with notes.path.open("a", encoding="utf-8") as file:
        file.write('{"what": "hal')
    job, used = read_notes(tmp_path)
    assert (job["what"], job["role"], job["interview"]) == ("job", "agent", "i1")
    assert abs(job["at"] - time.time()) < 60
    assert used["pid"] == os.getpid()
    assert used["memory"] > 1_000_000 and used["cpu"] >= 0
    assert json.loads(notes.path.read_text(encoding="utf-8").splitlines()[0]) == job


def test_a_run_is_over_when_its_file_is_gone_or_no_longer_touched(tmp_path: Path) -> None:
    alive = tmp_path / "alive"
    now = time.time()
    assert forgotten(alive, now)
    alive.touch()
    assert not forgotten(alive, now)
    assert forgotten(alive, now + FORGOTTEN_SECONDS + 5)


def test_this_process_uses_some_memory() -> None:
    assert 5_000_000 < resident_bytes() < 5_000_000_000
