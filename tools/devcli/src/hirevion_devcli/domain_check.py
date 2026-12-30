"""`hv domain-check`: is the domain emails come from protected (ADR-0154)? What receiving servers
find in DNS, in plain words, with the records to add. It sends nothing."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import asdict

from rich.console import Console
from rich.markup import escape

from hirevion_core.mail.domain_check import Dns, DomainReport, SystemDns, check_domain
from hirevion_core.mail.settings import MailSettings

_PARTS = {
    "from": "Address",
    "spf": "SPF",
    "dkim": "DKIM",
    "dmarc": "DMARC",
    "alignment": "Match",
    "mx": "MX",
    "reverse_dns": "Reverse DNS",
}
_STATUS = {
    "good": "[green]good[/green]",
    "warning": "[yellow]could be better[/yellow]",
    "problem": "[red]problem[/red]",
    "unknown": "[yellow]not known[/yellow]",
}


def run_domain_check(
    console: Console,
    settings: MailSettings,
    *,
    domain: str | None = None,
    selectors: Sequence[str] = (),
    as_json: bool = False,
    dns: Dns | None = None,
) -> int:
    """The command's exit code: 0 when the domain is protected or is a development one."""
    report = asyncio.run(
        check_domain(settings, dns or SystemDns(), domain=domain, selectors=selectors)
    )
    if as_json:
        console.print_json(json.dumps({**asdict(report), "protected": report.protected}))
    else:
        _print(console, report)
    return 0 if report.development or report.protected else 1


def _print(console: Console, report: DomainReport) -> None:
    if report.development:
        console.print(
            f"Emails come from {escape(report.from_domain)}, a development address: there is "
            "nothing to check. Give a domain (hv domain-check example.com), or set HV_MAIL_FROM "
            "and HV_SMTP_HOST."
        )
        return
    through = f", sent through {report.provider}" if report.provider else ""
    console.print(f"[bold]{escape(report.from_domain)}[/bold]{escape(through)}\n")
    for finding in report.findings:
        console.print(f"[bold]{_PARTS[finding.part]}[/bold]: {_STATUS[finding.status]}")
        console.print(f"  {escape(finding.says)}")
        for record in finding.found:
            console.print(f"  Now: {escape(record)}", soft_wrap=True)
        for add in finding.add:
            console.print(
                f"  Add: {escape(add.name)}  {add.type}  {escape(add.value)}", soft_wrap=True
            )
        console.print()
    console.print(
        {
            True: "The domain is protected.",
            False: "The domain isn't protected yet: see docs/runbooks/sending-domain.md.",
            None: "Not everything could be checked: see above.",
        }[report.protected]
    )
