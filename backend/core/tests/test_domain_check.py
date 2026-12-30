"""Whether the sending domain is protected (Q114; ADR-0154), against made-up DNS records."""

from __future__ import annotations

import base64

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from hirevion_core.mail.domain_check import (
    DnsFailed,
    DomainChecker,
    DomainReport,
    Finding,
    RecordType,
    check_domain,
    domain_of,
    provider_of,
)
from hirevion_core.mail.settings import MailSettings

SES = "email-smtp.ap-south-1.amazonaws.com"


def rsa_key(bits: int) -> str:
    key = rsa.generate_private_key(65537, bits).public_key()
    return base64.b64encode(
        key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    ).decode()


KEY = f"v=DKIM1; k=rsa; p={rsa_key(2048)}"
GOOD = {
    ("acme.in", "TXT"): ["site-verification=1", "v=spf1 include:_spf.google.com ~all"],
    ("_spf.google.com", "TXT"): ["v=spf1 ip4:192.0.2.0/24 ~all"],
    ("google._domainkey.acme.in", "TXT"): [KEY],
    ("_dmarc.acme.in", "TXT"): ["v=DMARC1; p=quarantine; rua=mailto:dmarc@acme.in"],
    ("acme.in", "MX"): ["1 smtp.google.com"],
}


class FakeDns:
    def __init__(self, *changes: dict[tuple[str, RecordType], list[str]]) -> None:
        self.records: dict[tuple[str, str], list[str]] = {}
        for change in changes:
            self.records.update(change)
        self.silent: set[str] = set()
        self.asked = 0

    async def lookup(self, name: str, kind: RecordType) -> list[str]:
        self.asked += 1
        if name in self.silent:
            raise DnsFailed(name)
        return self.records.get((name, kind), [])


def settings(**changes: object) -> MailSettings:
    return MailSettings.model_validate(
        {
            "smtp_host": "smtp-relay.gmail.com",
            "mail_from": "Acme Hiring <jobs@acme.in>",
            "mail_bounce_address": "",
            "mail_dkim_selectors": "",
            "mail_return_path_domain": "",
            **changes,
        }
    )


async def look(dns: FakeDns, **changes: object) -> DomainReport:
    return await check_domain(settings(**changes), dns)


def one(report: DomainReport, part: str) -> Finding:
    return next(finding for finding in report.findings if finding.part == part)


async def test_a_protected_domain() -> None:
    report = await look(FakeDns(GOOD))
    assert [(f.part, f.status) for f in report.findings] == [
        ("spf", "good"),
        ("dkim", "good"),
        ("dmarc", "good"),
        ("alignment", "good"),
        ("mx", "good"),
    ]
    assert report.protected is True
    assert (report.provider, report.return_path) == ("Google Workspace", "acme.in")


async def test_nothing_set_up_says_what_to_add() -> None:
    report = await look(FakeDns())
    assert report.protected is False
    [spf] = one(report, "spf").add
    assert (spf.name, spf.type, spf.value) == (
        "acme.in",
        "TXT",
        "v=spf1 include:_spf.google.com ~all",
    )
    [dmarc] = one(report, "dmarc").add
    assert (dmarc.name, dmarc.value) == (
        "_dmarc.acme.in",
        "v=DMARC1; p=none; rua=mailto:dmarc@acme.in",
    )
    assert one(report, "dkim").add[0].name == "google._domainkey.acme.in"
    assert one(report, "alignment").status == "problem"


@pytest.mark.parametrize(
    ("record", "code", "status"),
    [
        ("v=spf1 include:_spf.google.com +all", "spf_open", "problem"),
        ("v=spf1 include:_spf.google.com ?all", "spf_open", "warning"),
        ("v=spf1 include:_spf.google.com", "spf_open", "warning"),
        ("v=spf1 ip4:192.0.2.1 -all", "spf_not_provider", "problem"),
        ("v=spf1 include:_spf.google.com include:gone.example -all", "spf_broken", "problem"),
        ("v=spf1 include:_spf.google.com ipv4:192.0.2.1 -all", "spf_broken", "problem"),
        ("v=spf1 include:_spf.google.com a:x.in a:y.in a:z.in -all", "spf_empty", "warning"),
        ("v=spf1 redirect=_spf.google.com", "spf_not_provider", "problem"),
        ("V=SPF1 INCLUDE:_spf.google.com -ALL", "spf_good", "good"),
    ],
)
async def test_spf(record: str, code: str, status: str) -> None:
    found = one(await look(FakeDns(GOOD, {("acme.in", "TXT"): [record]})), "spf")
    assert (found.code, found.status) == (code, status)


async def test_a_missing_sender_is_put_before_the_end_of_the_record_there_is() -> None:
    dns = FakeDns(GOOD, {("acme.in", "TXT"): ["v=spf1 ip4:192.0.2.1 -all"]})
    [record] = one(await look(dns), "spf").add
    assert record.value == "v=spf1 ip4:192.0.2.1 include:_spf.google.com -all"


@pytest.mark.parametrize("record", ["v=spf1 -all", "v=spf1 ~all", "v=spf1 -ip4:192.0.2.1 -all"])
async def test_a_domain_that_says_it_never_sends_is_a_problem(record: str) -> None:
    dns = FakeDns(GOOD, {("acme.in", "TXT"): [record]})
    report = await check_domain(settings(smtp_host="mail.acme.in"), dns)
    found = next(one for one in report.findings if one.part == "spf")
    assert (found.code, found.status) == ("spf_nobody", "problem")


async def test_two_spf_records_count_as_none() -> None:
    dns = FakeDns(GOOD, {("acme.in", "TXT"): ["v=spf1 -all", "v=spf1 mx ~all"]})
    assert one(await look(dns), "spf").code == "spf_several"


async def test_ten_look_ups_are_allowed_and_eleven_are_not() -> None:
    def chain(length: int) -> FakeDns:
        """`_spf.google.com`, and a chain of includes behind another."""
        records: dict[tuple[str, RecordType], list[str]] = {
            ("acme.in", "TXT"): ["v=spf1 include:_spf.google.com include:s1.in ~all"]
        }
        for at in range(1, length):
            follows = f"include:s{at + 1}.in " if at + 1 < length else ""
            records[f"s{at}.in", "TXT"] = [f"v=spf1 {follows}ip4:192.0.2.{at} ~all"]
        return FakeDns(GOOD, records)

    fine = one(await look(chain(10)), "spf")
    assert (fine.code, "10 of 10" in fine.says) == ("spf_good", True)
    assert one(await look(chain(11)), "spf").code == "spf_too_many"
    # One that includes itself ends too.
    loop = FakeDns(
        GOOD,
        {
            ("acme.in", "TXT"): ["v=spf1 include:loop.in ~all"],
            ("loop.in", "TXT"): ["v=spf1 include:loop.in ~all"],
        },
    )
    assert one(await look(loop), "spf").code == "spf_too_many"
    assert loop.asked < 40


@pytest.mark.parametrize(
    ("record", "code", "status"),
    [
        (f"v=DKIM1; p={rsa_key(1024)}", "dkim_weak", "warning"),
        # 512 bits, as old mail servers made them (the library makes none that short).
        (
            "p=MFwwDQYJKoZIhvcNAQEBBQADSwAwSAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu"
            "KUpRKfFLfRYC9AIKjbJTWit+CqvjWYzvQwECAwEAAQ==",
            "dkim_short",
            "problem",
        ),
        ("v=DKIM1; p=", "dkim_revoked", "problem"),
        ("v=DKIM1; p=notakey", "dkim_broken", "problem"),
        (f"{KEY}; t=y", "dkim_testing", "warning"),
        (
            "v=DKIM1; k=ed25519; p="
            + base64.b64encode(
                ed25519.Ed25519PrivateKey.generate().public_key().public_bytes_raw()
            ).decode(),
            "dkim_ed25519",
            "warning",
        ),
    ],
)
async def test_dkim(record: str, code: str, status: str) -> None:
    dns = FakeDns(GOOD, {("google._domainkey.acme.in", "TXT"): [record]})
    found = one(await look(dns), "dkim")
    assert (found.code, found.status) == (code, status)


@pytest.mark.parametrize(
    ("record", "code", "status"),
    [
        ("v=DMARC1; p=reject; rua=mailto:a@acme.in", "dmarc_good", "good"),
        ("v=DMARC1; p=none; rua=mailto:a@acme.in", "dmarc_none", "warning"),
        ("v=DMARC1; p=reject", "dmarc_no_reports", "warning"),
        ("v=DMARC1; p=maybe", "dmarc_broken", "problem"),
    ],
)
async def test_dmarc(record: str, code: str, status: str) -> None:
    found = one(await look(FakeDns(GOOD, {("_dmarc.acme.in", "TXT"): [record]})), "dmarc")
    assert (found.code, found.status) == (code, status)


async def test_a_subdomain_takes_the_policy_from_above_it() -> None:
    record = ["v=DMARC1; p=reject; sp=none; rua=mailto:a@acme.co.in"]
    dns = FakeDns({("_dmarc.acme.co.in", "TXT"): record})
    report = await look(dns, mail_from="jobs@mail.acme.co.in")
    assert one(report, "dmarc").code == "dmarc_none"
    # And is told to put one there, not at "co.in".
    [add] = one(await look(FakeDns(), mail_from="jobs@mail.acme.co.in"), "dmarc").add
    assert add.name == "_dmarc.acme.co.in"


async def test_amazon_writes_its_own_return_path() -> None:
    dns = FakeDns(GOOD, {("abc123._domainkey.acme.in", "TXT"): [KEY]})
    # Its DKIM names are made up for each customer: without them nothing can be said.
    unknown = await look(dns, smtp_host=SES)
    assert one(unknown, "dkim").code == "dkim_selector"
    assert (unknown.protected, unknown.return_path) == (None, None)
    known = await look(dns, smtp_host=SES, mail_dkim_selectors="nothere, abc123")
    assert known.protected is True
    aligned = one(known, "alignment")
    assert aligned.code == "aligned_dkim"
    assert aligned.add[0].value == "10 feedback-smtp.ap-south-1.amazonses.com"
    # With a return domain of one's own, that one's SPF record is what counts.
    own = {"smtp_host": SES, "mail_dkim_selectors": "abc123"}
    missing = await look(dns, **own, mail_return_path_domain="mail.acme.in")
    assert one(missing, "spf").add[0].name == "mail.acme.in"
    dns.records["mail.acme.in", "TXT"] = ["v=spf1 include:amazonses.com ~all"]
    dns.records["amazonses.com", "TXT"] = ["v=spf1 ip4:192.0.2.0/24 -all"]
    both = await look(dns, **own, mail_return_path_domain="mail.acme.in")
    assert one(both, "alignment").code == "aligned"


async def test_spf_for_another_domain_does_not_count_for_the_one_in_from() -> None:
    dns = FakeDns(GOOD, {("bounces.in", "TXT"): GOOD["acme.in", "TXT"]})
    del dns.records["google._domainkey.acme.in", "TXT"]
    report = await look(dns, mail_bounce_address="b@bounces.in")
    assert one(report, "spf").status == "good"
    assert one(report, "alignment").code == "not_aligned"
    # Strict alignment asks for the very same name.
    strict = "v=DMARC1; p=reject; aspf=s; rua=mailto:a@acme.in"
    dns = FakeDns(
        GOOD,
        {
            ("_dmarc.acme.in", "TXT"): [strict],
            ("mail.acme.in", "TXT"): GOOD["acme.in", "TXT"],
        },
    )
    report = await look(dns, mail_bounce_address="b@mail.acme.in")
    assert one(report, "alignment").code == "aligned_dkim"


async def test_a_server_of_ones_own_needs_a_name_that_leads_back() -> None:
    own = {
        ("acme.in", "TXT"): ["v=spf1 mx ~all"],
        ("mx.acme.in", "A"): ["192.0.2.5"],
        ("acme.in", "MX"): ["10 mx.acme.in"],
        ("s._domainkey.acme.in", "TXT"): [KEY],
    }
    dns = FakeDns(GOOD, own, {("192.0.2.5", "PTR"): ["mx.acme.in"]})
    where = {"smtp_host": "mx.acme.in", "mail_dkim_selectors": "s"}
    report = await look(dns, **where)
    assert one(report, "reverse_dns").code == "reverse_good"
    assert report.protected is True
    dns.records["192.0.2.5", "PTR"] = ["customer-5.provider.example"]
    assert one(await look(dns, **where), "reverse_dns").code == "reverse_missing"


async def test_a_domain_that_takes_no_email() -> None:
    dns = FakeDns(GOOD, {("acme.in", "MX"): ["0 ."]})
    assert one(await look(dns), "mx").code == "mx_missing"


async def test_silence_is_not_an_answer() -> None:
    dns = FakeDns(GOOD)
    dns.silent = {"_dmarc.acme.in"}
    report = await look(dns)
    assert one(report, "dmarc").code == "dns_silent"
    assert report.protected is None


async def test_development_and_free_addresses() -> None:
    local = await look(FakeDns(), mail_from="no-reply@hirevion.localhost", smtp_host="127.0.0.1")
    assert (local.development, local.protected, local.findings) == (True, None, ())
    gmail = await look(FakeDns(), mail_from="someone@gmail.com", smtp_host="smtp.gmail.com")
    assert one(gmail, "from").status == "warning"
    elsewhere = await look(FakeDns(), mail_from="someone@gmail.com", smtp_host=SES)
    assert elsewhere.protected is False


async def test_the_report_is_kept_and_a_fresh_one_can_be_asked_for() -> None:
    dns = FakeDns(GOOD)
    checker = DomainChecker(settings(), dns)
    await checker.report()
    asked = dns.asked
    await checker.report()
    assert dns.asked == asked
    del dns.records["_dmarc.acme.in", "TXT"]
    assert (await checker.report(fresh=True)).protected is False


def test_names() -> None:
    assert domain_of("Büro <jobs@Bücher.example.>") == "xn--bcher-kva.example"
    assert domain_of("Acme.in") == "acme.in"
    found = [provider_of(host) for host in (SES, "smtp.sendgrid.net", "mx.acme.in")]
    assert [one.key if one else None for one in found] == ["ses", "sendgrid", None]
