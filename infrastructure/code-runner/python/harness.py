"""Runs one candidate's Python function, or SQL query, on the inputs it is given (ADR-0141).

This file is inside the sandbox with hostile code, so it knows nothing worth stealing: the inputs,
never the expected answers. It says what the code returned; whether that is right is decided
outside. Everything it writes is untrusted there.

stdin: one JSON object. stdout: a line `<nonce> <case> <word> <json>` for each case.
"""

import dataclasses
import json
import os
import sqlite3
import sys
import time
import types

VALUE_MAX = 1_000_000
ERROR_MAX = 500
ROWS_MAX = 10_000

doc = json.loads(sys.stdin.buffer.read())
nonce = doc["nonce"]
# The candidate's own prints go to stderr; only this file writes to the real stdout.
out = os.dup(1)
os.dup2(2, 1)
null = os.open("/dev/null", os.O_RDONLY)
os.dup2(null, 0)
records = {name: fields for name, fields in doc.get("records", [])}


def say(case, word, body):
    data = f"\n{nonce} {case} {word} {json.dumps(body)}\n".encode("utf-8", "replace")
    while data:
        data = data[os.write(out, data) :]


def fold(name):
    return name.replace("_", "").lower()


def told(error):
    where = ""
    step = error.__traceback__
    while step is not None:
        if step.tb_frame.f_code.co_filename == "solution.py":
            where = f" (line {step.tb_lineno})"
        step = step.tb_next
    if isinstance(error, SyntaxError):
        where = f" (line {error.lineno})"
        return f"{type(error).__name__}: {error.msg}{where}"[:ERROR_MAX]
    return f"{type(error).__name__}: {error}{where}"[:ERROR_MAX]


def given(value, kind, module):
    """An input as the candidate's code expects it."""
    if value is None:
        return None
    word = kind["kind"]
    if word == "list":
        return [given(item, kind["of"][0], module) for item in value]
    if word == "map":
        number = kind["of"][0]["kind"] == "int"
        return {
            (int(key) if number else key): given(item, kind["of"][1], module)
            for key, item in value.items()
        }
    if word == "float":
        return float(value)
    if word == "record":
        fields = {
            own: given(value.get(name), inner, module)
            for name, own, inner in records[kind["record"]]
        }
        made = getattr(module, kind["record"], None)
        try:
            return made(**fields)
        except Exception:
            return types.SimpleNamespace(**fields)
    return value


def shown(value, depth=0):
    """What the code returned, as JSON."""
    if depth > 20:
        raise ValueError("the result is nested too deeply")
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, dict):
        return {str(key): shown(item, depth + 1) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [shown(item, depth + 1) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((shown(item, depth + 1) for item in value), key=repr)
    if dataclasses.is_dataclass(value):
        value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    elif isinstance(value, types.SimpleNamespace):
        value = vars(value)
    elif hasattr(value, "tolist"):
        return shown(value.tolist(), depth + 1)
    elif hasattr(value, "__iter__"):
        return [shown(item, depth + 1) for item in value]
    else:
        return repr(value)[:200]
    names = {own: name for fields in records.values() for name, own, _ in fields}
    return {names.get(key, key): shown(item, depth + 1) for key, item in value.items()}


def answer(case, value, started):
    ms = int((time.perf_counter() - started) * 1000)
    body = {"ms": ms, "value": shown(value)}
    if len(json.dumps(body)) > VALUE_MAX:
        say(case, "error", "The result is too long")
    else:
        say(case, "ok", body)


def the_function(module):
    wanted = doc["function"]
    for name, found in list(vars(module).items()):
        if fold(name) == fold(wanted) and callable(found):
            return found, False
    own = [
        item
        for item in vars(module).values()
        if isinstance(item, types.FunctionType) and item.__module__ == "solution"
    ]
    # Another name for the one function there is isn't a wrong answer.
    if len(own) == 1:
        return own[0], True
    return None, False


def run_function():
    module = types.ModuleType("solution")
    sys.modules["solution"] = module
    sys.setrecursionlimit(10_000)
    say(-1, "loading", None)
    try:
        # Running it is the point: this is the inside of the sandbox.
        exec(compile(doc["code"], "solution.py", "exec"), module.__dict__)  # noqa: S102
    except BaseException as error:
        say(-1, "compile" if isinstance(error, SyntaxError) else "load", told(error))
        return
    function, renamed = the_function(module)
    if function is None:
        say(-1, "missing", f"There is no function named {doc['function']}")
        return
    say(-1, "ready", {"renamed": renamed})
    for case, args in doc["cases"]:
        try:
            values = [
                given(value, kind, module)
                for value, (_, kind) in zip(args, doc["parameters"], strict=True)
            ]
            started = time.perf_counter()
            value = function(*values)
            if doc["returns"]["kind"] == "none" and values:
                value = values[0]  # the function changes what it was given
            answer(case, value, started)
        except BaseException as error:
            say(case, "error", told(error))


def run_query():
    say(-1, "ready", {"renamed": False})
    for case, tables in doc["cases"]:
        db = sqlite3.connect(":memory:")
        try:
            for name, columns in doc["tables"]:
                made = ", ".join(f'"{column}" {kind}' for column, kind in columns)
                db.execute(f'CREATE TABLE "{name}" ({made})')
                marks = ", ".join("?" for _ in columns)
                db.executemany(
                    f'INSERT INTO "{name}" VALUES ({marks})',  # noqa: S608
                    [[row.get(column) for column, _ in columns] for row in tables.get(name, [])],
                )
            db.commit()
            started = time.perf_counter()
            found = db.execute(doc["code"])
            if found.description is None:
                say(case, "error", "The query returned no rows to read")
                continue
            answer(case, [list(row) for row in found.fetchmany(ROWS_MAX)], started)
        except BaseException as error:
            say(case, "error", told(error))
        finally:
            db.close()


run_query() if doc["language"] == "sql" else run_function()
