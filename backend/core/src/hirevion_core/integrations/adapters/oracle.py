"""Oracle Recruiting Cloud, through the Oracle Fusion Cloud HCM REST API (ADR-0065).

Documented in "REST API for Oracle Fusion Cloud HCM" (resources version 11.13.18.05):
- Base: `https://{host}/hcmRestApi/resources/11.13.18.05`.
- Auth: HTTP Basic with an integration user's name and password.
- Collections: `{items, count, hasMore, limit, offset}`; paging with `limit` and `offset`;
  `onlyData=true` leaves out links.
- Job requisitions: `recruitingICEJobRequisitions` ("Get all job requisitions"): `RequisitionId`,
  `Title`, `PrimaryLocation`, and a status (closed, filled or cancelled ones are closed).
- Job applications: `recruitingJobApplications?q=RequisitionId=`: `JobApplicationId`, the
  candidate's number, names, email and phone.
Fusion tenants rename and extend these, so the resource and field names can be renamed in the
configuration. Results aren't written back: no write endpoint is certified yet.
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    PAGE,
    basic,
    digits,
    full_name,
    guard_pages,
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
)
from hirevion_core.integrations.net import check_shape

PROVIDER = "oracle_recruiting"
SECRETS = ("username", "password")
FIELDS = {
    "requisitions": "recruitingICEJobRequisitions",
    "applications": "recruitingJobApplications",
    "requisition_id": "RequisitionId",
    "requisition_title": "Title",
    "requisition_location": "PrimaryLocation",
    "requisition_status": "Status",
    "application_id": "JobApplicationId",
    "candidate_id": "CandidateNumber",
    "first_name": "FirstName",
    "last_name": "LastName",
    "email": "Email",
    "phone": "Phone",
}
_NAME = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = required(
        config, "base_url", "the HCM REST base URL (…/hcmRestApi/resources/11.13.18.05)"
    )
    check_shape(base, allow_private=True)
    names = config.get("fields") or {}
    if not isinstance(names, dict) or any(k not in FIELDS for k in names):
        raise AdapterError(f"fields renames only: {', '.join(FIELDS)}")
    merged = {**FIELDS, **{k: str(v) for k, v in names.items()}}
    if any(not v or not set(v) <= _NAME for v in merged.values()):
        raise AdapterError("Resource and field names are letters, digits and _")
    closed = config.get("closed_values", ["closed", "filled", "cancelled", "canceled"])
    if not isinstance(closed, list) or not all(isinstance(v, str) for v in closed):
        raise AdapterError("closed_values is a list of strings")
    return {"base_url": base, "fields": merged, "closed_values": [v.lower() for v in closed]}


def _literal(value: str) -> str:
    """A value in a `q` filter: a number as it is, anything else quoted (quotes doubled)."""
    return value if digits(value) else "'" + value.replace("'", "''") + "'"


class OracleRecruitingAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._f = self._config["fields"]
        self._headers = {
            "Authorization": basic(
                required(secrets, "username", "the integration user"),
                required(secrets, "password", "the password"),
            ),
        }
        self._http = http

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _list(self, resource: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        offset = 0
        for page in range(1_000_000):
            guard_pages(page, resource)
            answer = await self._http.get_json(
                query(f"/{resource}", onlyData="true", limit=PAGE, offset=offset, **params),
                self._headers,
            )
            items = answer.get("items") if isinstance(answer, dict) else None
            if not isinstance(items, list):
                raise AdapterError(f"GET /{resource}: expected {{items, hasMore}}")
            found.extend(item for item in items if isinstance(item, dict))
            if not answer.get("hasMore") or not items:
                break
            offset += len(items)
        return found

    async def jobs(self) -> list[ExternalJob]:
        f = self._f
        jobs: list[ExternalJob] = []
        for item in await self._list(f["requisitions"]):
            external_id, title = (
                text(item.get(f["requisition_id"])),
                text(item.get(f["requisition_title"])),
            )
            if not external_id or not title:
                continue
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=text(item.get(f["requisition_location"])),
                    state="closed"
                    if (text(item.get(f["requisition_status"])) or "").lower()
                    in self._config["closed_values"]
                    else "open",
                )
            )
        return jobs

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
            name = full_name(item.get(f["first_name"]), item.get(f["last_name"]))
            if not application or not candidate or not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=candidate,
                    application_external_id=application,
                    name=name,
                    email=text(item.get(f["email"])),
                    phone=text(item.get(f["phone"])),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        return False  # no write endpoint certified yet (ADR-0065)
