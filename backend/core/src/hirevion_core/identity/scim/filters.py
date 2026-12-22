"""SCIM filters, PATCH paths and attribute lists (RFC 7644 §3.4.2.2, §3.4.2.5, §3.5.2).

- **Filters** parse into a small tree: comparisons (`eq ne co sw ew gt ge lt le pr`), `and`,
  `or`, `not (…)`, parentheses and value paths (`emails[type eq "work"]`). A value path may also
  end in a compared sub-attribute, `emails[type eq "work"].value eq "…"`: RFC 7644's grammar
  has it for PATCH paths only, but Entra ID asks for accounts that way. `not` binds
  tightest, then `and`, then `or`; both lean left. Attribute names, operators and the literals
  `true`, `false` and `null` ignore case; strings are JSON strings. Size and depth are capped.
- **Names** are kept lower-cased, with their schema URN when one was given, so the callers match
  them without regard to case (RFC 7643 §2.1).
- **`matches`** evaluates a filter on a JSON document: a PATCH path's value filter on the
  elements of a multi-valued attribute, or a filter on a whole resource. Strings compare without
  regard to case; a comparison on a multi-valued attribute holds when one of its values does.
  The callers that list resources translate the same tree to SQL instead.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from hirevion_core.identity.scim.errors import ScimError

MAX_FILTER_LENGTH = 2000
MAX_DEPTH = 32
MAX_COMPARISONS = 100
OPERATORS = frozenset({"eq", "ne", "co", "sw", "ew", "gt", "ge", "lt", "le", "pr"})
ORDERING = frozenset({"gt", "ge", "lt", "le"})
_STRING = re.compile(r'"(?:[^"\\\x00-\x1f]|\\.)*"')
_WORD = re.compile(r"[A-Za-z0-9_$:.+\-]+")
_NAME = re.compile(r"[A-Za-z$][A-Za-z0-9_$\-]*")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")

Literal = str | bool | int | float | None


@dataclass(frozen=True, slots=True)
class AttrPath:
    attribute: str
    sub: str | None = None
    schema: str | None = None


@dataclass(frozen=True, slots=True)
class Compare:
    path: AttrPath
    op: str
    value: Literal = None


@dataclass(frozen=True, slots=True)
class And:
    left: Filter
    right: Filter


@dataclass(frozen=True, slots=True)
class Or:
    left: Filter
    right: Filter


@dataclass(frozen=True, slots=True)
class Not:
    inner: Filter


@dataclass(frozen=True, slots=True)
class ValuePath:
    path: AttrPath
    filter: Filter


Filter = Compare | And | Or | Not | ValuePath


@dataclass(frozen=True, slots=True)
class PatchPath:
    """`name.givenName`, `emails[type eq "work"].value`, `members[value eq "…"]`."""

    attr: AttrPath
    filter: Filter | None = None
    sub: str | None = None


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str  # "(", ")", "[", "]", ".", "string" or "word"
    text: str


def _tokens(text: str, fail: type[_Failure]) -> list[_Token]:
    tokens: list[_Token] = []
    at = 0
    while at < len(text):
        char = text[at]
        if char.isspace():
            at += 1
        elif char in "()[]":
            tokens.append(_Token(char, char))
            at += 1
        elif char == "." and tokens and tokens[-1].kind == "]":
            tokens.append(_Token(".", char))
            at += 1
        elif char == '"':
            found = _STRING.match(text, at)
            if found is None:
                raise fail("a string isn't closed")
            tokens.append(_Token("string", found.group()))
            at = found.end()
        else:
            found = _WORD.match(text, at)
            if found is None:
                raise fail(f"unexpected {char!r}")
            tokens.append(_Token("word", found.group()))
            at = found.end()
    return tokens


class _Failure(ScimError):
    scim = "invalidFilter"

    def __init__(self, detail: str) -> None:
        super().__init__(400, f"The {self.noun} is invalid: {detail}", self.scim)

    noun = "filter"


class _FilterFailure(_Failure):
    pass


class _PathFailure(_Failure):
    scim = "invalidPath"
    noun = "path"


class _ListFailure(_Failure):
    scim = "invalidValue"
    noun = "attribute list"


def _attr_path(word: str, fail: type[_Failure]) -> AttrPath:
    schema: str | None = None
    rest = word
    if ":" in word:
        prefix, _, rest = word.rpartition(":")
        if not prefix.lower().startswith("urn:") or not rest:
            raise fail(f"{word!r} isn't an attribute")
        schema = prefix.lower()
    parts = rest.split(".")
    if len(parts) > 2 or not all(_NAME.fullmatch(part) for part in parts):
        raise fail(f"{word!r} isn't an attribute")
    return AttrPath(parts[0].lower(), parts[1].lower() if len(parts) == 2 else None, schema)


class _Parser:
    def __init__(self, tokens: list[_Token], fail: type[_Failure]) -> None:
        self.tokens = tokens
        self.at = 0
        self.fail = fail
        self.comparisons = 0

    def peek(self) -> _Token | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def take(self) -> _Token:
        token = self.peek()
        if token is None:
            raise self.fail("it ends too early")
        self.at += 1
        return token

    def expect(self, kind: str) -> _Token:
        token = self.take()
        if token.kind != kind:
            raise self.fail(f"expected {kind!r}, found {token.text!r}")
        return token

    def keyword(self, *words: str) -> bool:
        token = self.peek()
        return token is not None and token.kind == "word" and token.text.lower() in words

    def done(self) -> None:
        token = self.peek()
        if token is not None:
            raise self.fail(f"unexpected {token.text!r}")

    def filter(self, depth: int, in_value: bool) -> Filter:
        if depth > MAX_DEPTH:
            raise self.fail("it is nested too deep")
        left = self.conjunction(depth, in_value)
        while self.keyword("or"):
            self.at += 1
            left = Or(left, self.conjunction(depth, in_value))
        return left

    def conjunction(self, depth: int, in_value: bool) -> Filter:
        left = self.unary(depth, in_value)
        while self.keyword("and"):
            self.at += 1
            left = And(left, self.unary(depth, in_value))
        return left

    def unary(self, depth: int, in_value: bool) -> Filter:
        token = self.take()
        if token.kind == "word" and token.text.lower() == "not":
            self.expect("(")
            inner = self.filter(depth + 1, in_value)
            self.expect(")")
            return Not(inner)
        if token.kind == "(":
            inner = self.filter(depth + 1, in_value)
            self.expect(")")
            return inner
        if token.kind != "word":
            raise self.fail(f"expected an attribute, found {token.text!r}")
        path = _attr_path(token.text, self.fail)
        following = self.peek()
        if following is not None and following.kind == "[":
            if in_value or path.sub is not None:
                raise self.fail("a value filter can't be used here")
            self.at += 1
            inner = self.filter(depth + 1, True)
            self.expect("]")
            after = self.peek()
            if after is None or after.kind != ".":
                return ValuePath(path, inner)
            self.at += 1
            word = self.expect("word").text
            if not _NAME.fullmatch(word):
                raise self.fail(f"{word!r} isn't a sub-attribute")
            # One value must pass both: the filter in the brackets and the comparison after it.
            return ValuePath(path, And(inner, self.comparison(AttrPath(word.lower()))))
        return self.comparison(path)

    def comparison(self, path: AttrPath) -> Filter:
        op = self.take()
        if op.kind != "word" or op.text.lower() not in OPERATORS:
            raise self.fail(f"expected an operator, found {op.text!r}")
        self.comparisons += 1
        if self.comparisons > MAX_COMPARISONS:
            raise self.fail("it has too many comparisons")
        if op.text.lower() == "pr":
            return Compare(path, "pr")
        return Compare(path, op.text.lower(), self.literal())

    def literal(self) -> Literal:
        token = self.take()
        if token.kind == "string":
            try:
                value = json.loads(token.text)
            except ValueError as error:
                raise self.fail("a string has a bad escape") from error
            return str(value)
        if token.kind == "word":
            word = token.text.lower()
            if word in ("true", "false"):
                return word == "true"
            if word == "null":
                return None
            if _NUMBER.fullmatch(token.text):
                return float(token.text) if any(c in word for c in ".e") else int(token.text)
        raise self.fail(f"{token.text!r} isn't a value; quote strings")


def parse_filter(text: str) -> Filter:
    if len(text) > MAX_FILTER_LENGTH:
        raise _FilterFailure(f"it is too long (over {MAX_FILTER_LENGTH} characters)")
    parser = _Parser(_tokens(text, _FilterFailure), _FilterFailure)
    if parser.peek() is None:
        raise _FilterFailure("it is empty")
    found = parser.filter(1, False)
    parser.done()
    return found


def parse_path(text: str) -> PatchPath:
    if len(text) > MAX_FILTER_LENGTH:
        raise _PathFailure("it is too long")
    parser = _Parser(_tokens(text, _PathFailure), _PathFailure)
    token = parser.take()
    if token.kind != "word":
        raise _PathFailure(f"expected an attribute, found {token.text!r}")
    attr = _attr_path(token.text, _PathFailure)
    if parser.peek() is None:
        return PatchPath(attr)
    parser.expect("[")
    if attr.sub is not None:
        raise _PathFailure("a value filter goes on a multi-valued attribute")
    inner = parser.filter(2, True)
    parser.expect("]")
    sub: str | None = None
    if parser.peek() is not None:
        parser.expect(".")
        word = parser.expect("word").text
        if not _NAME.fullmatch(word):
            raise _PathFailure(f"{word!r} isn't a sub-attribute")
        sub = word.lower()
    parser.done()
    return PatchPath(attr, inner, sub)


def parse_attribute_list(text: str | None) -> list[AttrPath]:
    """The `attributes` or `excludedAttributes` parameter: comma-separated attribute paths."""
    if not text:
        return []
    if len(text) > MAX_FILTER_LENGTH:
        raise _ListFailure("it is too long")
    return [_attr_path(item.strip(), _ListFailure) for item in text.split(",") if item.strip()]


# Evaluation on JSON documents


def _get(document: Mapping[str, Any], name: str) -> Any:
    for key, value in document.items():
        if key.lower() == name:
            return value
    return None


def _present(value: Any) -> bool:
    return value is not None and value != "" and value != [] and value != {}


def _candidates(document: Mapping[str, Any], path: AttrPath) -> list[Any]:
    value = _get(document, path.attribute)
    if isinstance(value, list):
        found = []
        for item in value:
            if isinstance(item, Mapping):
                found.append(_get(item, path.sub or "value"))
            elif path.sub is None:
                found.append(item)
        return [item for item in found if item is not None]
    if path.sub is not None:
        value = _get(value, path.sub) if isinstance(value, Mapping) else None
    return [] if value is None else [value]


def _compare(op: str, actual: Any, wanted: Literal) -> bool:
    if isinstance(wanted, bool) or isinstance(actual, bool):
        if op != "eq":
            raise _FilterFailure(f"{op!r} can't compare true or false")
        return actual is wanted
    if isinstance(wanted, int | float):
        if op in ("co", "sw", "ew"):
            raise _FilterFailure(f"{op!r} needs a string")
        if not isinstance(actual, int | float):
            return False
        return _ordered(op, actual, wanted)
    if not isinstance(wanted, str) or not isinstance(actual, str):
        return False
    have, want = actual.casefold(), wanted.casefold()
    if op == "co":
        return want in have
    if op == "sw":
        return have.startswith(want)
    if op == "ew":
        return have.endswith(want)
    return _ordered(op, have, want)


def _ordered(op: str, have: Any, want: Any) -> bool:
    if op == "eq":
        return bool(have == want)
    if op == "gt":
        return bool(have > want)
    if op == "ge":
        return bool(have >= want)
    if op == "lt":
        return bool(have < want)
    return bool(have <= want)


def matches(found: Filter, document: Mapping[str, Any]) -> bool:
    if isinstance(found, And):
        return matches(found.left, document) and matches(found.right, document)
    if isinstance(found, Or):
        return matches(found.left, document) or matches(found.right, document)
    if isinstance(found, Not):
        return not matches(found.inner, document)
    if isinstance(found, ValuePath):
        values = _get(document, found.path.attribute)
        items = values if isinstance(values, list) else [values]
        return any(isinstance(item, Mapping) and matches(found.filter, item) for item in items)
    values = _candidates(document, found.path)
    present = [value for value in values if _present(value)]
    if found.op == "pr":
        return bool(present)
    if found.value is None:
        if found.op not in ("eq", "ne"):
            raise _FilterFailure(f"{found.op!r} can't compare null")
        return not present if found.op == "eq" else bool(present)
    if found.op == "ne":
        return not any(_compare("eq", value, found.value) for value in values)
    return any(_compare(found.op, value, found.value) for value in values)
