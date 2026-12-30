"""Interviews taken in a browser, for a candidate on a Mac or Linux (Q132; ADR-0164).

Off until an organisation allows it (`organization_settings.candidate_access.browser_interviews`);
then a recruiter chooses it for one interview at a time, and `interviews.policy.browser` pins the
choice. A browser session is a client of its own (`candidate_devices.client`, the tokens' `client`
claim): it gets a token and a start only for an interview that allows it.

A page can't see what the Windows app sees. What it couldn't look at is written on the interview's
session as `not_checked` when the interview starts, by the server and not by the page, and is
shown as "not checked in a browser" wherever a recruiter reads about the monitoring. It is never
a pass, and never an event against the candidate.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid, Refused
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews.lifecycle import By, record_event
from hirevion_core.models import Interview

Client = Literal["app", "browser"]
SETTING = "browser_interviews"
"""Its key in the organisation's `candidate_access`."""
NOT_STARTED = ("scheduled", "invited")

NEVER_SEEN = (
    "running_apps",
    "hidden_windows",
    "app_integrity",
    "remote_session",
    "virtual_machine",
    "virtual_devices",
)
"""What no page can look at: the programs that are open, windows hidden from the recording,
whether the program that asks is the one we released, a remote desktop, a virtual machine, and
whether a camera or a microphone is a program."""
DISPLAYS = "displays"
WHOLE_SCREEN = "whole_screen"
"""What only some browsers tell: how many screens there are, and whether the whole screen is
shared rather than one window."""
NOT_CHECKED = (*NEVER_SEEN, DISPLAYS, WHOLE_SCREEN)
SURFACE_UNKNOWN = "surface-unknown"
"""The value of the `screen_capture` check where the browser doesn't say what is shared."""

WINDOWS_ONLY = frozenset({"privacy", "media_foundation", "webview2"})
"""System checks of Windows itself: there is nothing to check in a browser."""
MAY_BE_UNKNOWN = frozenset({"displays", "cpu", "memory", "disk"})
"""System checks a page can only sometimes answer. Not knowing is no reason to refuse, and is
kept as not checked."""


def is_browser(client: str | None) -> bool:
    return client == "browser"


def allowed(policy: Mapping[str, Any] | None) -> bool:
    """Whether the interview may be taken in a browser. Interviews from before this existed say
    nothing about it, which is no."""
    return (policy or {}).get("browser") is True


def browser_page(settings: IdentitySettings) -> str:
    """Where such an interview is taken: on the candidate's own host, beside the portal."""
    return f"{settings.candidate_origin.rstrip('/')}/interview/"


def offered(candidate_access: Mapping[str, Any] | None) -> bool:
    """Whether the organisation lets its recruiters choose a browser at all."""
    return (candidate_access or {}).get(SETTING) is True


def choice(wanted: bool | None, *, organisation: bool) -> bool:
    """What a new interview's policy says; refuses a browser the organisation doesn't offer."""
    if wanted and not organisation:
        raise Invalid(
            "browser-not-offered",
            "Your organisation holds interviews in the Windows app only",
            field="browser",
        )
    return bool(wanted)


def require_allowed(policy: Mapping[str, Any] | None, client: str | None) -> None:
    if is_browser(client) and not allowed(policy):
        raise Refused("browser-not-allowed", "This interview needs the app for Windows")


async def set_browser(
    session: AsyncSession, interview: Interview, wanted: bool, by: By, *, organisation: bool
) -> bool:
    """Lets an interview that hasn't started be taken in a browser, or takes that back; False
    when it is so already. The caller holds the interview's row, so a start at the same moment
    waits for this."""
    if interview.status not in NOT_STARTED:
        raise Conflict("interview-started", "This can only be changed before the interview starts")
    if wanted == allowed(interview.policy):
        return False
    interview.policy = {**interview.policy, "browser": choice(wanted, organisation=organisation)}
    await session.flush()
    await record_event(
        session,
        interview,
        "browser_allowed" if wanted else "browser_not_allowed",
        by,
        from_status=interview.status,
    )
    return True


def mandatory_checks(checks: Iterable[str], client: str | None) -> list[str]:
    """The system checks this client has to pass, of those the interview asks for."""
    if not is_browser(client):
        return list(checks)
    return [check for check in checks if check not in WINDOWS_ONLY]


def not_known(check: str, status: str | None, client: str | None) -> bool:
    """A check that a browser couldn't answer: neither passed nor failed."""
    return is_browser(client) and check in MAY_BE_UNKNOWN and status in (None, "skipped")


def not_checked(results: Sequence[Mapping[str, Any]]) -> list[str]:
    """What wasn't checked in an interview that starts in a browser, from its system check."""
    by_name = {str(item.get("check")): item for item in results}
    found = list(NEVER_SEEN)
    if by_name.get("displays", {}).get("status") in (None, "skipped"):
        found.append(DISPLAYS)
    screen = by_name.get("screen_capture", {})
    if screen.get("status") != "pass" or screen.get("value") == SURFACE_UNKNOWN:
        found.append(WHOLE_SCREEN)
    return found
