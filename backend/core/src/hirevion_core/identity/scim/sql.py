"""SCIM filters as SQL (ADR-0101): each comparison becomes a condition on an allowlisted column
or expression, with bound values only, so a filter can never write SQL.

Every condition is true or false, never null, so `not` and `ne` behave: a missing value is not
equal to anything, `ne` holds for it, and `pr` doesn't. Strings that aren't case-exact compare in
lower case; `co`, `sw` and `ew` escape the LIKE wildcards. Booleans take `eq`, `ne` and `pr`;
times take ISO 8601 values. Anything else is a 400 `invalidFilter`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Text, and_, cast, false, func, not_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from hirevion_core.db.search import like_escape
from hirevion_core.identity.scim.errors import ScimError
from hirevion_core.identity.scim.filters import And, Compare, Filter, Not, Or, ValuePath

Condition = ColumnElement[bool]


def unsupported(name: str) -> ScimError:
    return ScimError(400, f"Filtering on {name} isn't supported", "invalidFilter")


def _bad(detail: str) -> ScimError:
    return ScimError(400, detail, "invalidFilter")


def _sure(condition: Any, default: bool = False) -> Condition:
    return func.coalesce(condition, true() if default else false())


def string(found: Compare, column: Any, *, exact: bool = False) -> Condition:
    text_column = cast(column, Text)
    present = and_(text_column.is_not(None), text_column != "")
    op, value = found.op, found.value
    if op == "pr":
        return _sure(present)
    if value is None:
        if op == "eq":
            return not_(_sure(present))
        if op == "ne":
            return _sure(present)
        raise _bad(f"{op!r} can't compare null")
    if not isinstance(value, str):
        if op == "eq":
            return false()
        if op == "ne":
            return true()
        raise _bad(f"{op!r} needs a string for {found.path.attribute}")
    left = text_column if exact else func.lower(text_column)
    right = value if exact else value.lower()
    if op == "eq":
        return _sure(left == right)
    if op == "ne":
        return _sure(left != right, default=True)
    if op == "co":
        return _sure(left.like(f"%{like_escape(right)}%", escape="\\"))
    if op == "sw":
        return _sure(left.like(f"{like_escape(right)}%", escape="\\"))
    if op == "ew":
        return _sure(left.like(f"%{like_escape(right)}", escape="\\"))
    if op == "gt":
        return _sure(left > right)
    if op == "ge":
        return _sure(left >= right)
    if op == "lt":
        return _sure(left < right)
    return _sure(left <= right)


def boolean(found: Compare, holds: Condition, present: Condition) -> Condition:
    op, value = found.op, found.value
    if op == "pr":
        return _sure(present)
    if value is None and op in ("eq", "ne"):
        return not_(_sure(present)) if op == "eq" else _sure(present)
    if op not in ("eq", "ne"):
        raise _bad(f"{op!r} can't compare true or false")
    if not isinstance(value, bool):
        return false() if op == "eq" else true()
    matched = and_(present, holds if value else not_(holds))
    return _sure(matched) if op == "eq" else not_(_sure(matched))


def moment(found: Compare, column: Any) -> Condition:
    op, value = found.op, found.value
    if op == "pr":
        return true()
    if not isinstance(value, str) or op in ("co", "sw", "ew"):
        raise _bad(
            f"{found.path.attribute}.{found.path.sub} takes a time compared with eq, ne, "
            "gt, ge, lt or le"
        )
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise _bad(f"{value!r} isn't a time") from error
    if when.tzinfo is None:
        raise _bad(f"{value!r} needs a time zone")
    comparisons: Mapping[str, Callable[[Any], Any]] = {
        "eq": lambda c: c == when,
        "ne": lambda c: c != when,
        "gt": lambda c: c > when,
        "ge": lambda c: c >= when,
        "lt": lambda c: c < when,
        "le": lambda c: c <= when,
    }
    return _sure(comparisons[op](column), default=op == "ne")


@dataclass(frozen=True, slots=True)
class Field:
    """A sub-attribute of a multi-valued attribute's values: its kind and its expression."""

    kind: str  # "string", "exact" or "boolean"
    expression: Any


def element(found: Filter, fields: Mapping[str, Field], attribute: str) -> Condition:
    """A value filter (`type eq "work" and value co "@x"`) on one value's fields."""
    if isinstance(found, And):
        return and_(element(found.left, fields, attribute), element(found.right, fields, attribute))
    if isinstance(found, Or):
        return or_(element(found.left, fields, attribute), element(found.right, fields, attribute))
    if isinstance(found, Not):
        return not_(element(found.inner, fields, attribute))
    if isinstance(found, ValuePath) or found.path.sub is not None:
        raise unsupported(f"{attribute} with nested paths")
    field = fields.get(found.path.attribute)
    if field is None:
        raise unsupported(f"{attribute}.{found.path.attribute}")
    if field.kind == "boolean":
        return boolean(found, field.expression, field.expression.is_not(None))
    return string(found, field.expression, exact=field.kind == "exact")
