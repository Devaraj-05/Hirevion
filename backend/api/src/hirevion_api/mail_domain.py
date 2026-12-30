"""Whether the domain emails come from is protected (Q114; ADR-0154).

The domain is the installation's, the same for every organisation, and what is read about it is
public DNS. The report is kept for an hour (`DomainChecker`); an administrator can ask again."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import Query, Request
from pydantic import BaseModel, Field

from hirevion_api.authz import Principal, requires
from hirevion_api.routing import api_router
from hirevion_core.mail.domain_check import DomainChecker

router = api_router(tags=["mail"])

DomainPart = Literal["from", "spf", "dkim", "dmarc", "alignment", "mx", "reverse_dns"]
DomainStatus = Literal["good", "warning", "problem", "unknown"]


class DomainRecordView(BaseModel):
    name: str
    type: str
    value: str = Field(description='"…" stands for what only the mail provider knows.')


class DomainFindingView(BaseModel):
    part: DomainPart
    status: DomainStatus
    code: str
    says: str = Field(description="What was found, what it means and what to do, in plain words.")
    found: list[str] = Field(description="The records as they are now.")
    add: list[DomainRecordView] = Field(description="The records to add, or to change to.")


class DomainCheckView(BaseModel):
    domain: str = Field(description="The one emails come from.")
    return_path: str | None = Field(
        description="The one failed emails go back to; null when the provider uses its own."
    )
    provider: str | None = Field(description="Null: a mail server that isn't one we know.")
    development: bool = Field(description="A made-up domain: there is nothing to check.")
    protected: bool | None = Field(
        description="SPF, DKIM and DMARC are there and match the domain. Null: not known."
    )
    findings: list[DomainFindingView]
    checked_at: datetime | None


class DomainProtection(BaseModel):
    protected: bool | None
    domain: str


def _checker(request: Request) -> DomainChecker:
    checker: DomainChecker = request.app.state.mail_domain
    return checker


@router.get("/mail/domain-check")
async def check_mail_domain(
    request: Request,
    _: Annotated[Principal, requires("admin.organization.manage")],
    fresh: Annotated[bool, Query(description="Look again now.")] = False,
) -> DomainCheckView:
    checker = _checker(request)
    report = await checker.report(fresh=fresh)
    return DomainCheckView(
        domain=report.from_domain,
        return_path=report.return_path,
        provider=report.provider,
        development=report.development,
        protected=report.protected,
        findings=[
            DomainFindingView(
                part=one.part,
                status=one.status,
                code=one.code,
                says=one.says,
                found=list(one.found),
                add=[DomainRecordView(name=r.name, type=r.type, value=r.value) for r in one.add],
            )
            for one in report.findings
        ],
        checked_at=checker.checked_at,
    )


@router.get("/mail/domain-check/summary")
async def get_mail_domain_protection(
    request: Request, _: Annotated[Principal, requires("candidates.manage")]
) -> DomainProtection:
    """For whoever is about to email many candidates."""
    report = await _checker(request).report()
    return DomainProtection(protected=report.protected, domain=report.from_domain)
