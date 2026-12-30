"""Invitations and the other emails about an interview (PRD §25; SP-07a).

An invitation carries §25's eight contents: the company, the job, the duration, the window,
how to get and use the desktop app, the system requirements, the privacy and recording notice,
and support. Each email sent is an `invitations` row holding those contents, so the portal and
an audit can show exactly what the candidate was told.

An invitation holds a link that works once (ADR-0123): behind it the candidate chooses their own
password, for the username their email address is. No email carries a password. A candidate who
has chosen one is told to sign in with it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid
from hirevion_core.branding import brand
from hirevion_core.candidate_access.accounts import (
    chose_own_password,
    ensure_account,
    issue_candidate_token,
)
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_languages import pack_for
from hirevion_core.interviews.browser import allowed, browser_page
from hirevion_core.interviews.calendar import add_links, calendar_file, for_candidate
from hirevion_core.interviews.computer_requirements import (
    THIRD_EYE_REQUIREMENT,
    system_requirements,
)
from hirevion_core.interviews.language import may_choose
from hirevion_core.locales import resolve_locale
from hirevion_core.mail.render import MailTemplate
from hirevion_core.mail.sender import queue_mail
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import Candidate, Interview, Invitation, Job, Organization
from hirevion_core.texts.service import text_candidate
from hirevion_core.texts.wording import Purpose

Kind = Literal["invitation", "reminder", "reschedule", "cancellation", "booking"]
Reminder = Literal["opens", "closes", "new_times"]
Change = Literal["booked", "moved", "cancelled"]
_TEMPLATES: dict[Kind, MailTemplate] = {
    "invitation": "interview_invitation",
    "reminder": "interview_reminder",
    "reschedule": "interview_rescheduled",
    "cancellation": "interview_cancelled",
    "booking": "interview_booking",
}
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _clock(moment: datetime) -> str:
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def format_moment(moment: datetime, timezone: str, locale: str) -> str:
    """`12 Oct 2026, 10:00 AM` (en-IN) or `Oct 12, 2026, 10:00 AM` (en-US), in `timezone`."""
    local = moment.astimezone(ZoneInfo(timezone))
    month = _MONTHS[local.month - 1]
    day = (
        f"{month} {local.day}, {local.year}"
        if locale == "en-US"
        else (f"{local.day} {month} {local.year}")
    )
    return f"{day}, {_clock(local)}"


def format_time(starts_at: datetime, expires_at: datetime, timezone: str, locale: str) -> str:
    """A time somebody chose: `Mon 28 Dec 2026, 10:00 AM to 10:45 AM IST`."""
    zone = ZoneInfo(timezone)
    start, end = starts_at.astimezone(zone), expires_at.astimezone(zone)
    day = _DAYS[start.weekday()]
    name = end.tzname() or timezone
    if start.date() != end.date():
        return f"{day} {format_window(starts_at, expires_at, timezone, locale)}"
    return f"{day} {format_moment(starts_at, timezone, locale)} to {_clock(end)} {name}"


def format_window(starts_at: datetime, expires_at: datetime, timezone: str, locale: str) -> str:
    """The window in the interview's time zone, named by its abbreviation (IST, PDT, ...). A
    window across a daylight-saving change names each end's own zone."""
    zone = ZoneInfo(timezone)
    start_zone = starts_at.astimezone(zone).tzname() or timezone
    end_zone = expires_at.astimezone(zone).tzname() or timezone
    start = format_moment(starts_at, timezone, locale)
    end = format_moment(expires_at, timezone, locale)
    if start_zone != end_zone:
        return f"{start} {start_zone} to {end} {end_zone}"
    return f"{start} to {end} {start_zone}"


def format_window_end(interview: Interview) -> str:
    """When the window ends, with its time zone's name."""
    zone = interview.expires_at.astimezone(ZoneInfo(interview.timezone)).tzname()
    end = format_moment(interview.expires_at, interview.timezone, interview.locale)
    return f"{end} {zone or interview.timezone}"


def _said_in_text(
    interview: Interview, kind: Kind, reminder: Reminder, change: Change
) -> tuple[Purpose, str]:
    """Which text goes beside the email, and its "when": a few words, because approved texts hold
    no more than thirty characters in one place (ADR-0153)."""

    def day(moment: datetime) -> str:
        local = moment.astimezone(ZoneInfo(interview.timezone))
        month = _MONTHS[local.month - 1]
        date = f"{month} {local.day}" if interview.locale == "en-US" else f"{local.day} {month}"
        return f"{date}, {_clock(local)} {local.tzname() or ''}".rstrip()

    if kind == "invitation":
        return "invitation", ""
    if kind == "booking" and change != "cancelled":
        return "booking", day(interview.starts_at)
    if kind == "reminder" and reminder != "new_times":
        if interview.awaits_time:
            return "reminder", f"book by {day(interview.expires_at)}"
        if reminder == "closes":
            return "reminder", f"until {day(interview.expires_at)}"
        start = day(interview.starts_at)
        return "reminder", start if interview.booked_at is not None else f"from {start}"
    return "change", ""


def recorded(policy: dict[str, Any]) -> str:
    """What the interview records, in words: "your screen, camera and microphone"."""
    recording = policy.get("recording", {})
    parts = [
        label
        for key, label in (("screen", "screen"), ("camera", "camera"), ("audio", "microphone"))
        if recording.get(key, True)
    ]
    if policy.get("third_eye") in ("optional", "required"):
        parts.append("phone camera (if you pair one)")
    if not parts:
        return "the conversation's transcript"
    words = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"your {words}, and the conversation's transcript"


def requirements(policy: dict[str, Any]) -> list[str]:
    items = list(system_requirements())
    if policy.get("third_eye") in ("optional", "required"):
        items.append(
            THIRD_EYE_REQUIREMENT
            + (" (required)" if policy.get("third_eye") == "required" else " (optional)")
        )
    return items


def contents(
    interview: Interview,
    organization: Organization,
    job: Job,
    settings: IdentitySettings,
    company: str | None = None,
) -> dict[str, Any]:
    """PRD §25's eight contents, as stored on the invitation and rendered into the email.
    `company` is the name candidates see (ADR-0060), the organisation's own by default."""
    portal = settings.candidate_origin.rstrip("/")
    held_in = pack_for(interview.locale)
    written = format_time if interview.booked_at is not None else format_window
    return {
        "company": company or organization.name,
        "job": job.title,
        "duration_minutes": interview.duration_minutes,
        "language": {
            "code": held_in.code,
            "name": held_in.name,
            # In the language itself, for whoever reads that more easily; none for English.
            "note": held_in.phrases.invitation,
            "choice": may_choose(interview),
        },
        "window": {
            "starts_at": interview.starts_at.isoformat(),
            "expires_at": interview.expires_at.isoformat(),
            "timezone": interview.timezone,
            "text": written(
                interview.starts_at, interview.expires_at, interview.timezone, interview.locale
            ),
            # "choose": until the candidate has chosen a time, the window is the time left to.
            "kind": "choose"
            if interview.awaits_time
            else ("booked" if interview.booked_at is not None else "window"),
        },
        "desktop_instructions": {
            "download": f"{portal}/download",
            "steps": [
                "choose a password",
                "download",
                "install for yourself (no administrator rights)",
                "sign in",
            ],
        },
        # Only where the recruiter allows it (ADR-0164), for a candidate without Windows.
        "browser": {"link": browser_page(settings)} if allowed(interview.policy) else None,
        "system_requirements": requirements(interview.policy),
        "privacy_notice": {"recorded": recorded(interview.policy), "notices": f"{portal}/notices"},
        "support": {
            "email": organization.support_email or settings.support_email,
            "requests": f"{portal}/requests",
        },
    }


async def send(
    session: AsyncSession,
    interview: Interview,
    kind: Kind,
    *,
    settings: IdentitySettings,
    now: datetime,
    sent_by: UUID | None = None,
    reason: str | None = None,
    reminder: Reminder = "opens",
    change: Change = "booked",
) -> Invitation:
    """Emails the candidate about `interview` (through the outbox, so only if the transaction
    commits) and records what was sent. Creates the candidate's account on the first one.

    A calendar invitation goes with every email about an interview that has a time, a reminder
    too (ADR-0122); `change` is what the candidate did with their time, for a `booking`."""
    candidate = await session.get_one(Candidate, interview.candidate_id)
    job = await session.get_one(Job, interview.job_id)
    organization = await session.get_one(Organization, interview.organization_id)
    if not candidate.email:
        raise Invalid("no-email", "The candidate has no email address", field="candidate")
    # The email and the portal are in the languages the website has; the interview may be in one
    # more (ADR-0161), which the email then says.
    account = await ensure_account(session, candidate, locale=resolve_locale(interview.locale))
    if interview.candidate_account_id != account.id:
        interview.candidate_account_id = account.id
    portal = settings.candidate_origin.rstrip("/")
    hours = settings.candidate_link_hours
    # Those whose password was made for them (ADR-0091) choose their own at the next invitation.
    choose = account.status == "invited" or (
        kind == "invitation" and account.status == "active" and not chose_own_password(account)
    )
    if choose and kind != "cancellation":
        token = await issue_candidate_token(
            session,
            account,
            "set_password",
            ttl=timedelta(hours=hours),
            now=now,
            keep_earlier=True,
        )
        account_action, account_link = "set_password", f"{portal}/invitation/{token}"
    else:
        account_action, account_link = "sign_in", f"{portal}/forgot-password"
    details = contents(
        interview, organization, job, settings, (await brand(session, organization.id)).name
    )
    company = details["company"]
    event = for_candidate(
        interview,
        company=company,
        job=job.title,
        portal=portal,
        needs=details["system_requirements"],
    )
    gone = kind == "cancellation" or (kind == "booking" and change == "cancelled")
    # A reminder's is the same event with the same number: it changes nothing for those who have
    # it, and is there for those who didn't take the first.
    timed = not interview.awaits_time
    links = add_links(event) if timed and not gone else None
    mail = load_mail_settings()
    delivery_id = await queue_mail(
        session,
        candidate_id=candidate.id,
        settings=mail,
        calendar=calendar_file(
            event,
            "CANCEL" if gone else "REQUEST",
            now=now,
            organizer=mail.mail_from,
            attendee=(candidate.name, account.email),
        )
        if timed
        else None,
        organization_id=interview.organization_id,
        template=_TEMPLATES[kind],
        to=account.email,
        locale=resolve_locale(interview.locale),
        context={
            "name": candidate.name,
            "email": account.email,
            "organization": details["company"],
            "job": details["job"],
            "duration": str(details["duration_minutes"]),
            "language": details["language"]["name"],
            "language_code": details["language"]["code"],
            "language_note": details["language"]["note"],
            "language_choice": "yes" if details["language"]["choice"] else "",
            "window": details["window"]["text"],
            "when": details["window"]["kind"],
            "choose_by": format_window_end(interview),
            "times_link": f"{portal}/interviews/{interview.id}/times",
            "google_link": links.google if links else "",
            "outlook_link": links.outlook if links else "",
            "change": change,
            "download_link": details["desktop_instructions"]["download"],
            "browser_link": details["browser"]["link"] if details["browser"] else "",
            "requirements": "\n".join(details["system_requirements"]),
            "recorded": details["privacy_notice"]["recorded"],
            "notices_link": details["privacy_notice"]["notices"],
            "support_email": details["support"]["email"],
            "requests_link": details["support"]["requests"],
            "account_action": account_action,
            "account_link": account_link,
            "link_hours": str(hours),
            "reminder": reminder,
            "reason": reason or "",
        },
    )
    invitation = Invitation(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        kind=kind,
        sent_to=account.email,
        locale=resolve_locale(interview.locale),
        contents={
            **details,
            **({"reminder": reminder} if kind == "reminder" else {}),
            **({"change": change} if kind == "booking" else {}),
        },
        delivery_id=delivery_id,
        created_by=sent_by,
    )
    session.add(invitation)
    await session.flush()
    purpose, when = _said_in_text(interview, kind, reminder, change)
    await text_candidate(
        session,
        interview.organization_id,
        candidate.id,
        purpose,
        {"job": job.title, "when": when},
        locale=resolve_locale(interview.locale),
        timezone=interview.timezone,
        application_id=interview.application_id,
        interview_id=interview.id,
        useless_after=interview.expires_at,
        now=now,
    )
    return invitation
