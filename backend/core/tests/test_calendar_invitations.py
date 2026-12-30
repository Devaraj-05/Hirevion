"""The invitation in an email, as calendars and mail programs read it (Q108; ADR-0122).

The rules checked are RFC 5545 (the file), RFC 5546 (what an invitation and a cancellation hold)
and RFC 6047 (how email carries them), with what the programs do with it: Outlook takes the first
`text/calendar` part for the invitation and shows the HTML of the same `multipart/alternative` as
its text (Microsoft's MS-STANOICAL, V0341 to V0346)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.message import EmailMessage
from email.policy import default
from typing import Any

import pytest

from hirevion_core.ids import uuid7
from hirevion_core.interviews.calendar import Method, calendar_file, for_candidate
from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.mail.smtp import _WIRE, compose
from hirevion_core.models import Interview

from .ical_reader import Component, read

NOW = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)
STARTS = datetime(2026, 12, 28, 4, 30, tzinfo=UTC)
NEEDS = ("Windows 10 or later, 64-bit", "A camera; and a microphone, both working")


def interview(**extra: Any) -> Interview:
    return Interview(
        **{
            "id": uuid7(),
            "starts_at": STARTS,
            "expires_at": STARTS + timedelta(minutes=45),
            "duration_minutes": 45,
            "calendar_sequence": 0,
            "booked_at": NOW,
            "booking_page_id": uuid7(),
            **extra,
        }
    )


def written(row: Interview, method: Method) -> str:
    return calendar_file(
        for_candidate(
            row,
            company="Söhne; & Co, Ltd",
            job="C\\C++ Engineer, Pune",
            portal="https://candidate.example.test",
            needs=NEEDS,
        ),
        method,
        now=NOW,
        organizer='"Söhne, Hiring" <hiring@mail.example.test>',
        attendee=('Asha "Ash" Rao', "asha@example.test"),
    )


def event_of(calendar: Component) -> Component:
    [event] = calendar.inside
    assert event.name == "VEVENT"
    return event


@pytest.mark.parametrize("method", ["REQUEST", "CANCEL"])
def test_the_file_holds_what_an_invitation_has_to(method: Method) -> None:
    row = interview(calendar_sequence=2)
    calendar = read(written(row, method).encode("utf-8"))
    assert calendar["VERSION"].value == "2.0" and calendar["METHOD"].value == method
    event = event_of(calendar)
    # RFC 5546, sections 3.2.2 and 3.2.5.
    for name in ("ATTENDEE", "DTSTAMP", "ORGANIZER", "SEQUENCE", "UID", "SUMMARY"):
        assert name in event, name
    assert event["UID"].value == f"interview-{row.id}@hirevion"
    assert event["SEQUENCE"].value == "2"
    assert (event["DTSTART"].moment, event["DTEND"].moment) == (row.starts_at, row.expires_at)
    assert event["ORGANIZER"].value == "mailto:hiring@mail.example.test"
    assert event["ORGANIZER"].parameters["CN"] == "Söhne, Hiring"
    assert event["ATTENDEE"].value == "mailto:asha@example.test"
    assert event["ATTENDEE"].parameters["CN"] == "Asha Ash Rao"
    assert event["SUMMARY"].text == "Interview: C\\C++ Engineer, Pune, Söhne; & Co, Ltd"
    told = event["DESCRIPTION"].text
    assert "https://candidate.example.test" in told and all(need in told for need in NEEDS)
    assert event["URL"].value == "https://candidate.example.test"
    assert event["STATUS"].value == ("CANCELLED" if method == "CANCEL" else "CONFIRMED")
    # A cancellation holds no alarm (RFC 5546, section 3.2.5).
    assert [part.name for part in event.inside] == ([] if method == "CANCEL" else ["VALARM"])


def test_a_change_is_the_same_event_with_a_higher_number() -> None:
    row = interview()
    first = event_of(read(written(row, "REQUEST").encode("utf-8")))
    row.starts_at += timedelta(days=1)
    row.expires_at += timedelta(days=1)
    row.calendar_sequence += 1
    moved = event_of(read(written(row, "REQUEST").encode("utf-8")))
    assert moved["UID"].value == first["UID"].value
    assert int(moved["SEQUENCE"].value) > int(first["SEQUENCE"].value)
    assert moved["DTSTART"].moment == first["DTSTART"].moment + timedelta(days=1)


def carried(method: Method) -> tuple[EmailMessage, str]:
    file = written(interview(), method)
    mail = RenderedMail(subject="s", text="the text", html="<p>the text</p>", calendar=file)
    raw = compose(MailSettings(), "asha@example.test", mail).as_bytes(policy=_WIRE)
    assert all(len(line) <= 998 for line in raw.split(b"\r\n"))
    message = message_from_bytes(raw, policy=default)
    assert isinstance(message, EmailMessage)
    return message, file


@pytest.mark.parametrize("method", ["REQUEST", "CANCEL"])
def test_the_email_carries_it_as_mail_programs_look_for_it(method: Method) -> None:
    message, file = carried(method)
    assert message.get_content_type() == "multipart/mixed"
    forms, attached = message.iter_parts()
    assert forms.get_content_type() == "multipart/alternative"
    kinds = [part.get_content_type() for part in forms.iter_parts()]
    assert kinds == ["text/plain", "text/html", "text/calendar"]
    invitation = list(forms.iter_parts())[2]
    # RFC 6047, section 2.4: the header names the method in the file, and the characters it uses.
    assert invitation["content-type"].params["method"] == method
    assert invitation["content-type"].params["charset"] == "utf-8"
    assert invitation.get_content_disposition() is None
    assert invitation.get_payload(decode=True) == file.encode("utf-8")
    # The file for everything else, under a type Outlook doesn't take for a second invitation.
    assert attached.get_content_type() == "application/ics"
    assert attached.get_filename() == "interview.ics"
    assert attached.get_payload(decode=True) == file.encode("utf-8")


def test_the_text_of_the_email_is_still_there() -> None:
    message, _ = carried("REQUEST")
    for kind in ("html", "plain"):
        body = message.get_body((kind,))
        assert body is not None and "the text" in body.get_content()


def test_an_email_without_a_time_has_no_invitation() -> None:
    mail = RenderedMail(subject="s", text="the text", html="<p>the text</p>")
    message = compose(MailSettings(), "asha@example.test", mail)
    assert message.get_content_type() == "multipart/alternative"
    assert "calendar" not in message.as_string()
