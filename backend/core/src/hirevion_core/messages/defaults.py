"""The texts an organisation starts with, until it writes its own.

They say what was decided and what happens next. A rejection is kind and short, promises nothing,
and never gives the reason: the recruiter writes that in, if they want to.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DefaultText:
    name: str
    subject: str
    body: str


_SHORTLISTED = DefaultText(
    "Shortlisted",
    "Your application for {{job}} at {{company}}",
    """Hello {{first_name}},

Thank you for applying for {{job}} at {{company}}. We have read your application and would like to take it further.

We will write to you soon with the next step. You don't need to do anything until then.

Kind regards,
{{sender}}
{{company}}""",  # noqa: E501
)
_SELECTED = DefaultText(
    "Selected",
    "Good news about your application for {{job}}",
    """Hello {{first_name}},

Thank you for the time you gave us. We are happy to tell you that you have been selected for {{job}} at {{company}}.

We will contact you shortly about the offer and the next steps. If you have a question before that, write to {{support_email}}.

Congratulations, and kind regards,
{{sender}}
{{company}}""",  # noqa: E501
)
_REJECTED = DefaultText(
    "Not selected",
    "Your application for {{job}} at {{company}}",
    """Hello {{first_name}},

Thank you for your interest in {{job}} at {{company}}, and for the time you put into your application.

We have decided not to take it further this time. We know this isn't the news you hoped for.

You are welcome to apply again when another role suits you. We wish you every success.

Kind regards,
{{sender}}
{{company}}""",  # noqa: E501
)
_GENERAL = DefaultText(
    "Blank message",
    "About your application for {{job}}",
    """Hello {{first_name}},



Kind regards,
{{sender}}
{{company}}""",
)

# The two languages read the same here; each has its own entry, so either can change alone.
DEFAULTS: dict[str, dict[str, DefaultText]] = {
    locale: {
        "general": _GENERAL,
        "shortlisted": _SHORTLISTED,
        "selected": _SELECTED,
        "rejected": _REJECTED,
    }
    for locale in ("en-IN", "en-US")
}
