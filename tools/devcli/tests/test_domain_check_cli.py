"""`hv domain-check`: what is said, and what a script can go by. DNS is made up."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_core.mail.domain_check import RecordType
from hirevion_core.mail.settings import MailSettings
from hirevion_devcli import cli, domain_check
from hirevion_devcli.cli import app

runner = CliRunner()
GOOGLE = MailSettings(smtp_host="smtp-relay.gmail.com", mail_from="Acme <jobs@acme.in>")


class Nothing:
    async def lookup(self, name: str, kind: RecordType) -> list[str]:
        return []


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("HV_SMTP_HOST=\n", encoding="utf-8")
    (tmp_path / ".env").write_text("HV_SMTP_HOST=\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(domain_check, "SystemDns", Nothing)


def test_an_unprotected_domain_gets_the_records_to_add(
    repo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "load_mail_settings", lambda: GOOGLE)
    result = runner.invoke(app, ["domain-check"])
    said = " ".join(result.output.split())
    assert result.exit_code == 1
    assert "acme.in, sent through Google Workspace" in said
    assert "Add: acme.in TXT v=spf1 include:_spf.google.com ~all" in said
    assert "The domain isn't protected yet" in said


def test_another_domain_and_a_selector_as_json(repo: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_mail_settings", MailSettings)
    result = runner.invoke(
        app, ["domain-check", "globex.in", "--selector", "k1", "--selector", "k2", "--json"]
    )
    report = json.loads(result.output)
    assert (result.exit_code, report["from_domain"], report["protected"]) == (1, "globex.in", False)
    [dkim] = [one for one in report["findings"] if one["part"] == "dkim"]
    assert "k1._domainkey.globex.in or k2._domainkey.globex.in" in dkim["says"]


def test_a_development_address_has_nothing_to_check(
    repo: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "load_mail_settings", MailSettings)
    result = runner.invoke(app, ["domain-check"])
    assert result.exit_code == 0
    assert "a development address" in " ".join(result.output.split())
