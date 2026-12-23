"""Oracle Recruiting Cloud, through the Oracle Fusion Cloud HCM REST API (ADR-0065, ADR-0129).

Documented in "REST API for Oracle Fusion Cloud HCM" (resources version 11.13.18.05,
https://docs.oracle.com/en/cloud/saas/human-resources/farws/):
- Base: `https://{host}/hcmRestApi/resources/11.13.18.05`.
- Auth: HTTP Basic with an integration user's name and password. 401 means it isn't accepted, 403
  that the user has no role or privilege for the resource.
- Collections: `{items, count, hasMore, limit, offset}`; paging with `limit` and `offset`;
  `onlyData=true` leaves out links.
- Job requisitions: `recruitingJobRequisitions`: `RequisitionId`, `Title`, `PhaseName`. Closed,
  filled or cancelled ones are closed; ones still being written or approved aren't jobs yet. (The
  `recruitingICE…` resources are the career site's own search, not the list of requisitions.)
- Job applications: `recruitingJobApplications?q=RequisitionId=`: `JobApplicationId`,
  `CandidatePersonId`, `CandidateName`, `StateName`, `DisqualifiedFlag`. They hold no email or
  phone.
- Candidates: `recruitingCandidates?finder=findByPersonId;personId=&expand=candidatePhones`:
  `FirstName`, `LastName`, `Email`, `candidatePhones[].PhoneNumber`. Oracle has no way to ask for
  several people at once, so they are read one by one.
Fusion tenants rename and extend these, so the resource and field names can be renamed in the
configuration. Results aren't written back: no write endpoint is certified yet.
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    PAGE,
    basic,
    digits,
    first_value,
    full_name,
    guard_pages,
    probed,
    query,
    required,
    text,
)
from hirevion_core.integrations.adapters.http import HttpClient
from hirevion_core.integrations.model import (
    AdapterError,
    ExternalCandidate,
    ExternalJob,
    OutboundResult,
    Probe,
    Probed,
)
from hirevion_core.integrations.net import check_shape

PROVIDER = "oracle_recruiting"
SECRETS = ("username", "password")
FIELDS = {
    "requisitions": "recruitingJobRequisitions",
    "applications": "recruitingJobApplications",
    "candidates": "recruitingCandidates",
    "requisition_id": "RequisitionId",
    "requisition_title": "Title",
    "requisition_status": "PhaseName",
    "application_id": "JobApplicationId",
    "application_status": "StateName",
    "candidate_id": "CandidatePersonId",
    "candidate_name": "CandidateName",
    "first_name": "FirstName",
    "last_name": "LastName",
    "email": "Email",
}
CLOSED = ("closed", "filled", "cancelled", "canceled", "deleted")
UNOPENED = ("draft", "approval", "job formatting")
LEFT = ("rejected", "withdrawn", "disqualified")
_NAME = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _words(config: dict[str, Any], key: str, default: tuple[str, ...]) -> list[str]:
    values = config.get(key, list(default))
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise AdapterError(f"{key} is a list of strings", "settings")
    return [v.lower() for v in values]


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = required(
        config, "base_url", "the HCM REST base URL (…/hcmRestApi/resources/11.13.18.05)"
    )
    check_shape(base, allow_private=True)
    names = config.get("fields") or {}
    if not isinstance(names, dict) or any(k not in FIELDS for k in names):
        raise AdapterError(f"fields renames only: {', '.join(FIELDS)}", "settings")
    renamed = {k: str(v) for k, v in names.items()}
    if any(not v or not set(v) <= _NAME for v in renamed.values()):
        raise AdapterError("Resource and field names are letters, digits and _", "settings")
    return {
        "base_url": base,
        "fields": renamed,  # only what differs, so a corrected default reaches everyone
        "closed_values": _words(config, "closed_values", CLOSED),
        "unopened_values": _words(config, "unopened_values", UNOPENED),
        "skip_states": _words(config, "skip_states", LEFT),
    }


def _literal(value: str) -> str:
    """A value in a `q` filter: a number as it is, anything else quoted (quotes doubled)."""
    return value if digits(value) else "'" + value.replace("'", "''") + "'"


class OracleRecruitingAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._f = {**FIELDS, **self._config["fields"]}
        self._headers = {
            "Authorization": basic(
                required(secrets, "username", "the integration user"),
                required(secrets, "password", "the password"),
            ),
        }
        self._http = http

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _page(self, resource: str, **params: object) -> tuple[list[Any], bool]:
        answer = await self._http.get_json(
            query(f"/{resource}", onlyData="true", **params), self._headers
        )
        items = answer.get("items") if isinstance(answer, dict) else None
        if not isinstance(answer, dict) or not isinstance(items, list):
            raise AdapterError(f"GET /{resource}: expected {{items, hasMore}}")
        return items, bool(answer.get("hasMore"))

    async def _list(self, resource: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        offset = 0
        for page in range(1_000_000):
            guard_pages(page, resource)
            items, more = await self._page(resource, limit=PAGE, offset=offset, **params)
            found.extend(item for item in items if isinstance(item, dict))
            if not more or not items:
                break
            offset += len(items)
        return found

    def probes(self) -> list[Probe]:
        async def one(resource: str) -> Probed:
            return probed((await self._page(self._f[resource], limit=1))[0])

        return [
            ("jobs", lambda: one("requisitions")),
            ("applications", lambda: one("applications")),
            ("candidates", lambda: one("candidates")),
        ]

    async def jobs(self) -> list[ExternalJob]:
        f = self._f
        jobs: list[ExternalJob] = []
        for item in await self._list(f["requisitions"]):
            external_id, title = (
                text(item.get(f["requisition_id"])),
                text(item.get(f["requisition_title"])),
            )
            phase = (text(item.get(f["requisition_status"])) or "").lower()
            if not external_id or not title or phase in self._config["unopened_values"]:
                continue
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    state="closed" if phase in self._config["closed_values"] else "open",
                )
            )
        return jobs

    async def _person(self, person_id: str) -> dict[str, Any]:
        """The person's record, with their phones."""
        rows, _ = await self._page(
            self._f["candidates"],
            finder=f"findByPersonId;personId={person_id}",
            expand="candidatePhones",
            limit=1,
        )
        return rows[0] if rows and isinstance(rows[0], dict) else {}

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        f = self._f
        found: list[ExternalCandidate] = []
        for item in await self._list(
            f["applications"], q=f"{f['requisition_id']}={_literal(job.external_id)}"
        ):
            application, candidate = (
                text(item.get(f["application_id"])),
                text(item.get(f["candidate_id"])),
            )
            state = (text(item.get(f["application_status"])) or "").lower()
            if (
                not application
                or not candidate
                or not digits(candidate)
                or item.get("DisqualifiedFlag") is True
                or any(word in state for word in self._config["skip_states"])
            ):
                continue
            person = await self._person(candidate)
            name = full_name(person.get(f["first_name"]), person.get(f["last_name"])) or text(
                item.get(f["candidate_name"])
            )
            if not name:
                continue
            phones = person.get("candidatePhones")
            found.append(
                ExternalCandidate(
                    external_id=candidate,
                    application_external_id=application,
                    name=name,
                    email=text(person.get(f["email"])),
                    phone=first_value(
                        phones.get("items") if isinstance(phones, dict) else phones, "PhoneNumber"
                    ),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        return False  # no write endpoint certified yet (ADR-0065)
