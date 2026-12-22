"""Rendering an email: a subject, a plain-text part and an HTML part, per language."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from hirevion_core.locales import DEFAULT_LOCALE as SHIPPED_DEFAULT
from hirevion_core.locales import LOCALES as SHIPPED_LOCALES

MailTemplate = Literal[
    "reset_password",
    "password_changed",
    "verify_email",
    "email_change_requested",
    "invitation",
    "interview_invitation",
    "interview_reminder",
    "interview_rescheduled",
    "interview_cancelled",
    "candidate_code",
    "candidate_request_received",
    "help_requested",
]
MAIL_TEMPLATES: tuple[MailTemplate, ...] = (
    "reset_password",
    "password_changed",
    "verify_email",
    "email_change_requested",
    "invitation",
    "interview_invitation",
    "interview_reminder",
    "interview_rescheduled",
    "interview_cancelled",
    "candidate_code",
    "candidate_request_received",
    "help_requested",
)

LOCALES = SHIPPED_LOCALES
DEFAULT_LOCALE = SHIPPED_DEFAULT


@dataclass(frozen=True, slots=True)
class RenderedMail:
    subject: str
    text: str
    html: str


_environment = Environment(
    loader=PackageLoader("hirevion_core.mail", "templates"),
    # Only the HTML part is escaped; the text part shows what the user typed as it is.
    autoescape=select_autoescape(enabled_extensions=("html.j2",), default=False),
    # A missing value is an error, never a silently blank link.
    undefined=StrictUndefined,
)


# The product's own look, for mail queued before branding (D5-4b) or with none set.
DEFAULT_MAIL_BRAND: Mapping[str, str] = {"name": "Hirevion", "accent": "#4f46e5", "logo_url": ""}


def render(
    template: MailTemplate,
    locale: str,
    context: Mapping[str, str],
    brand: Mapping[str, str] | None = None,
) -> RenderedMail:
    """`brand` is the organisation's name, accent and absolute logo URL (ADR-0060); the HTML part
    shows them, and the button colour is the accent."""
    language = locale if locale in LOCALES else DEFAULT_LOCALE
    look = {**DEFAULT_MAIL_BRAND, **(brand or {})}
    subject = _environment.get_template(f"{language}/{template}.subject.txt.j2").render(context)
    subject = " ".join(subject.split())
    text = _environment.get_template(f"{language}/{template}.txt.j2").render(context)
    html = _environment.get_template(f"{language}/{template}.html.j2").render(
        {**context, "lang": language, "title": subject, "brand": look}
    )
    return RenderedMail(subject=subject, text=text, html=html)
