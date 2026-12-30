"""When a notification's email goes out (Q115; ADR-0152): at once, after quiet hours, or with the
daily summary, by the reader's own clock."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from hirevion_core.notifications.events import device
from hirevion_core.notifications.kinds import KINDS
from hirevion_core.notifications.preferences import GATHER, Choice, Preferences, next_at

KOLKATA = "Asia/Kolkata"
NOON = datetime(2026, 12, 23, 6, 30, tzinfo=UTC)  # 12:00 in India
NIGHT = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)  # 23:30 in India


def test_an_email_waits_a_moment_for_what_happens_with_it() -> None:
    assert Preferences(KOLKATA).email_at("evaluation_ready", NOON) == NOON + GATHER


def test_quiet_hours_hold_it_until_the_morning_but_not_what_cannot_wait() -> None:
    likes = Preferences(KOLKATA)
    morning = datetime(2026, 12, 24, 2, 30, tzinfo=UTC)  # 08:00 in India
    assert likes.email_at("evaluation_ready", NIGHT) == morning
    assert likes.email_at("evaluation_ready", morning - timedelta(hours=2)) == morning
    assert likes.email_at("help_requested", NIGHT) == NIGHT
    assert Preferences(KOLKATA, quiet=None).email_at("evaluation_ready", NIGHT) == NIGHT + GATHER


def test_quiet_hours_within_one_day_and_over_midnight() -> None:
    lunch = Preferences(KOLKATA, quiet=(12 * 60, 13 * 60))
    assert lunch.is_quiet(NOON) and not lunch.is_quiet(NOON + timedelta(hours=1))
    night = Preferences(KOLKATA)
    assert night.is_quiet(NIGHT) and not night.is_quiet(NOON)


def test_a_daily_summary_comes_at_its_time_even_when_the_clocks_change() -> None:
    likes = Preferences(KOLKATA, choices={"resumes_screened": Choice(True, "daily")})
    assert likes.email_at("resumes_screened", NOON) == datetime(2026, 12, 24, 3, 30, tzinfo=UTC)
    # New York moves its clocks in the night to 8 March 2026: nine o'clock stays nine o'clock.
    before = datetime(2026, 3, 7, 15, 0, tzinfo=UTC)
    assert next_at(540, before, "America/New_York") == datetime(2026, 3, 8, 13, 0, tzinfo=UTC)


def test_off_is_off() -> None:
    likes = Preferences(KOLKATA, choices={"evaluation_ready": Choice(False, "off")})
    assert likes.email_at("evaluation_ready", NOON) is None
    assert not likes.choice("evaluation_ready").wanted


@pytest.mark.parametrize("kind", KINDS)
def test_by_default_everything_is_shown_in_the_app(kind: str) -> None:
    assert Preferences(KOLKATA).choice(kind) == Choice(True, KINDS[kind].email)


def test_an_updated_browser_is_the_same_device() -> None:
    chrome = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    assert device(chrome + "Chrome/142.0.0.0 Safari/537.36") == ("Chrome", "Windows")
    assert device(chrome + "Chrome/143.0.0.0 Safari/537.36") == ("Chrome", "Windows")
    assert device(chrome + "Chrome/143.0.0.0 Safari/537.36 Edg/143.0") == ("Edge", "Windows")
    assert device(None) == ("", "")
