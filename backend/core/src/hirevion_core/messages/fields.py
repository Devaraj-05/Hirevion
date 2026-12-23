"""The fields a message may hold, and filling them in.

`{{first_name}}` becomes the person's own value. That is all a text can do: there are no
conditions, no code and no fields but these, so nothing a recruiter writes can run anything, and a
field that doesn't exist is refused as the text is written, not found out by the candidate. A
value is never read for fields of its own.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from hirevion_core.access.errors import Invalid

FIELDS = ("name", "first_name", "job", "company", "sender", "support_email", "portal_link")
SUBJECT_MAX = 200
BODY_MAX = 10_000

_FIELD = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u2028\u2029]")


def tidy(text: str) -> str:
    """Line ends as `\\n`, no control characters, no spaces at the ends."""
    return _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def check(subject: str, body: str) -> tuple[str, str]:
    """The subject (one line) and the text, tidied; refuses an unknown or unfinished field."""
    subject, body = " ".join(tidy(subject).split()), tidy(body)
    for name, text, most in (("subject", subject, SUBJECT_MAX), ("body", body, BODY_MAX)):
        if not text:
            raise Invalid("message-empty", "Write a subject and a text", field=name)
        if len(text) > most:
            raise Invalid("message-too-long", f"Keep this to {most} characters", field=name)
        for field in _FIELD.findall(text):
            if field not in FIELDS:
                raise Invalid(
                    "unknown-field",
                    f"There is no field {{{{{field}}}}}",
                    field=name,
                    detail="The fields are " + ", ".join(f"{{{{{f}}}}}" for f in FIELDS),
                )
        rest = _FIELD.sub("", text)
        if "{{" in rest or "}}" in rest:
            raise Invalid("unfinished-field", "A field starts with {{ and ends with }}", field=name)
    return subject, body


def fill(text: str, values: Mapping[str, str]) -> str:
    return _FIELD.sub(lambda found: values[found[1]], text)


def first_name(name: str) -> str:
    """The name to greet someone by: the first word, unless that is an initial."""
    words = name.split()
    if not words:
        return name
    first = words[0]
    return first if len(first.rstrip(".")) > 2 or len(words) == 1 else name
