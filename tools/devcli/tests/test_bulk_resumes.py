"""The parts of `hv load-resumes` that need no Docker (audit Q31 and Q99, ADR-0132)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pytest
from typer.testing import CliRunner

from hirevion_core.ai.types import AiUnavailable
from hirevion_core.documents.resume import ResumeExtraction
from hirevion_devcli import bulk_resumes, bulk_worker
from hirevion_devcli.bulk_resumes import (
    STORES,
    Calls,
    Check,
    Options,
    Outcome,
    costs,
    environment,
    markdown,
)
from hirevion_devcli.bulk_set import ZIP_ENTRIES, BulkSet, build
from hirevion_devcli.bulk_worker import Vendor, answer
from hirevion_devcli.cli import app
from hirevion_devcli.envfile import generate_local_secrets


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> BulkSet:
    return build(tmp_path_factory.mktemp("bulk"), count=100, seed=3)


def digest(files: BulkSet, name: str) -> str:
    return hashlib.sha256((files.folder / name).read_bytes()).hexdigest()


def test_the_set_holds_what_a_real_inbox_holds(files: BulkSet) -> None:
    kinds = Counter(file.kind for file in files.files)
    assert sum(kinds.values()) == 100
    assert kinds["copy"] == kinds["version"] == 3
    assert kinds["unreadable"] == 2
    assert kinds["long"] + kinds["sharp"] == 1
    assert kinds["scan"] >= 5
    # Copies and second versions come from people who are there already.
    assert files.people == 100 - 3 - 3 - 2
    assert files.readable == 98


def test_a_copy_is_the_same_file_and_a_version_is_not(files: BulkSet) -> None:
    by_person: dict[str | None, list[str]] = {}
    for file in files.files:
        by_person.setdefault(file.person, []).append(digest(files, file.name))
    for file in files.files:
        same = by_person[file.person].count(digest(files, file.name))
        assert same == (2 if file.kind == "copy" else 1) or file.kind in ("resume", "scan")
        if file.kind == "version":
            assert len(set(by_person[file.person])) >= 2
    broken = [digest(files, file.name) for file in files.files if file.kind == "unreadable"]
    assert len(set(broken)) == len(broken)


def test_the_same_seed_gives_the_same_people(files: BulkSet, tmp_path: Path) -> None:
    again = build(tmp_path, count=100, seed=3)
    assert [(f.name, f.kind, f.person) for f in again.files] == [
        (f.name, f.kind, f.person) for f in files.files
    ]


def test_everyone_known_is_in_the_manifest(files: BulkSet) -> None:
    manifest = json.loads((files.folder / "manifest.json").read_text(encoding="utf-8"))
    for file in files.files:
        assert (digest(files, file.name) in manifest) == file.readable


def test_the_zips_hold_the_rest_within_one_uploads_limits(
    files: BulkSet, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("hirevion_devcli.bulk_set.ZIP_ENTRIES", 25)
    parcels = files.archives()
    names: list[str] = []
    for _, entries, data in parcels:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            assert len(bundle.namelist()) == entries <= 25
            names += bundle.namelist()
    assert len(files.singles) == 40
    assert sorted(names) == sorted(file.name for file in files.files[40:])
    monkeypatch.setattr("hirevion_devcli.bulk_set.ZIP_ENTRIES", ZIP_ENTRIES)
    monkeypatch.setattr("hirevion_devcli.bulk_set.ZIP_BYTES", 1)
    assert len(files.archives()) == 60  # a file over the size goes alone


def test_the_stand_in_reads_as_a_perfect_reader_would(files: BulkSet) -> None:
    manifest = json.loads((files.folder / "manifest.json").read_text(encoding="utf-8"))
    file = next(f for f in files.files if f.kind == "resume" and f.name.endswith(".pdf"))
    with pdfium.PdfDocument(files.folder / file.name) as pdf:
        text = "\n".join(page.get_textpage().get_text_range() for page in pdf)
    truth = manifest[digest(files, file.name)]["truth"]
    parse = ResumeExtraction.model_validate(answer(truth, text))
    assert parse.email is not None
    assert parse.email.value == truth["email"]
    assert {skill.name for skill in parse.skills} <= set(truth["skills"])
    assert parse.skills
    # Only what stands in the text it was given: every quote is there.
    assert all(skill.quote in text for skill in parse.skills)


class Counting:
    """The few commands the vendor's stand-in uses."""

    def __init__(self) -> None:
        self.values: Counter[str] = Counter()

    async def incr(self, name: str) -> int:
        self.values[name] += 1
        return self.values[name]

    async def expire(self, name: str, seconds: int) -> None:
        return None


def total(redis: Counting, prefix: str) -> int:
    return sum(number for name, number in redis.values.items() if name.startswith(prefix))


async def test_the_vendor_refuses_beyond_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bulk_worker, "FAILS", 0.0)
    monkeypatch.setattr(bulk_worker.time, "time", lambda: 1_000.0)
    redis: Any = Counting()
    vendor = Vendor(redis, per_minute=2, speed=0.0)
    await vendor.answer("embedding")
    await vendor.answer("embedding")
    with pytest.raises(AiUnavailable):
        await vendor.answer("embedding")
    # The library's own two retries were refused too.
    assert total(redis, "hv:bulk:refused") == 3


async def test_the_vendor_fails_now_and_then(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bulk_worker, "FAILS", 1.0)
    redis: Any = Counting()
    with pytest.raises(AiUnavailable):
        await Vendor(redis, per_minute=100, speed=0.0).answer("embedding")
    assert total(redis, "hv:bulk:failed") == 3


async def test_its_time_follows_the_speed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bulk_worker, "FAILS", 0.0)
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    redis: Any = Counting()
    vendor = Vendor(redis, per_minute=10_000, speed=0.5)
    for _ in range(200):
        await vendor.answer(bulk_worker.resume.PURPOSE)
    assert 2.6 < sorted(slept)[100] < 3.4  # half of the usual six seconds
    assert max(slept) > 1.3 * sorted(slept)[100]  # and some take much longer


def outcome(*checks: Check) -> Outcome:
    return Outcome(
        options=Options(count=100),
        machine="A computer",
        files=Counter({"resume": 90, "scan": 10}),
        people=95,
        checks=list(checks),
        stages={"Uploading": 60.0, "Reading, from the first upload": 300.0, "Ranking": 300.0},
        calls=[
            Calls("resume.parse", 95, 5, 1_000_000, 200_000, 6.0),
            Calls("resume.ocr", 10, 0, 100_000, 10_000, 4.0),
            Calls("resume.embed", 95, 0, 50_000, 0, 0.4),
        ],
        pages={"at rest": {"Job": [10.0] * 19 + [500.0]}},
        kills=["reading, after 40 of 100", "ranking, after 38 of 95"],
        reasons=Counter({"no-text": 2}),
        neighbour={"reading": 20.0, "ranking": 15.0},
    )


async def test_no_worker_is_killed_while_the_other_organisation_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What a killed worker had in hand waits two minutes for another one (ADR-0132). With the
    other organisation's one resume among it, the check of the turns would fail for that."""
    monkeypatch.setattr(bulk_resumes, "POLL_SECONDS", 0)
    seen: list[str] = []
    found, done = asyncio.Event(), 0

    async def progress() -> tuple[int, int]:
        nonlocal done
        done += 10
        if done == 80:
            found.set()
        return done, 100

    async def neighbour() -> None:
        await found.wait()
        seen.append(f"answered at {done}")

    class Fakes:
        async def kill_a_worker(self) -> None:
            seen.append("killed")

        async def look(self, phase: str) -> None:
            pass

    fakes: Any = Fakes()
    result = outcome()
    result.kills.clear()
    await bulk_resumes._until_done(progress, fakes, "reading", fakes, result, neighbour, str)
    assert seen == ["answered at 80", "killed"]
    assert result.kills == ["reading, after 90 of 100"]


def test_a_run_in_which_no_worker_was_killed_proves_nothing_about_it() -> None:
    assert bulk_resumes.killed_twice(outcome()).ok
    one = outcome()
    del one.kills[1]
    assert not bulk_resumes.killed_twice(one).ok


def test_one_failed_check_fails_the_run() -> None:
    good, bad = Check("No file is lost", True, "100"), Check("Memory", False, "900 MB")
    assert outcome(good).ok
    assert not outcome(good, bad).ok
    text = markdown(outcome(good, bad))
    assert "**FAILED:** 1 of 2 checks" in text
    assert "| Memory | **NO** | 900 MB |" in text


def test_the_report_says_what_was_measured_and_what_was_not() -> None:
    text = markdown(outcome(Check("No file is lost", True, "100")))
    # From the first upload to the last place; the upload is inside the reading.
    assert "10.0 min, 10 resumes a minute" in text
    assert "For each resume: 2.0 calls, 11,500 tokens in and 2,100 out." in text
    assert "nothing here says how well the AI reads or judges" in text
    assert "a worker while reading, after 40 of 100; and one while ranking" in text
    assert "no-text 2" in text
    assert "the virus scan (switched off here)" in text


def test_the_costs_use_each_calls_own_model() -> None:
    found = costs(outcome().calls, date(2026, 12, 23))
    assert set(found) == set(bulk_resumes.MODEL_SETS)
    assert all(cost is not None and cost > Decimal(0) for cost in found.values())
    only_vectors = costs([Calls("resume.embed", 1, 0, 1_000_000, 0, 0.1)], date(2026, 12, 23))
    as_language = costs([Calls("resume.parse", 1, 0, 1_000_000, 1, 0.1)], date(2026, 12, 23))
    for name in found:
        cheap, dear = only_vectors[name], as_language[name]
        assert cheap is not None
        assert dear is not None
        assert cheap < dear


def test_nothing_of_the_run_points_at_the_local_stack() -> None:
    values = generate_local_secrets()
    env = environment({"POSTGRES_PORT": "5432", "PATH": "x"}, values, Options(at_once=6))
    assert env["POSTGRES_PORT"] == str(STORES.postgres_port) != "5432"
    assert env["VALKEY_PORT"] == str(STORES.valkey_port)
    assert str(bulk_resumes.AZURITE_PORT) in env["AZURE_STORAGE_ENDPOINT"]
    assert env["HV_AI_PROFILE"] == "mock"
    assert env["HV_DOCUMENTS_AT_ONCE"] == env["HV_SCREENING_AT_ONCE"] == "6"
    assert env["PATH"] == "x"


@pytest.mark.parametrize(("ok", "code"), [(True, 0), (False, 1)])
def test_the_command_writes_the_report_and_fails_with_the_checks(
    ok: bool, code: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[Options] = []

    def run(root: Path, options: Options, **_: Any) -> Outcome:
        given.append(options)
        return outcome(Check("No file is lost", ok, "100"))

    monkeypatch.setattr(bulk_resumes, "run", run)
    report = tmp_path / "new" / "report.md"
    result = CliRunner().invoke(
        app, ["load-resumes", "--count", "100", "--workers", "3", "--report", str(report)]
    )
    assert result.exit_code == code, result.output
    assert given == [Options(count=100, workers=3)]
    assert report.read_text(encoding="utf-8").startswith("# 100 resumes for one job")
