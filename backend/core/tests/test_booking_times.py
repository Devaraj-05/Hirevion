"""What an offer of times comes to, also across a change of the clocks, and the calendar file
(Q109, Q40; ADR-0122). No database."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from email import message_from_bytes
from email.policy import default
from itertools import pairwise
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import pytest

from hirevion_core.access.errors import Invalid
from hirevion_core.ids import uuid7
from hirevion_core.interviews.booking import Offer, Pattern, offered_times
from hirevion_core.interviews.calendar import (
    add_links,
    calendar_file,
    for_candidate,
    for_recruiter,
)
from hirevion_core.interviews.invitations import format_time
from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.mail.smtp import _WIRE, compose
from hirevion_core.models import Interview

NOW = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)


def pattern(first: date, last: date, opens: time, closes: time, **extra: object) -> Pattern:
    return Pattern(
        weekdays=extra.pop("weekdays", range(7)),  # type: ignore[arg-type]
        first_day=first,
        last_day=last,
        opens=opens,
        closes=closes,
        gap_minutes=extra.pop("gap_minutes", 0),  # type: ignore[arg-type]
    )


def offer(zone: str, **extra: object) -> Offer:
    return Offer(timezone=zone, slot_minutes=int(str(extra.pop("minutes", 60))), **extra)  # type: ignore[arg-type]


def walls(times: list[datetime], zone: str) -> list[str]:
    return [one.astimezone(ZoneInfo(zone)).strftime("%a %d %H:%M") for one in times]


def test_a_pattern_gives_each_chosen_day_its_times_with_the_gap() -> None:
    found = offered_times(
        offer(
            "Asia/Kolkata",
            minutes=45,
            pattern=pattern(
                date(2026, 3, 2), date(2026, 3, 8), time(10), time(13), weekdays=(0, 2),
                gap_minutes=15,
            ),
        ),
        NOW,
    )  # fmt: skip
    assert walls(found, "Asia/Kolkata") == [
        "Mon 02 10:00", "Mon 02 11:00", "Mon 02 12:00", "Wed 04 10:00", "Wed 04 11:00",
        "Wed 04 12:00",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("zone", "days"),
    [
        ("Europe/London", (date(2026, 3, 27), date(2026, 3, 30))),  # forward on Sun 29 March
        ("Europe/London", (date(2026, 10, 23), date(2026, 10, 26))),  # back on Sun 25 October
        ("America/New_York", (date(2026, 3, 6), date(2026, 3, 9))),  # forward on Sun 8 March
    ],
)
def test_ten_in_the_morning_stays_ten_in_the_morning_when_the_clocks_change(
    zone: str, days: tuple[date, date]
) -> None:
    now = datetime.combine(days[0], time(0), UTC) - timedelta(days=5)
    found = offered_times(offer(zone, pattern=pattern(*days, time(10), time(11))), now)
    assert [one.astimezone(ZoneInfo(zone)).time() for one in found] == [time(10)] * 4
    # By the hours that pass, one of the days is an hour shorter or longer than the others.
    gaps = {later - sooner for sooner, later in pairwise(found)}
    assert gaps in (
        {timedelta(hours=24), timedelta(hours=23)},
        {timedelta(hours=24), timedelta(hours=25)},
    )


def test_an_hour_the_clocks_skip_is_not_offered_and_no_time_overlaps_another() -> None:
    night = pattern(date(2026, 3, 29), date(2026, 3, 29), time(0, 30), time(4, 30))
    found = offered_times(offer("Europe/London", pattern=night), NOW)
    # 01:30 doesn't exist that night: after 00:30 comes 02:30, which is an hour later.
    assert walls(found, "Europe/London") == ["Sun 29 00:30", "Sun 29 02:30", "Sun 29 03:30"]
    assert all(b - a >= timedelta(hours=1) for a, b in pairwise(found))


def test_an_hour_the_clocks_show_twice_is_offered_once() -> None:
    night = pattern(date(2026, 10, 25), date(2026, 10, 25), time(0), time(3))
    now = datetime(2026, 10, 20, tzinfo=UTC)
    found = offered_times(offer("Europe/London", pattern=night), now)
    assert walls(found, "Europe/London") == ["Sun 25 00:00", "Sun 25 01:00", "Sun 25 02:00"]
    assert len(set(found)) == 3


def test_single_times_join_the_pattern_and_others_can_be_left_out() -> None:
    day = date(2026, 3, 2)
    extra = datetime(2026, 3, 5, 14, 0, tzinfo=UTC)
    out = datetime(2026, 3, 2, 11, 0, tzinfo=UTC)
    found = offered_times(
        offer(
            "UTC",
            pattern=pattern(day, day, time(10), time(13)),
            times=(extra, extra),
            leave_out=(out,),
        ),
        NOW,
    )
    assert walls(found, "UTC") == ["Mon 02 10:00", "Mon 02 12:00", "Thu 05 14:00"]


def test_a_time_nobody_could_take_any_more_is_not_offered() -> None:
    soon, later = NOW + timedelta(minutes=90), NOW + timedelta(hours=3)
    assert offered_times(offer("UTC", times=(soon, later), notice_minutes=120), NOW) == [later]


@pytest.mark.parametrize(
    ("made", "code"),
    [
        (offer("Mars/Olympus", times=(NOW + timedelta(days=1),)), "invalid-timezone"),
        (offer("UTC", minutes=10, times=(NOW + timedelta(days=1),)), "invalid-slot_minutes"),
        (offer("UTC", times=(NOW + timedelta(days=200),)), "too-far-ahead"),
        (offer("UTC", times=(datetime(2026, 3, 9, 10),)), "invalid-time"),
        (offer("UTC", pattern=pattern(date(2026, 3, 9), date(2026, 3, 8), time(9), time(12))),
         "invalid-days"),
        (offer("UTC", pattern=pattern(date(2026, 3, 9), date(2026, 3, 9), time(12), time(9))),
         "invalid-hours"),
        (offer("UTC", minutes=15, pattern=pattern(date(2026, 3, 2), date(2026, 3, 31), time(0),
         time(23))), "too-many-times"),
    ],
)  # fmt: skip
def test_an_offer_that_makes_no_sense_is_refused(made: Offer, code: str) -> None:
    with pytest.raises(Invalid) as refused:
        offered_times(made, NOW)
    assert refused.value.code == code


# Calendar files


def interview(**extra: object) -> Interview:
    starts = datetime(2026, 12, 28, 4, 30, tzinfo=UTC)
    values: dict[str, object] = {
        "id": uuid7(),
        "starts_at": starts,
        "expires_at": starts + timedelta(minutes=45),
        "duration_minutes": 45,
        "calendar_sequence": 3,
        "booked_at": NOW,
        "booking_page_id": uuid7(),
        **extra,
    }
    return Interview(**values)


def unfolded(text: str) -> list[str]:
    assert text.endswith("\r\n") and "\n" not in text.replace("\r\n", "")
    assert all(len(line.encode("utf-8")) <= 75 for line in text.split("\r\n"))
    return text.replace("\r\n ", "").split("\r\n")


def test_the_calendar_file_says_when_in_utc_and_keeps_its_id() -> None:
    row = interview()
    event = for_candidate(
        row, company="Acme; Söhne, Ltd", job="Backend Engineer", portal="https://c.example"
    )
    lines = unfolded(
        calendar_file(
            event, "REQUEST", now=NOW, organizer='"Acme" <hr@acme.test>', attendee=("Asha", "a@b.c")
        )
    )
    assert f"UID:interview-{row.id}@hirevion" in lines and "SEQUENCE:3" in lines
    assert "DTSTART:20261228T043000Z" in lines and "DTEND:20261228T051500Z" in lines
    assert "METHOD:REQUEST" in lines and "STATUS:CONFIRMED" in lines and "TRANSP:OPAQUE" in lines
    assert "SUMMARY:Interview: Backend Engineer\\, Acme\\; Söhne\\, Ltd" in lines
    assert 'ORGANIZER;CN="Acme":mailto:hr@acme.test' in lines
    assert "TRIGGER:-PT30M" in lines
    gone = unfolded(calendar_file(event, "CANCEL", now=NOW, organizer="hr@acme.test"))
    assert f"UID:interview-{row.id}@hirevion" in gone
    assert "STATUS:CANCELLED" in gone and "BEGIN:VALARM" not in gone


def test_a_window_of_days_does_not_block_the_calendar() -> None:
    row = interview(
        booked_at=None,
        booking_page_id=None,
        expires_at=datetime(2026, 12, 30, 4, 30, tzinfo=UTC),
    )
    event = for_recruiter(row, candidate="Asha Rao", job="Backend Engineer", link="https://a.test")
    lines = unfolded(calendar_file(event, "PUBLISH", now=NOW, organizer="hr@acme.test"))
    assert "TRANSP:TRANSPARENT" in lines and "BEGIN:VALARM" not in lines
    assert any(line.startswith("SUMMARY:AI interview window: Asha Rao") for line in lines)


def test_the_links_open_the_same_event() -> None:
    event = for_recruiter(
        interview(), candidate="Asha & Co", job="C++ Engineer", link="https://a.test/jobs/1?tab=x"
    )
    links = add_links(event, work=True)
    google = parse_qs(urlsplit(links.google).query)
    assert google["text"] == ["AI interview: Asha & Co, C++ Engineer"]
    assert google["dates"] == ["20261228T043000Z/20261228T051500Z"]
    outlook = urlsplit(links.outlook)
    assert outlook.hostname == "outlook.office.com"
    assert parse_qs(outlook.query)["startdt"] == ["2026-12-28T04:30:00Z"]
    assert "https://a.test/jobs/1?tab=x" in parse_qs(outlook.query)["body"][0]


def test_a_chosen_time_is_written_with_its_day_and_zone() -> None:
    row = interview()
    assert format_time(row.starts_at, row.expires_at, "Asia/Kolkata", "en-IN") == (
        "Mon 28 Dec 2026, 10:00 AM to 10:45 AM IST"
    )
    assert format_time(row.starts_at, row.expires_at, "America/New_York", "en-US") == (
        "Sun Dec 27, 2026, 11:30 PM to Dec 28, 2026, 12:15 AM EST"
    )


def test_the_file_is_attached_beside_the_text_and_not_instead_of_it() -> None:
    event = for_candidate(interview(), company="Söhne", job="Engineer", portal="https://c.example")
    file = calendar_file(event, "REQUEST", now=NOW, organizer="hr@acme.test")
    mail = RenderedMail(subject="s", text="the text", html="<p>the text</p>", calendar=file)
    sent = compose(MailSettings(), "asha@example.test", mail).as_bytes(policy=_WIRE)
    message = message_from_bytes(sent, policy=default)
    [attached] = list(message.iter_attachments())
    assert attached.get_content_type() == "text/calendar"
    assert attached.get_filename() == "interview.ics"
    assert attached["content-type"].params["method"] == "REQUEST"
    assert attached.get_payload(decode=True) == file.encode("utf-8")
    body = message.get_body(("html",))
    assert body is not None and "the text" in body.get_content()
