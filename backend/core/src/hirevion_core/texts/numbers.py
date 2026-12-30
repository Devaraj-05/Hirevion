"""Telephone numbers as every provider wants them: E.164, "+919876543210"."""

from __future__ import annotations

import re

from hirevion_core.access.errors import Invalid

_E164 = re.compile(r"\+[1-9]\d{7,14}")
# What we know to be a mobile number in the two countries we are built for. Elsewhere the general
# form has to do; the code that is sent shows whether the number is right.
_INDIA = re.compile(r"\+91[6-9]\d{9}")
_NORTH_AMERICA = re.compile(r"\+1[2-9]\d{2}[2-9]\d{6}")


def normalise(written: str, *, country: str = "IN") -> str:
    """The number somebody typed, with spaces, dots or brackets, in E.164. Without a country code
    it is one of `country`."""
    number = re.sub(r"[\s().\-\u2010-\u2015]", "", written.strip())
    if number.startswith("00"):
        number = f"+{number[2:]}"
    if not number.startswith("+"):
        number = number.removeprefix("0")
        number = f"+1{number.removeprefix('1')}" if country == "US" else f"+91{number}"
    good = _E164.fullmatch(number) is not None
    if number.startswith("+91"):
        good = _INDIA.fullmatch(number) is not None
    elif number.startswith("+1"):
        good = _NORTH_AMERICA.fullmatch(number) is not None
    if not good:
        raise Invalid(
            "invalid-number",
            "Give a mobile number with its country code, such as +91 98765 43210",
            field="number",
        )
    return number


def is_indian(number: str) -> bool:
    return number.startswith("+91")


def masked(number: str) -> str:
    """Enough of it to recognise one's own: "+91 •••• 3210"."""
    code = "+91" if is_indian(number) else "+1" if number.startswith("+1") else number[:3]
    return f"{code} •••• {number[-4:]}"
