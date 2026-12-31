"""What people are told about: who may be told, and how unless they say otherwise."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Email = Literal["off", "now", "daily"]
EMAILS: tuple[Email, ...] = ("off", "now", "daily")


@dataclass(frozen=True, slots=True)
class Kind:
    permissions: tuple[str, ...]
    """Any one of these is needed, both when it is written down and when it is read."""
    email: Email
    urgent: bool = False
    """Not held back by quiet hours: somebody waits, something has stopped working, or an account
    may be in danger."""


KINDS: dict[str, Kind] = {
    "help_requested": Kind(("interviews.manage",), "now", urgent=True),
    "problem_reported": Kind(("interviews.manage",), "now"),
    "no_time_suits": Kind(("interviews.manage",), "now", urgent=True),
    "evaluation_ready": Kind(("reports.interview.view",), "now"),
    "decision_needed": Kind(("hiring.decide",), "daily"),
    "resumes_screened": Kind(("candidates.view",), "off"),
    "interview_scheduled": Kind(("interviews.view",), "off"),
    "interview_booked": Kind(("interviews.view",), "daily"),
    "interview_completed": Kind(("interviews.view",), "off"),
    "interview_missed": Kind(("interviews.view",), "daily"),
    "request_received": Kind(("candidates.requests.view",), "now"),
    "request_due": Kind(("candidates.requests.manage",), "now"),
    "email_bounced": Kind(("candidates.manage",), "daily"),
    "connection_failing": Kind(
        ("admin.webhooks.manage", "admin.integrations.manage"), "now", urgent=True
    ),
    "budget_warning": Kind(("admin.usage.view",), "now", urgent=True),
    "new_sign_in": Kind(("account.manage",), "now", urgent=True),
}
"""In the order the settings list them. In the app every one is on unless turned off."""


def allowed(permissions: frozenset[str]) -> list[str]:
    """The kinds somebody with these permissions can be told about."""
    return [name for name, kind in KINDS.items() if any(p in permissions for p in kind.permissions)]
