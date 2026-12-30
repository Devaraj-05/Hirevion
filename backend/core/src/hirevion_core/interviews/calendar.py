"""An interview in people's calendars (Q40; ADR-0122): a calendar file (RFC 5545) and links that
add it to Google Calendar and Outlook. No calendar account of ours, or theirs, is needed.

One interview is one event for its whole life. Its id never changes and every change has a higher
number, so a calendar that gets the new file moves the event it has instead of adding another,
and the file of a cancelled one takes it out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parseaddr
from typing import Literal
from urllib.parse import quote, urlencode

from hirevion_core.models import Interview

Method = Literal["PUBLISH", "REQUEST", "CANCEL"]
_LINE = 75
REMIND_BEFORE = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    uid: str
    sequence: int
    starts_at: datetime
    ends_at: datetime
    title: str
    description: str
    location: str
    busy: bool
    """Whether it takes up the time. A window of days, to be used at any moment of it, doesn't."""
    link: str = ""
    """The page about it, for calendars that show an address of its own."""
    needs: tuple[str, ...] = ()
    """What to have ready. In the file only: the links that add an event have to stay short."""


@dataclass(frozen=True, slots=True)
class CalendarLinks:
    google: str
    outlook: str


def _event(
    interview: Interview,
    title: str,
    description: str,
    location: str,
    link: str,
    needs: Sequence[str] = (),
) -> CalendarEvent:
    length = interview.expires_at - interview.starts_at
    exact = interview.booked_at is not None or length <= timedelta(
        minutes=2 * interview.duration_minutes
    )
    return CalendarEvent(
        uid=f"interview-{interview.id}@hirevion",
        sequence=interview.calendar_sequence,
        starts_at=interview.starts_at,
        ends_at=interview.expires_at,
        title=title,
        description=description,
        location=location,
        busy=exact,
        link=link,
        needs=tuple(needs),
    )


def for_candidate(
    interview: Interview, *, company: str, job: str, portal: str, needs: Sequence[str] = ()
) -> CalendarEvent:
    exact = interview.booked_at is not None
    when = (
        "Start at the beginning of this time."
        if exact
        else "Start at any time within this window, and leave enough time to finish."
    )
    return _event(
        interview,
        f"{'Interview' if exact else 'Interview window'}: {job}, {company}",
        f"Your AI interview for the {job} role at {company} takes {interview.duration_minutes} "
        f"minutes. {when} You take it in the Hirevion interview app on your Windows computer.\n\n"
        f"Your interviews, the app and help: {portal}",
        "Hirevion interview app (Windows)",
        portal,
        needs,
    )


def for_recruiter(interview: Interview, *, candidate: str, job: str, link: str) -> CalendarEvent:
    exact = interview.booked_at is not None
    return _event(
        interview,
        f"{'AI interview' if exact else 'AI interview window'}: {candidate}, {job}",
        f"{candidate} takes the AI interview for {job} ({interview.duration_minutes} minutes). "
        f"You don't need to be there.\n\n{link}",
        "Hirevion",
        link,
    )


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _escaped(value: str) -> str:
    plain = value.replace("\r\n", "\n").replace("\r", "\n")
    return plain.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _parameter(value: str) -> str:
    """A parameter's value: in quotes, which it can't contain itself (nor a control character)."""
    return '"' + "".join(c for c in value if c >= " " and c != '"') + '"'


def _folded(line: str) -> str:
    """No line is longer than 75 bytes; the rest continues on the next one, after a space. A
    character is never cut in two."""
    lines: list[str] = []
    now, size = "", 0
    for character in line:
        width = len(character.encode("utf-8"))
        if size + width > _LINE:
            lines.append(now)
            now, size = " ", 1
        now += character
        size += width
    return "\r\n".join([*lines, now])


def calendar_file(
    event: CalendarEvent,
    method: Method,
    *,
    now: datetime,
    organizer: str,
    attendee: tuple[str, str] | None = None,
) -> str:
    """The event as an .ics file. `organizer` is an address, with or without a name; `attendee` a
    name and an address. The times are in UTC, so no daylight-saving rule has to travel along:
    each calendar shows them in its owner's own time."""
    name, address = parseaddr(organizer)
    description = event.description
    if event.needs:
        description += "\n\nWhat you need:\n" + "\n".join(f"- {need}" for need in event.needs)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Hirevion//Interviews//EN",
        "CALSCALE:GREGORIAN",
        f"METHOD:{method}",
        "BEGIN:VEVENT",
        f"UID:{event.uid}",
        f"SEQUENCE:{event.sequence}",
        f"DTSTAMP:{_utc(now)}",
        f"DTSTART:{_utc(event.starts_at)}",
        f"DTEND:{_utc(event.ends_at)}",
        f"SUMMARY:{_escaped(event.title)}",
        f"DESCRIPTION:{_escaped(description)}",
        f"LOCATION:{_escaped(event.location)}",
        f"STATUS:{'CANCELLED' if method == 'CANCEL' else 'CONFIRMED'}",
        f"TRANSP:{'OPAQUE' if event.busy else 'TRANSPARENT'}",
        f"ORGANIZER;CN={_parameter(name or address)}:mailto:{address}",
    ]
    if event.link:
        lines.append(f"URL:{event.link}")
    if attendee is not None:
        lines.append(
            f"ATTENDEE;CN={_parameter(attendee[0])};ROLE=REQ-PARTICIPANT;PARTSTAT=ACCEPTED;"
            f"RSVP=FALSE:mailto:{attendee[1]}"
        )
    if method != "CANCEL" and event.busy:
        lines += [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escaped(event.title)}",
            f"TRIGGER:-PT{int(REMIND_BEFORE.total_seconds() // 60)}M",
            "END:VALARM",
        ]
    lines += ["END:VEVENT", "END:VCALENDAR"]
    return "\r\n".join(_folded(line) for line in lines) + "\r\n"


def add_links(event: CalendarEvent, *, work: bool = False) -> CalendarLinks:
    """Pages that open with the event filled in, for its reader to save. `work` is Outlook for a
    company's account instead of a private one."""
    google = urlencode(
        {
            "action": "TEMPLATE",
            "text": event.title,
            "dates": f"{_utc(event.starts_at)}/{_utc(event.ends_at)}",
            "details": event.description,
            "location": event.location,
        },
        quote_via=quote,
    )
    outlook = urlencode(
        {
            "path": "/calendar/action/compose",
            "rru": "addevent",
            "subject": event.title,
            "startdt": event.starts_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "enddt": event.ends_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "body": event.description,
            "location": event.location,
        },
        quote_via=quote,
    )
    host = "outlook.office.com" if work else "outlook.live.com"
    return CalendarLinks(
        google=f"https://calendar.google.com/calendar/render?{google}",
        outlook=f"https://{host}/calendar/0/deeplink/compose?{outlook}",
    )


__all__ = [
    "CalendarEvent",
    "CalendarLinks",
    "Method",
    "add_links",
    "calendar_file",
    "for_candidate",
    "for_recruiter",
]
