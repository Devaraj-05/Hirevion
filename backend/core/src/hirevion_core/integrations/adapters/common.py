"""Small helpers the vendor adapters share (ADR-0065)."""

from __future__ import annotations

import base64
import re
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from hirevion_core.integrations.model import AdapterError, OutboundResult

PAGE = 100
NAME = re.compile(r"^[A-Za-z0-9_]{1,60}$")
_DIGITS = re.compile(r"^[0-9]{1,30}$")
MAX_PAGES = 200  # 20,000 records per listing: a runaway paginator stops, loudly


def basic(user: str, password: str = "") -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def segment(value: object) -> str:
    """An id escaped into one path segment."""
    return quote(str(value), safe="")


def query(path: str, **params: object) -> str:
    present = {k: v for k, v in params.items() if v is not None}
    return f"{path}?{urlencode(present)}" if present else path


def text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    clean = str(value).strip()
    return clean or None


def full_name(first: Any, last: Any) -> str | None:
    return " ".join(part for part in (text(first), text(last)) if part) or None


def first_value(items: Any, key: str = "value") -> str | None:
    """The first entry's `key` in a list of objects (emails, phones)."""
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and text(item.get(key)):
                return text(item.get(key))
            if isinstance(item, str) and item.strip():
                return item.strip()
    return None


def note(result: OutboundResult) -> str:
    """The result as a plain-text note for ATSs that take notes rather than fields."""
    lines = [
        "Hirevion interview result",
        f"Overall score: {_overall(result)}",
        f"Communication: {_score(result.communication_score)}",
        *(f"{skill}: {_score(score)}" for skill, score in sorted(result.skills.items())),
        f"Hiring status: {result.hiring_status}",
        f"Interview: {result.interview_id}",
    ]
    return "\n".join(lines)


def _overall(result: OutboundResult) -> str:
    if result.overall_score is None and result.withheld_reason is not None:
        return "not enough of the interview was assessed to give one"
    return _score(result.overall_score)


def _score(value: float | None) -> str:
    return "not scored" if value is None else f"{value:.1f} / 10"


def digits(value: str) -> bool:
    """ASCII digits only (`str.isdigit` also accepts other scripts' digits, which `int` refuses)."""
    return bool(_DIGITS.fullmatch(value))


def same_origin(url: str, base: str) -> bool:
    """Scheme, host (case-insensitive) and effective port match."""
    a, b = urlsplit(url), urlsplit(base)
    default = {"https": 443, "http": 80}
    return (
        a.scheme == b.scheme
        and (a.hostname or "").lower() == (b.hostname or "").lower()
        and (a.port or default.get(a.scheme)) == (b.port or default.get(b.scheme))
    )


def required(config: dict[str, Any], key: str, what: str) -> str:
    value = text(config.get(key))
    if not value:
        raise AdapterError(f"Give {what} ({key})")
    return value


def guard_pages(page: int, path: str) -> None:
    if page >= MAX_PAGES:
        raise AdapterError(f"{path}: more than {MAX_PAGES} pages; stopping")
