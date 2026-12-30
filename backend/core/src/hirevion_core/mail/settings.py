"""SMTP settings (`HV_SMTP_*`, `HV_MAIL_*`): where email goes out, and how its bounces come back.
Locally they point at Mailpit."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file


class MailSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", hide_input_in_errors=True)

    smtp_host: str = "127.0.0.1"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_starttls: bool = False
    mail_from: str = "Hirevion <no-reply@hirevion.localhost>"
    # AES-256 (32 bytes, base64; generated): seals the links and codes in a queued email until
    # the consumer writes it (ADR-0123).
    mail_key: SecretStr = SecretStr("")
    # Where the web app (and, behind its gateway, the API) is reached: logo URLs in emails.
    web_origin: str = "https://app.hirevion.localhost"
    candidate_origin: str = "https://candidate.hirevion.localhost"
    # Kept connections (ADR-0121): how many at once, and how many emails go over one before it is
    # replaced (providers close a connection after a number of their own).
    smtp_connections: int = Field(default=4, ge=1, le=20)
    smtp_per_connection: int = Field(default=100, ge=1)
    # Where failed deliveries are returned to: a mailbox of its own, read over POP3 below.
    # Empty: the address emails are sent from.
    mail_bounce_address: str = ""
    # Checking the sending domain (ADR-0154), `hv domain-check`: the names its DKIM keys are kept
    # under, when the provider makes them up (Amazon SES), and the domain the provider puts in
    # Return-Path instead of the address above (SES: the custom MAIL FROM domain).
    mail_dkim_selectors: str = ""
    mail_return_path_domain: str = ""
    # Who reports deliveries and bounces to /api/v1/mail/events/<provider>.
    mail_events: Literal["none", "ses", "sendgrid"] = "none"
    # SendGrid's "signed event webhook": its public key (base64), not a secret.
    sendgrid_webhook_key: str = ""
    # Amazon SES: the SNS topic its reports come from, and the configuration set that sends them.
    ses_topic_arn: str = ""
    ses_configuration_set: str = ""
    # Bounce messages posted to /api/v1/mail/events/bounce-message are signed with this.
    mail_events_secret: SecretStr = SecretStr("")
    # The bounce mailbox: read and emptied every minute when a host is set.
    bounce_pop3_host: str = ""
    bounce_pop3_port: int = 995
    bounce_pop3_tls: bool = True
    bounce_pop3_username: str = ""
    bounce_pop3_password: SecretStr = SecretStr("")
    # The most emails recruiters may send to candidates in 24 hours, for each organisation.
    candidate_mail_per_day: int = Field(default=2000, ge=1)


def load_mail_settings() -> MailSettings:
    return MailSettings(_env_file=repo_env_file())  # type: ignore[call-arg]
