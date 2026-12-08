"""`hv mail-test`: one plain email through the SMTP server in `.env`, so real delivery (a free
SMTP account such as Gmail's, with an app password) can be checked before candidates are
invited. Nothing here reads or prints the password."""

from __future__ import annotations

from html import escape

from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.sender import MailSender, SmtpSender
from hirevion_core.mail.settings import MailSettings


def describe_smtp(settings: MailSettings) -> str:
    """Where the email goes, in words: the server, TLS, the account and the sender."""
    tls = "with STARTTLS" if settings.smtp_starttls else "without TLS"
    account = (
        f"signed in as {settings.smtp_username}" if settings.smtp_username else "not signed in"
    )
    return f"{settings.smtp_host}:{settings.smtp_port} {tls}, {account}, from {settings.mail_from}"


async def send_test_mail(to: str, settings: MailSettings, sender: MailSender | None = None) -> None:
    server = describe_smtp(settings)
    text = (
        "This is a test email from Hirevion.\n\n"
        f"It was sent through {server}.\n"
        "If it reached you, interview invitations will too.\n"
    )
    html = (
        "<p>This is a test email from Hirevion.</p>"
        f"<p>It was sent through {escape(server)}.</p>"
        "<p>If it reached you, interview invitations will too.</p>"
    )
    mail = RenderedMail(subject="Hirevion test email", text=text, html=html)
    await (sender or SmtpSender(settings)).send(to, mail)
