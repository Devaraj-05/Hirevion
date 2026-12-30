"""The sending domain's check over HTTP (Q114; ADR-0154): administrators see all of it, whoever
emails candidates sees whether it is protected."""

from __future__ import annotations

import pytest
from fastapi import FastAPI

from hirevion_core.mail.domain_check import DomainChecker, RecordType
from hirevion_core.mail.settings import MailSettings

pytestmark = pytest.mark.db

ROOT = "/api/v1/mail/domain-check"


class Records:
    def __init__(self) -> None:
        self.asked = 0

    async def lookup(self, name: str, kind: RecordType) -> list[str]:
        self.asked += 1
        return ["v=spf1 include:_spf.google.com ~all"] if (name, kind) == ("acme.in", "TXT") else []


async def test_the_report_and_its_summary(
    api: FastAPI, signed_in, make_organization, make_user
) -> None:
    dns = Records()
    settings = MailSettings(smtp_host="smtp-relay.gmail.com", mail_from="Acme <jobs@acme.in>")
    api.state.mail_domain = DomainChecker(settings, dns)
    org = await make_organization("Acme")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))

    report = (await admin.get(ROOT)).json()
    assert (report["domain"], report["provider"], report["protected"]) == (
        "acme.in",
        "Google Workspace",
        False,
    )
    dmarc = next(one for one in report["findings"] if one["part"] == "dmarc")
    assert dmarc["status"] == "problem"
    assert dmarc["add"] == [
        {
            "name": "_dmarc.acme.in",
            "type": "TXT",
            "value": "v=DMARC1; p=none; rua=mailto:dmarc@acme.in",
        }
    ]
    asked = dns.asked
    summary = await recruiter.get(f"{ROOT}/summary")
    assert summary.json() == {"protected": False, "domain": "acme.in"}
    assert dns.asked == asked
    assert (await recruiter.get(ROOT)).status_code == 403
    assert (await admin.get(ROOT, params={"fresh": True})).status_code == 200
    assert dns.asked > asked


async def test_a_development_address_is_not_checked(
    api: FastAPI, signed_in, make_organization, make_user
) -> None:
    api.state.mail_domain = DomainChecker(MailSettings(), Records())
    org = await make_organization("Acme")
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    report = (await admin.get(ROOT)).json()
    assert (report["development"], report["protected"], report["findings"]) == (True, None, [])
