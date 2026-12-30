"""The inputs a coding question is tested with, and whether two answers are the same (ADR-0141).

A test's arguments are plain JSON values of the question's own types. An argument may also be a
recipe, `{"$make": "ints", "count": 20000, "min": 0, "max": 999, "seed": 1}`, so a large input
needn't be written out; `expand` makes the same values from it every time.

Answers are compared here, outside the sandbox: numbers within a small tolerance, a list in any
order when the question allows it. A long expected answer is kept as a digest.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Mapping, Sequence
from typing import Any

from hirevion_core.coding.starters import Record, Signature, Type, plan_of

COUNT_MAX = 200_000
TEXT_MAX = 200_000
INT_MAX = 2**31 - 1
TOLERANCE = 1e-6
DIGEST_OVER = 4_000
"""An expected answer longer than this, as JSON, is stored as its digest."""
MAKERS = ("ints", "floats", "strings", "range", "repeat", "text")
_LETTERS = "abcdefghijklmnopqrstuvwxyz"


class BadCase(ValueError):
    """A test's arguments don't fit the question."""


def _whole(spec: Mapping[str, Any], name: str, default: int) -> int:
    value = spec.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        raise BadCase(f"{name} in a recipe must be a whole number")
    return int(value)


def _count(spec: Mapping[str, Any], rng: random.Random, most: int = COUNT_MAX) -> int:
    given = spec.get("count", 10)
    if isinstance(given, list) and len(given) == 2:
        low, high = int(given[0]), int(given[1])
        if not 0 <= low <= high:
            raise BadCase("a recipe's count is [least, most]")
        count = rng.randint(low, high)
    else:
        count = _whole(spec, "count", 10)
    if not 0 <= count <= most:
        raise BadCase(f"a recipe makes at most {most} values")
    return count


def _made(spec: Mapping[str, Any], shift: int) -> Any:
    kind = spec["$make"]
    rng = random.Random(_whole(spec, "seed", 1) + shift)  # noqa: S311 (test inputs)
    low, high = _whole(spec, "min", 0), _whole(spec, "max", 100)
    if kind not in MAKERS or low > high:
        raise BadCase(f"unknown recipe {json.dumps(spec)[:200]}")
    if kind == "text":
        letters = str(spec.get("letters") or _LETTERS)
        return "".join(rng.choices(letters, k=_count(spec, rng, TEXT_MAX)))
    count = _count(spec, rng)
    out: list[Any]
    if kind == "range":
        out = list(range(low, low + count))
    elif kind == "repeat":
        out = [spec.get("value")] * count
    elif kind == "strings":
        length = max(1, _whole(spec, "length", 6))
        if count * length > TEXT_MAX * 5:
            raise BadCase("a recipe's strings are too long")
        out = ["".join(rng.choices(_LETTERS, k=length)) for _ in range(count)]
    elif spec.get("unique") and kind == "ints":
        if high - low + 1 < count:
            raise BadCase("a recipe asks for more different numbers than there are")
        out = rng.sample(range(low, high + 1), count)
    elif kind == "ints":
        out = [rng.randint(low, high) for _ in range(count)]
    else:
        out = [round(rng.uniform(low, high), 2) for _ in range(count)]
    if spec.get("sorted"):
        out.sort()
    return out


def expand(value: Any, shift: int = 0) -> Any:
    """`value` with every recipe replaced by what it makes. `shift` changes the seeds, so one
    recipe gives as many different inputs as are wanted."""
    if isinstance(value, Mapping):
        if "$make" in value:
            return _made(value, shift)
        return {str(key): expand(item, shift) for key, item in value.items()}
    if isinstance(value, list):
        return [expand(item, shift) for item in value]
    return value


def is_recipe(value: Any) -> bool:
    if isinstance(value, Mapping):
        return "$make" in value or any(is_recipe(item) for item in value.values())
    return isinstance(value, list) and any(is_recipe(item) for item in value)


Records = Mapping[str, Sequence[tuple[str, Type]]]


def check_value(value: Any, kind: Type, records: Records, where: str = "a value") -> None:
    """Raises `BadCase` unless `value` is one of `kind` in every language."""
    word = kind.kind
    ok = {
        "int": isinstance(value, int) and not isinstance(value, bool),
        "float": isinstance(value, int | float) and not isinstance(value, bool),
        "bool": isinstance(value, bool),
        "string": isinstance(value, str),
        "list": isinstance(value, list),
        "map": isinstance(value, dict),
        "record": isinstance(value, dict),
    }.get(word, False)
    if not ok:
        raise BadCase(f"{where} should be {'an' if word == 'int' else 'a'} {word}")
    if word == "int" and abs(value) > INT_MAX:
        raise BadCase(f"{where} is too large for a 32-bit int")
    if word == "float" and not math.isfinite(value):
        raise BadCase(f"{where} isn't a finite number")
    if word == "list":
        for item in value:
            check_value(item, kind.of[0], records, f"an item of {where}")
    elif word == "map":
        for key, item in value.items():
            if kind.of[0].kind == "int" and not str(key).lstrip("-").isdigit():
                raise BadCase(f"a key of {where} should be an int")
            check_value(item, kind.of[1], records, f"an entry of {where}")
    elif word == "record":
        names = [name for name, _ in records[kind.record]]
        if set(value) != set(names):
            raise BadCase(f"{where} needs exactly the fields {', '.join(names)}")
        for name, inner in records[kind.record]:
            check_value(value[name], inner, records, f"{name} of {where}")


def check_args(args: Sequence[Any], signature: Signature) -> None:
    plan = plan_of(signature)
    if len(args) != len(plan.parameters):
        raise BadCase(f"a test gives {len(args)} values for {len(plan.parameters)} parameters")
    for value, (name, kind) in zip(args, plan.parameters, strict=True):
        check_value(value, kind, dict(plan.records), name)


def check_rows(args: Sequence[Any], tables: Sequence[Record]) -> None:
    """A query's test: one object, the rows of each table by its name."""
    if len(args) != 1 or not isinstance(args[0], dict):
        raise BadCase("a query's test is one object with the rows of each table")
    known = {table.name: {field.name for field in table.fields} for table in tables}
    for name, rows in args[0].items():
        if name not in known:
            raise BadCase(f"there is no table {name}")
        if not isinstance(rows, list) or any(
            not isinstance(row, dict) or not set(row) <= known[name] for row in rows
        ):
            raise BadCase(f"the rows of {name} must be objects with its columns")


# Comparing


def _order(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, default=str)


def canonical(value: Any, *, any_order: bool = False) -> Any:
    """`value` in one form, so equal answers have equal digests."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, int | float):
        number = float(value)
        if not math.isfinite(number):
            return str(number)
        return int(number) if number == int(number) else float(f"{number:.6g}")
    if isinstance(value, Mapping):
        return {str(key): canonical(item) for key, item in value.items()}
    items = [canonical(item) for item in value]
    return sorted(items, key=_order) if any_order else items


def digest(value: Any, *, any_order: bool = False) -> str:
    return hashlib.sha256(_order(canonical(value, any_order=any_order)).encode()).hexdigest()


def is_long(value: Any) -> bool:
    return len(json.dumps(value, default=str)) > DIGEST_OVER


def same(got: Any, wanted: Any, *, any_order: bool = False) -> bool:
    """Whether two answers are the same answer."""
    if isinstance(got, bool) or isinstance(wanted, bool):
        # SQLite has no booleans, and gives 1 and 0.
        return got == wanted and (isinstance(got, bool | int) and isinstance(wanted, bool | int))
    if isinstance(got, int | float) and isinstance(wanted, int | float):
        return got == wanted or math.isclose(got, wanted, rel_tol=TOLERANCE, abs_tol=TOLERANCE)
    if isinstance(got, list) and isinstance(wanted, list):
        if len(got) != len(wanted):
            return False
        if any_order:
            got = sorted(got, key=lambda item: _order(canonical(item)))
            wanted = sorted(wanted, key=lambda item: _order(canonical(item)))
        return all(same(a, b) for a, b in zip(got, wanted, strict=True))
    if isinstance(got, dict) and isinstance(wanted, dict):
        return set(got) == set(wanted) and all(same(got[key], wanted[key]) for key in wanted)
    return type(got) is type(wanted) and got == wanted
