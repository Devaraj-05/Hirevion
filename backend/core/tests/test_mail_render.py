"""Email templates (SP-02 spec, "Email")."""

import pytest
from jinja2 import UndefinedError

from hirevion_core.mail.render import MAIL_TEMPLATES, render

LINK = "https://app.hirevion.localhost/reset-password/abc123"
FORGOT = "https://app.hirevion.localhost/forgot-password"
CONTEXTS: dict[str, dict[str, str]] = {
    "reset_password": {"name": "Ravi", "link": LINK, "minutes": "30"},
    "password_changed": {"name": "Ravi", "forgot_link": FORGOT},
    "verify_email": {
        "name": "Ravi",
        "link": "https://app.hirevion.localhost/verify-email/abc",
        "hours": "24",
    },
    "email_change_requested": {"name": "Ravi", "new_email": "new@x.test", "forgot_link": FORGOT},
    "invitation": {
        "name": "Ravi",
        "inviter": "Olivia Admin",
        "organization": "Acme Talent",
        "link": "https://app.hirevion.localhost/set-password/abc",
        "hours": "72",
    },
    "candidate_message": {
        "subject": "About your application",
        "body": "Hello Asha,\n\nThank you.",
        "organization": "Acme Talent",
        "support_email": "help@acme.example.test",
        "stop_link": "https://candidate.hirevion.localhost/emails/x",
        "link": "https://candidate.hirevion.localhost/emails/x",
        "name": "Asha",
    },
}
INTERVIEW = {
    "name": "Asha",
    "email": "asha@example.test",
    "organization": "Acme Talent",
    "job": "Backend Engineer",
    "duration": "45",
    "window": "12 Oct 2026, 10:00 AM to 13 Oct 2026, 11:59 PM IST",
    "download_link": "https://candidate.hirevion.localhost/download",
    "requirements": "Windows 10 22H2 or Windows 11\nA webcam and a microphone",
    "recorded": "your screen, camera and microphone",
    "notices_link": "https://candidate.hirevion.localhost/notices",
    "support_email": "help@acme.example.test",
    "requests_link": "https://candidate.hirevion.localhost/requests",
    "account_action": "set_password",
    "account_link": "https://candidate.hirevion.localhost/invitation/abc",
    "link_hours": "168",
    "reminder": "opens",
    "reason": "",
}
CONTEXTS.update(
    {
        "interview_invitation": {**INTERVIEW, "link": INTERVIEW["account_link"]},
        "interview_reminder": {**INTERVIEW, "link": INTERVIEW["account_link"]},
        "interview_rescheduled": {**INTERVIEW, "link": INTERVIEW["account_link"]},
        "interview_cancelled": {**INTERVIEW, "forgot_link": INTERVIEW["support_email"]},
        "candidate_code": {"name": "Asha", "code": "042137", "minutes": "10", "link": "042137"},
        "careers_confirm": {
            "name": "Asha",
            "organization": "Acme Talent",
            "job": "Backend Engineer",
            "link": "https://candidate.hirevion.localhost/careers/confirm/abc",
            "hours": "48",
        },
        "careers_received": {
            "name": "Asha",
            "organization": "Acme Talent",
            "job": "Backend Engineer",
            "repeated": "",
            "new": "yes",
            "link": "https://candidate.hirevion.localhost/invitation/abc",
        },
        "candidate_request_received": {
            "name": "Asha",
            "organization": "Acme Talent",
            "kind": "Reschedule an interview",
            "reference": "RQ-1A2B3C4D",
            "requests_link": INTERVIEW["requests_link"],
            "support_email": INTERVIEW["support_email"],
            "link": INTERVIEW["requests_link"],
        },
        "interview_booking": {
            **INTERVIEW,
            "change": "booked",
            "when": "booked",
            "times_link": "https://candidate.hirevion.localhost/interviews/1/times",
            "google_link": "https://calendar.google.com/calendar/render?action=TEMPLATE",
            "outlook_link": "https://outlook.live.com/calendar/0/deeplink/compose",
            "link": "https://candidate.hirevion.localhost/interviews/1/times",
        },
        "no_time_suits": {
            "name": "Asha",
            "job": "Backend Engineer",
            "interview": "IV-0042",
            "note": "Any evening",
            "link": "https://app.hirevion.localhost/jobs/1?tab=interviews",
        },
        "help_requested": {
            "name": "Asha",
            "job": "Backend Engineer",
            "interview": "IV-0042",
            "reason": "sound",
            "when": "during",
            "link": "https://app.hirevion.localhost/interviews?help=def",
        },
        "notifications": {
            "name": "Ravi",
            "count": "2",
            "first": "Asha Rao asked for help: Backend Engineer",
            "lines": "https://app.hirevion.localhost/interviews?help=1\tAsha Rao asked for help: "
            "Backend Engineer\nhttps://app.hirevion.localhost/requests\t<b>R&D</b> asks for help",
            "more": "3",
            "all_link": "https://app.hirevion.localhost/notifications",
            "settings_link": "https://app.hirevion.localhost/notifications/settings",
            "link": "https://app.hirevion.localhost/requests",
        },
        "webhook_stopped": {
            "name": "Payroll",
            "host": "hooks.acme.example",
            "because": "failing",
            "link": "https://app.hirevion.localhost/settings/webhooks",
        },
        "ai_budget": {
            "name": "Anita Rao",
            "percent": "80",
            "spent": "40.12",
            "budget": "50.00",
            "month": "December 2026",
            "link": "https://app.hirevion.localhost/settings/usage",
        },
    }
)


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
@pytest.mark.parametrize("template", MAIL_TEMPLATES)
def test_every_template_renders_in_both_languages(template: str, locale: str) -> None:
    context = CONTEXTS[template]
    mail = render(template, locale, context)  # type: ignore[arg-type]
    assert mail.subject and "\n" not in mail.subject
    link = context.get("link", context.get("forgot_link"))
    assert link in mail.text and link in mail.html
    assert context["name"] in mail.text


def test_the_html_part_escapes_what_users_typed() -> None:
    context = {**CONTEXTS["reset_password"], "name": "<script>alert(1)</script>"}
    mail = render("reset_password", "en-IN", context)
    assert "<script>" not in mail.html and "&lt;script&gt;" in mail.html
    assert "<script>alert(1)</script>" in mail.text


def test_a_missing_value_is_an_error_not_a_blank() -> None:
    with pytest.raises(UndefinedError):
        render("reset_password", "en-IN", {"name": "Ravi"})


def test_an_unknown_language_falls_back_to_en_in() -> None:
    context = CONTEXTS["reset_password"]
    assert render("reset_password", "fr-FR", context) == render("reset_password", "en-IN", context)


def test_the_expiry_is_stated() -> None:
    assert "30 minutes" in render("reset_password", "en-US", CONTEXTS["reset_password"]).text


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
def test_an_invitation_says_who_invited_them_and_where(locale: str) -> None:
    mail = render("invitation", locale, CONTEXTS["invitation"])
    assert "Acme Talent" in mail.subject
    for part in (mail.text, mail.html):
        assert "Olivia Admin" in part and "Acme Talent" in part and "72 hours" in part


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
def test_an_interview_invitation_holds_all_eight_contents(locale: str) -> None:
    """PRD §25: company, job, duration, window, desktop instructions, system requirements, the
    privacy and recording notice, and support."""
    mail = render("interview_invitation", locale, INTERVIEW)
    for part in (mail.text, mail.html):
        assert "Acme Talent" in part
        assert "Backend Engineer" in part
        assert "45 minutes" in part
        assert "13 Oct 2026" in part
        assert "candidate.hirevion.localhost/download" in part
        assert "A webcam and a microphone" in part
        assert "your screen, camera and microphone" in part
        assert "candidate.hirevion.localhost/notices" in part
        assert "help@acme.example.test" in part
        assert "candidate.hirevion.localhost/invitation/abc" in part


def test_an_active_account_is_told_to_sign_in_rather_than_set_a_password() -> None:
    context = {**INTERVIEW, "account_action": "sign_in"}
    text = render("interview_invitation", "en-IN", context).text
    assert "Choose your password" not in text
    assert "Sign in with your email address (asha@example.test) and your password" in text


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
def test_the_invitation_gives_the_username_and_a_link_that_works_once(locale: str) -> None:
    """No email carries a password (ADR-0123): the candidate chooses it behind the link."""
    mail = render("interview_invitation", locale, INTERVIEW)
    text = " ".join(mail.text.split())
    assert "Your username is this email address: asha@example.test" in text
    assert "Choose your password here: https://candidate.hirevion.localhost/invitation/abc" in text
    assert "works once, for 7 days" in text
    assert "Download the Hirevion AI Interview app for Windows" in text
    assert "sign in with your email address (asha@example.test) and your password" in text
    assert ">Choose your password</a>" in mail.html and "asha@example.test" in mail.html
    short = render("interview_invitation", locale, {**INTERVIEW, "link_hours": "36"}).text
    assert "works once, for 36 hours" in short


def test_the_reminder_says_whether_the_window_opens_or_closes() -> None:
    assert "opens soon" in render("interview_reminder", "en-US", INTERVIEW).subject
    closes = {**INTERVIEW, "reminder": "closes"}
    assert "closes soon" in render("interview_reminder", "en-US", closes).subject


@pytest.mark.parametrize("locale", ["en-IN", "en-US"])
def test_an_email_says_what_is_left_to_do_about_the_time(locale: str) -> None:
    """ADR-0122: choose a time, with the password first for who has none; or the chosen one."""
    choosing = {
        **CONTEXTS["interview_booking"],
        "when": "choose",
        "choose_by": "27 Dec 2026, 5:00 PM IST",
        "google_link": "",
        "outlook_link": "",
    }
    link = str(choosing["times_link"])
    first = render("interview_invitation", locale, choosing)
    known = render("interview_invitation", locale, {**choosing, "account_action": "sign_in"})
    for mail, there in ((first, False), (known, True)):
        for part in (mail.text, mail.html):
            assert "27 Dec 2026, 5:00 PM IST" in part and "within this window" not in part
            assert (link in part) == there and "calendar" not in part.lower()
    reminder = render("interview_reminder", locale, choosing)
    assert "Choose a time" in reminder.subject
    news = render("interview_reminder", locale, {**choosing, "reminder": "new_times"})
    assert "New times" in news.subject and "has added new times" in news.text
    booked = render("interview_booking", locale, CONTEXTS["interview_booking"])
    assert "confirmed" in booked.subject and "Google" in booked.text and "Outlook" in booked.html
    given_up = {**CONTEXTS["interview_booking"], "change": "cancelled"}
    gone = render("interview_booking", locale, given_up)
    assert "gave up" in gone.subject and link in gone.text


def test_a_window_across_a_clock_change_names_both_zones() -> None:
    from datetime import UTC, datetime

    from hirevion_core.interviews.invitations import format_window

    text = format_window(
        datetime(2026, 10, 30, 17, 0, tzinfo=UTC),
        datetime(2026, 11, 6, 7, 59, tzinfo=UTC),
        "America/Los_Angeles",
        "en-US",
    )
    assert text == "Oct 30, 2026, 10:00 AM PDT to Nov 5, 2026, 11:59 PM PST"
    india = format_window(
        datetime(2026, 10, 12, 4, 30, tzinfo=UTC),
        datetime(2026, 10, 13, 18, 29, tzinfo=UTC),
        "Asia/Kolkata",
        "en-IN",
    )
    assert india == "12 Oct 2026, 10:00 AM to 13 Oct 2026, 11:59 PM IST"
