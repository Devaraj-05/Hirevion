"""Seeded fuzzing of the API's own parsers of client input (SP-23, ADR-0066): pagination
cursors and CSV cells. `HV_FUZZ_SEED` and `HV_FUZZ_RUNS` explore further, as in the core suite."""

import base64
import json
import os
import random
import string
from datetime import UTC, datetime
from typing import Any

from hirevion_api.csv_export import safe_cell
from hirevion_api.pagination import decode_cursor, encode_cursor
from hirevion_api.problems import ProblemError
from hirevion_core.ids import uuid7

SEED = int(os.environ.get("HV_FUZZ_SEED", "20261202"))
RUNS = max(1, int(os.environ.get("HV_FUZZ_RUNS", "1")))
ORDER = "created_at,id:desc"
MAX_CURSOR = 1024  # the query parameter's own limit


def rng_for(name: str) -> random.Random:
    return random.Random(f"{SEED}:{name}")  # noqa: S311 - a repeatable fuzzer, not a secret


def b64(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).rstrip(b"=").decode()


def random_value(rng: random.Random) -> Any:
    raw: list[Any] = [
        "2026-12-02T10:00:00+00:00",
        "2026-12-02T10:00:00",
        "2026-12-02",
        "1e999999",
        "NaN",
        "sNaN",
        "-0",
        str(uuid7()),
        "not-a-uuid",
        5,
        None,
        [],
        {},
    ]
    return rng.choice(
        [
            None,
            True,
            7,
            -(2**80),
            1.5,
            "x",
            [],
            [1, 2],
            {"u": rng.choice(raw)},
            {"t": rng.choice(raw)},
            {"d": rng.choice(raw)},
            {"n": rng.choice(raw)},
            {"z": "x"},
            {"u": "x", "t": "y"},
        ]
    )


def random_cursor(rng: random.Random, good: str) -> str:
    pick = rng.randrange(5)
    if pick == 0:
        chars = list(good)
        for _ in range(rng.randint(1, 4)):
            chars[rng.randrange(len(chars))] = rng.choice(string.ascii_letters + "-_=+/")
        return "".join(chars)
    if pick == 1:
        payload = {
            "v": rng.choice([1, 1, 2, "1", None]),
            "o": rng.choice([ORDER, ORDER, "id:asc", ""]),
            "k": rng.choice([[random_value(rng) for _ in range(rng.randint(0, 3))], {}, "x"]),
        }
        return b64(json.dumps(payload))
    if pick == 2:
        depth = rng.randint(1, MAX_CURSOR)
        return b64("[" * depth + "]" * depth)[:MAX_CURSOR]
    if pick == 3:
        return b64(rng.choice(["null", "1", '"x"', "[]", "{}", "NaN", "{" * 400]))
    return "".join(rng.choice(string.printable) for _ in range(rng.randint(0, 64)))


def test_a_cursor_is_read_or_refused_with_invalid_cursor() -> None:
    rng = rng_for("cursor")
    good = encode_cursor(ORDER, [datetime.now(UTC), uuid7()])
    assert len(decode_cursor(ORDER, good)) == 2
    for i in range(3000 * RUNS):
        cursor = random_cursor(rng, good)[:MAX_CURSOR]
        try:
            values = decode_cursor(ORDER, cursor)
        except ProblemError as problem:
            assert (problem.status, problem.code) == (400, "invalid-cursor"), (SEED, i, cursor)
            continue
        assert isinstance(values, list), (SEED, i, cursor)


TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def test_a_csv_cell_never_starts_like_a_formula() -> None:
    rng = rng_for("csv")
    alphabet = "=+-@\t\r\n \"',;|abc1é漢"
    for i in range(5000 * RUNS):
        value = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 8)))
        cell = safe_cell(value)
        assert not str(cell).startswith(TRIGGERS), (SEED, i, value)
        if not value.startswith(TRIGGERS):
            assert cell == value, (SEED, i, value)
    for other in (None, 0, -5, 1.5, True):
        assert safe_cell(other) == other
