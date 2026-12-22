"""`hv mail-test`: one email through the configured SMTP server, to check real delivery."""

from __future__ import annotations

from pathlib import Path

import aiosmtplib
import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from hirevion_core.mail.render import RenderedMail
from hirevion_core.mail.settings import MailSettings
from hirevion_devcli import cli
from hirevion_devcli.cli import app
from hirevion_devcli.mail_check import describe_smtp, send_test_mail

runner = CliRunner()


def said(output: str) -> str:
    """The command's words, without the console's line wrapping."""
    return " ".join(output.split())


GMAIL = MailSettings(
    smtp_host="smtp.gmail.com",
    smtp_port=587,
    smtp_username="recruiting.team@example.test",
    smtp_password=SecretStr("an app password"),
    smtp_starttls=True,
    mail_from="Hirevion <recruiting.team@example.test>",
)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[tuple[str, RenderedMail]] = []

    async def send(self, to: str, mail: RenderedMail) -> None:
        self.sent.append((to, mail))


async def test_the_test_email_says_where_it_came_from() -> None:
    sender = Recorder()
    await send_test_mail("asha.rao@example.test", GMAIL, sender)
    [(to, mail)] = sender.sent
    assert to == "asha.rao@example.test"
    assert "Hirevion" in mail.subject
    assert "smtp.gmail.com:587" in mail.text
    assert "smtp.gmail.com:587" in mail.html


def test_the_server_is_described_without_its_password() -> None:
    said = describe_smtp(GMAIL)
    assert said == (
        "smtp.gmail.com:587 with STARTTLS, signed in as recruiting.team@example.test, "
        "from Hirevion <recruiting.team@example.test>"
    )
    assert "an app password" not in said
    own = MailSettings(smtp_host="127.0.0.1", smtp_port=1025)
    assert describe_smtp(own) == (
        "127.0.0.1:1025 without TLS, not signed in, from Hirevion <no-reply@hirevion.localhost>"
    )


def mail_repo(root: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    (root / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (root / ".env.example").write_text("HV_SMTP_HOST=\n", encoding="utf-8")
    (root / ".env").write_text("HV_SMTP_HOST=smtp.gmail.com\n", encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.setattr(cli, "load_mail_settings", lambda: GMAIL)
    sent: list[str] = []

    async def send(to: str, settings: MailSettings) -> None:
        sent.append(to)

    monkeypatch.setattr(cli, "send_test_mail", send)
    return sent


def test_mail_test_sends_one_email(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = mail_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["mail-test", "asha.rao@example.test"])
    assert result.exit_code == 0, result.output
    assert sent == ["asha.rao@example.test"]
    assert "Sent a test email to asha.rao@example.test" in said(result.output)
    assert "smtp.gmail.com:587" in said(result.output)
    assert "an app password" not in said(result.output)


def test_mail_test_refuses_something_that_isnt_an_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = mail_repo(tmp_path, monkeypatch)
    result = runner.invoke(app, ["mail-test", "asha"])
    assert result.exit_code == 2
    assert sent == []


def test_mail_test_explains_a_refused_sign_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail_repo(tmp_path, monkeypatch)

    async def refused(to: str, settings: MailSettings) -> None:
        raise aiosmtplib.SMTPAuthenticationError(535, "Username and Password not accepted")

    monkeypatch.setattr(cli, "send_test_mail", refused)
    result = runner.invoke(app, ["mail-test", "asha.rao@example.test"])
    assert result.exit_code == 1
    assert "refused the sign-in" in said(result.output)
    assert "app password" in said(result.output)


def test_mail_test_explains_an_unreachable_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail_repo(tmp_path, monkeypatch)

    async def unreachable(to: str, settings: MailSettings) -> None:
        raise aiosmtplib.SMTPConnectError("Error connecting to smtp.gmail.com on port 587")

    monkeypatch.setattr(cli, "send_test_mail", unreachable)
    result = runner.invoke(app, ["mail-test", "asha.rao@example.test"])
    assert result.exit_code == 1
    assert "Couldn't send" in said(result.output)
    assert "port 587" in said(result.output)
