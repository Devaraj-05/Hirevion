"""Starter code (C9; ADR-0108): the signature the candidate completes, in every language offered.

The AI used to write each language's starter itself, so one could name another function, not
compile, or give the solution away. Now it describes the function once (`Signature`) and this
module writes it out, so every candidate gets the same task whatever language they pick, and the
skeleton compiles as it stands: Python 3.12, current JavaScript and TypeScript, Java 17, C# 10,
C++17 and Go 1.18, or later. A query's starter lists its tables instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field

MAX_PARAMETERS = 5
MAX_RECORDS = 3
MAX_FIELDS = 8
NAME_MAX = 40
DEPTH_MAX = 3
"""How deep a type may nest: `list<map<string, list<int>>>`."""


class BadSignature(ValueError):
    """The signature can't be written out in every language (an unknown type, a name used twice)."""


class Named(BaseModel):
    """A parameter, a record's field or a table's column."""

    name: str = Field(max_length=NAME_MAX)
    type: str = Field(max_length=120)


class Record(BaseModel):
    """A row or object the function works on, or a table a query reads."""

    name: str = Field(max_length=NAME_MAX)
    fields: list[Named] = Field(default_factory=list, max_length=MAX_FIELDS)


class Signature(BaseModel):
    """One function: `types` are int, float, bool, string, list<T>, map<K, V> or a record's
    name; `returns` may also be none."""

    function: str = Field(max_length=NAME_MAX)
    parameters: list[Named] = Field(default_factory=list, max_length=MAX_PARAMETERS)
    returns: str = Field(max_length=120)
    records: list[Record] = Field(default_factory=list, max_length=MAX_RECORDS)


# Types


@dataclass(frozen=True, slots=True)
class Type:
    kind: str
    """int, float, bool, string, none, list, map or record."""
    of: tuple[Type, ...] = ()
    record: str = ""


_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_TOKEN = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*|[<>,])")
_BASIC = {
    "int": "int",
    "integer": "int",
    "long": "int",
    "float": "float",
    "double": "float",
    "number": "float",
    "decimal": "float",
    "bool": "bool",
    "boolean": "bool",
    "string": "string",
    "str": "string",
    "text": "string",
    "date": "string",
    "datetime": "string",
    "none": "none",
    "void": "none",
    "null": "none",
}


def _word_set(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Reserved in at least one of the languages. A name in it gets a trailing underscore, everywhere,
# so the parameter is called the same thing in each.
_RESERVED = _word_set(
    """abstract and as assert async await base bool boolean break byte case catch chan char
    checked class co_await co_return co_yield concept const constexpr continue debugger
    decimal def default defer del delegate delete do double elif else enum event except
    explicit export extends extern fallthrough false final finally fixed float for foreach
    friend from func function global go goto if implements implicit import in inline
    instanceof int interface internal is lambda let lock long mutable namespace native new nil
    none nonlocal noexcept not null nullptr object operator or out override package params
    pass print private protected public raise range readonly record ref register return sbyte
    sealed select short signed sizeof stackalloc static static_assert string struct super
    switch synchronized template this thread_local throw throws transient true try type
    typedef typeid typename typeof uint ulong unchecked union unsafe unsigned ushort using var
    virtual void volatile while with xor yield init main"""
)
# Members every object already has: a field may not take one's name in Java or C#.
_MEMBERS = _word_set(
    """clone equals finalize getclass gethashcode gettype hashcode memberwiseclone notify
    notifyall tostring wait"""
)
# C's own functions, which a C++ function may not redefine with other types.
_C_NAMES = _word_set(
    """abort abs atof atoi atol calloc ceil clock cos div exit exp fabs floor free getenv index
    labs log malloc pow puts qsort rand read remove rename round signal sin sqrt srand strlen
    system tan time write"""
)
# A record may not take the name of a type the skeletons use.
_TAKEN = _word_set(
    """solution list map set dictionary string object integer double boolean float record vector
    array error exception promise date number symbol function"""
)


def _words(name: str) -> list[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).split("_")
    return [part.lower() for part in parts if part]


def _snake(name: str) -> str:
    return _free("_".join(_words(name)))


def _camel(name: str) -> str:
    first, *rest = _words(name)
    return _free(first + "".join(word.capitalize() for word in rest))


def _pascal(name: str) -> str:
    return "".join(word.capitalize() for word in _words(name))


def _property(name: str) -> str:
    """A C# record's property."""
    shown = _pascal(name)
    return f"{shown}_" if shown.lower() in _MEMBERS else shown


def _free(name: str) -> str:
    return f"{name}_" if name.lower() in _RESERVED | _MEMBERS else name


def _checked_name(name: str, what: str) -> str:
    name = name.strip()
    if not _NAME.fullmatch(name) or not _words(name):
        raise BadSignature(f"{what} {name!r} isn't a plain name")
    return name


def parse_type(text: str, records: Iterable[str]) -> Type:
    """`text` as a type; a record is found whatever its case."""
    known = {name.lower(): name for name in records}
    tokens: list[str] = []
    at = 0
    text = text.strip()
    while at < len(text):
        match = _TOKEN.match(text, at)
        if match is None:
            raise BadSignature(f"unknown type {text!r}")
        tokens.append(match.group(1))
        at = match.end()

    def read(depth: int) -> Type:
        if not tokens or depth > DEPTH_MAX:
            raise BadSignature(f"unknown type {text!r}")
        word = tokens.pop(0)
        low = word.lower()
        if low in ("list", "array"):
            take("<")
            inner = read(depth + 1)
            take(">")
            return Type("list", (inner,))
        if low in ("map", "dict"):
            take("<")
            key = read(depth + 1)
            take(",")
            value = read(depth + 1)
            take(">")
            if key.kind not in ("int", "string"):
                raise BadSignature("a map's key is an int or a string")
            return Type("map", (key, value))
        if low in known:
            return Type("record", record=known[low])
        if low in _BASIC:
            return Type(_BASIC[low])
        raise BadSignature(f"unknown type {word!r}")

    def take(mark: str) -> None:
        if not tokens or tokens.pop(0) != mark:
            raise BadSignature(f"unknown type {text!r}")

    out = read(1)
    if tokens:
        raise BadSignature(f"unknown type {text!r}")
    return out


def _nothing(kind: Type) -> bool:
    return kind.kind == "none" or any(_nothing(inner) for inner in kind.of)


@dataclass(frozen=True, slots=True)
class Plan:
    """A checked signature: names as given, types parsed."""

    function: str
    parameters: tuple[tuple[str, Type], ...]
    returns: Type
    records: tuple[tuple[str, tuple[tuple[str, Type], ...]], ...]


def _named(items: Sequence[Named], records: Iterable[str], what: str) -> list[tuple[str, Type]]:
    known = list(records)
    out: list[tuple[str, Type]] = []
    seen: set[str] = set()
    for item in items:
        name = _checked_name(item.name, what)
        kind = parse_type(item.type, known)
        if _nothing(kind):
            raise BadSignature(f"{what} {name!r} has no type")
        if _pascal(name) in seen:
            raise BadSignature(f"{what} {name!r} is named twice")
        seen.add(_pascal(name))
        out.append((name, kind))
    return out


def _records(records: Sequence[Record]) -> list[tuple[str, tuple[tuple[str, Type], ...]]]:
    """The records in order; one may use only those before it, so C++ can declare them."""
    out: list[tuple[str, tuple[tuple[str, Type], ...]]] = []
    for record in records:
        name = _pascal(_checked_name(record.name, "record"))
        if name.lower() in _TAKEN or name.lower() in _RESERVED:
            raise BadSignature(f"record {name!r} has the name of a built-in type")
        if any(name == other for other, _ in out):
            raise BadSignature(f"record {name!r} is named twice")
        fields = _named(record.fields, [other for other, _ in out], "field")
        if not fields:
            raise BadSignature(f"record {name!r} has no fields")
        if any(_pascal(field) == name for field, _ in fields):  # C# refuses it
            raise BadSignature(f"record {name!r} has a field of its own name")
        out.append((name, tuple(fields)))
    return out


def plan_of(signature: Signature) -> Plan:
    records = _records(signature.records)
    known = [name for name, _ in records]
    function = _checked_name(signature.function, "function")
    if _pascal(function) in known or _pascal(function) == "Solution":
        raise BadSignature(f"function {function!r} has the name of a type")
    returns = parse_type(signature.returns, known)
    if returns.kind != "none" and _nothing(returns):
        raise BadSignature("a list or map of nothing")
    parameters = _named(signature.parameters, known, "parameter")
    if any(_pascal(name) == _pascal(function) for name, _ in parameters):
        raise BadSignature(f"parameter {function!r} has the function's name")
    return Plan(function, tuple(parameters), returns, tuple(records))


# Languages

Shown = Callable[[Type], str]


def _shown(basic: dict[str, str], many: str, pairs: str) -> Shown:
    """How a language writes a type: `basic` by kind, `many` and `pairs` as format strings."""

    def show(kind: Type) -> str:
        if kind.kind == "record":
            return kind.record
        if kind.kind == "list":
            return many.format(show(kind.of[0]))
        if kind.kind == "map":
            return pairs.format(show(kind.of[0]), show(kind.of[1]))
        return basic[kind.kind]

    return show


_py = _shown(
    {"int": "int", "float": "float", "bool": "bool", "string": "str", "none": "None"},
    "list[{0}]",
    "dict[{0}, {1}]",
)
_ts = _shown(
    {
        "int": "number",
        "float": "number",
        "bool": "boolean",
        "string": "string",
        "none": "void",
    },
    "{0}[]",
    "Record<{0}, {1}>",
)
_boxed = _shown(
    {"int": "Integer", "float": "Double", "bool": "Boolean", "string": "String", "none": "Void"},
    "List<{0}>",
    "Map<{0}, {1}>",
)
_cs = _shown(
    {"int": "int", "float": "double", "bool": "bool", "string": "string", "none": "void"},
    "List<{0}>",
    "Dictionary<{0}, {1}>",
)
_cpp = _shown(
    {"int": "int", "float": "double", "bool": "bool", "string": "std::string", "none": "void"},
    "std::vector<{0}>",
    "std::unordered_map<{0}, {1}>",
)
_go = _shown(
    {"int": "int", "float": "float64", "bool": "bool", "string": "string", "none": ""},
    "[]{0}",
    "map[{0}]{1}",
)


def _java(kind: Type) -> str:
    """A bare type is primitive in Java; inside a collection it is boxed."""
    primitive = {"int": "int", "float": "double", "bool": "boolean", "none": "void"}
    return primitive.get(kind.kind) or _boxed(kind)


def _join(parts: Iterable[str]) -> str:
    return "\n".join(parts) + "\n"


def _python(plan: Plan) -> str:
    lines: list[str] = []
    if plan.records:
        lines += ["from dataclasses import dataclass", "", ""]
    for name, fields in plan.records:
        lines += ["@dataclass", f"class {name}:"]
        lines += [f"    {_snake(field)}: {_py(kind)}" for field, kind in fields]
        lines += ["", ""]
    given = ", ".join(f"{_snake(name)}: {_py(kind)}" for name, kind in plan.parameters)
    lines += [
        f"def {_snake(plan.function)}({given}) -> {_py(plan.returns)}:",
        "    # Write your code here",
        "    pass",
    ]
    return _join(lines)


def _javascript(plan: Plan) -> str:
    lines: list[str] = []
    for name, fields in plan.records:
        shape = ", ".join(f"{_camel(field)}: {_ts(kind)}" for field, kind in fields)
        lines += [f"/** @typedef {{{{ {shape} }}}} {name} */", ""]
    lines += ["/**"]
    lines += [f" * @param {{{_ts(kind)}}} {_camel(name)}" for name, kind in plan.parameters]
    lines += [f" * @returns {{{_ts(plan.returns)}}}", " */"]
    given = ", ".join(_camel(name) for name, _ in plan.parameters)
    lines += [f"function {_camel(plan.function)}({given}) {{", "  // Write your code here", "}"]
    return _join(lines)


def _typescript(plan: Plan) -> str:
    lines: list[str] = []
    for name, fields in plan.records:
        lines += [f"interface {name} {{"]
        lines += [f"  {_camel(field)}: {_ts(kind)};" for field, kind in fields]
        lines += ["}", ""]
    given = ", ".join(f"{_camel(name)}: {_ts(kind)}" for name, kind in plan.parameters)
    lines += [
        f"function {_camel(plan.function)}({given}): {_ts(plan.returns)} {{",
        "  // Write your code here",
        '  throw new Error("Not written yet");',
        "}",
    ]
    return _join(lines)


def _java_code(plan: Plan) -> str:
    lines = ["import java.util.*;", "", "class Solution {"]
    for name, fields in plan.records:
        given = ", ".join(f"{_java(kind)} {_camel(field)}" for field, kind in fields)
        lines += [f"    record {name}({given}) {{}}", ""]
    given = ", ".join(f"{_java(kind)} {_camel(name)}" for name, kind in plan.parameters)
    lines += [
        f"    static {_java(plan.returns)} {_camel(plan.function)}({given}) {{",
        "        // Write your code here",
        '        throw new UnsupportedOperationException("Not written yet");',
        "    }",
        "}",
    ]
    return _join(lines)


def _csharp(plan: Plan) -> str:
    lines = ["using System;", "using System.Collections.Generic;", ""]
    for name, fields in plan.records:
        given = ", ".join(f"{_cs(kind)} {_property(field)}" for field, kind in fields)
        lines += [f"record {name}({given});", ""]
    given = ", ".join(f"{_cs(kind)} {_camel(name)}" for name, kind in plan.parameters)
    lines += [
        "static class Solution",
        "{",
        f"    public static {_cs(plan.returns)} {_pascal(plan.function)}({given})",
        "    {",
        "        // Write your code here",
        "        throw new NotImplementedException();",
        "    }",
        "}",
    ]
    return _join(lines)


def _cpp_code(plan: Plan) -> str:
    lines = ["#include <string>", "#include <unordered_map>", "#include <vector>", ""]
    for name, fields in plan.records:
        lines += [f"struct {name} {{"]
        lines += [f"    {_cpp(kind)} {_camel(field)};" for field, kind in fields]
        lines += ["};", ""]

    def passed(name: str, kind: Type) -> str:
        """Numbers and booleans by value; anything that would be copied by reference."""
        shown = _cpp(kind)
        small = kind.kind in ("int", "float", "bool")
        return f"{shown} {_camel(name)}" if small else f"const {shown}& {_camel(name)}"

    given = ", ".join(passed(name, kind) for name, kind in plan.parameters)
    function = _camel(plan.function)
    if function.lower() in _C_NAMES:
        function = f"{function}_"
    lines += [
        f"{_cpp(plan.returns)} {function}({given}) {{",
        "    // Write your code here",
    ]
    if plan.returns.kind != "none":
        lines += ["    return {};"]
    return _join([*lines, "}"])


def _go_code(plan: Plan) -> str:
    lines = ["package solution", ""]
    for name, fields in plan.records:
        lines += [f"type {name} struct {{"]
        width = max(len(_pascal(field)) for field, _ in fields)
        lines += [f"\t{_pascal(field).ljust(width)} {_go(kind)}" for field, kind in fields]
        lines += ["}", ""]
    given = ", ".join(f"{_camel(name)} {_go(kind)}" for name, kind in plan.parameters)
    returns = f" {_go(plan.returns)}" if plan.returns.kind != "none" else ""
    lines += [
        f"func {_camel(plan.function)}({given}){returns} {{",
        "\t// Write your code here",
        '\tpanic("not written yet")',
        "}",
    ]
    return _join(lines)


_WRITERS: dict[str, Callable[[Plan], str]] = {
    "python": _python,
    "javascript": _javascript,
    "typescript": _typescript,
    "java": _java_code,
    "csharp": _csharp,
    "cpp": _cpp_code,
    "go": _go_code,
}


def starters(signature: Signature, languages: Iterable[str]) -> dict[str, str]:
    """The function to complete in each of `languages` (SQL has none: see `query_starter`).
    Raises `BadSignature` when it can't be written in all of them."""
    plan = plan_of(signature)
    return {lang: _WRITERS[lang](plan) for lang in languages if lang in _WRITERS}


def sql_name(name: str) -> str:
    """What a table or a column is called in a query."""
    return "_".join(_words(name))


def query_starter(tables: Sequence[Record]) -> str:
    """A query's starter: its tables as comments, then where to write."""
    lines = []
    for table in tables:
        name = sql_name(_checked_name(table.name, "table"))
        columns = ", ".join(
            f"{sql_name(_checked_name(column.name, 'column'))} "
            f"{re.sub(r'[^A-Za-z0-9 ]', '', column.type).strip().lower() or 'text'}"
            for column in table.fields
        )
        lines.append(f"-- {name}({columns})")
    return _join([*lines, "-- Write your query here"])


def function_name(plan: Plan, language: str) -> str:
    """What the function to complete is called in `language`, as its starter writes it."""
    if language == "python":
        return _snake(plan.function)
    if language == "csharp":
        return _pascal(plan.function)
    name = _camel(plan.function)
    return f"{name}_" if language == "cpp" and name.lower() in _C_NAMES else name


def field_name(name: str, language: str) -> str:
    """What a record's field is called in `language`."""
    if language == "python":
        return _snake(name)
    if language == "csharp":
        return _property(name)
    return _pascal(name) if language == "go" else _camel(name)


def type_name(kind: Type, language: str) -> str:
    """How a compiled language writes a type."""
    if language == "java":
        return _boxed(kind)
    return {"csharp": _cs, "cpp": _cpp, "go": _go}[language](kind)
