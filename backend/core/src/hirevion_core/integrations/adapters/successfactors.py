"""SAP SuccessFactors Recruiting, through its OData v2 API (ADR-0065).

Documented in SAP's "SAP SuccessFactors Recruiting OData API" reference:
- Base: the data centre's API server, e.g. `https://api4.successfactors.com/odata/v2`.
- Auth: HTTP Basic with `user@companyId` and the password (secrets `username`, `password`).
- Answers: `{"d": {"results": [...], "__next": "<url>"}}` with `$format=json`; paging is
  server-driven: no `$top` (which would cap the whole answer); `__next` is followed.
- `JobRequisition`: `jobReqId`, `location`, `closedDateTime`, and `jobReqLocale` (expanded)
  with `externalTitle` / `jobTitle`.
- `JobApplication?$filter=jobReqId eq {id}`: `applicationId`, `candidateId`, `firstName`,
  `lastName`, `contactEmail`, `cellPhone`. Organisations add their own status rule with
  `application_filter` (an OData clause), since statuses are configured per company.
- Results go back, when `write_back` is on, as `JobApplicationComments` (`applicationId`,
  `content`).
Requisition templates differ per company, so the title and location fields can be renamed.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from hirevion_core.integrations.adapters.common import (
    NAME,
    basic,
    digits,
    full_name,
    guard_pages,
    note,
    query,
    required,
    same_origin,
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

PROVIDER = "successfactors"
SECRETS = ("username", "password")
_ODATA_CLAUSE = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 _'.,()-")


def _name(value: Any, default: str) -> str:
    chosen = text(value) or default
    if not NAME.fullmatch(chosen):
        raise AdapterError("Field names are letters, digits and _")
    return chosen


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = required(config, "base_url", "the OData API's base URL")
    check_shape(base, allow_private=True)
    checked: dict[str, Any] = {
        "base_url": base,
        "title_field": _name(config.get("title_field"), "externalTitle"),
        "location_field": _name(config.get("location_field"), "location"),
        "write_back": bool(config.get("write_back")),
    }
    clause = text(config.get("application_filter"))
    if clause:
        if not set(clause) <= _ODATA_CLAUSE or len(clause) > 300:
            raise AdapterError(
                "application_filter is a plain OData clause, like status ne 'Rejected'"
            )
        checked["application_filter"] = clause
    return checked


class SuccessFactorsAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        user = required(secrets, "username", "the API user (user@companyId)")
        self._headers = {
            "Authorization": basic(user, required(secrets, "password", "the password")),
        }
        self._http = http
        self._base_path = urlsplit(self._config["base_url"]).path.rstrip("/")

    async def aclose(self) -> None:
        await self._http.aclose()

    def _relative(self, url: str) -> str:
        """`__next` is absolute; it must stay on the configured API."""
        parts = urlsplit(url)
        if not same_origin(url, self._config["base_url"]) or not parts.path.startswith(
            self._base_path + "/"
        ):
            raise AdapterError("The OData API pointed its next page somewhere else")
        rest = parts.path[len(self._base_path) :]
        return f"{rest}?{parts.query}" if parts.query else rest

    async def _list(self, path: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        next_path: str | None = path
        page = 0
        while next_path:
            guard_pages(page, path)
            answer = await self._http.get_json(next_path, self._headers)
            body = answer.get("d") if isinstance(answer, dict) else None
            results = body.get("results") if isinstance(body, dict) else None
            if not isinstance(results, list):
                raise AdapterError(f"GET {path}: expected an OData answer (d.results)")
            found.extend(item for item in results if isinstance(item, dict))
            more = text(body.get("__next")) if isinstance(body, dict) else None
            next_path = self._relative(more) if more else None
            page += 1
        return found

    async def jobs(self) -> list[ExternalJob]:
        title_field, location_field = self._config["title_field"], self._config["location_field"]
        path = query(
            "/JobRequisition",
            **{
                "$format": "json",
                "$expand": "jobReqLocale",
                "$select": f"jobReqId,{location_field},closedDateTime,"
                f"jobReqLocale/{title_field},jobReqLocale/jobTitle",
            },
        )
        jobs: list[ExternalJob] = []
        for item in await self._list(path):
            locales = item.get("jobReqLocale")
            entries = locales.get("results") if isinstance(locales, dict) else None
            first = entries[0] if isinstance(entries, list) and entries else None
            locale: dict[str, Any] = first if isinstance(first, dict) else {}
            title = text(locale.get(title_field)) or text(locale.get("jobTitle"))
            external_id = text(item.get("jobReqId"))
            if not external_id or not title:
                continue
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=text(item.get(location_field)),
                    state="closed" if text(item.get("closedDateTime")) else "open",
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        if not digits(job.external_id):
            return []
        rule = f"jobReqId eq {job.external_id}"
        if self._config.get("application_filter"):
            rule = f"{rule} and ({self._config['application_filter']})"
        path = query(
            "/JobApplication",
            **{
                "$format": "json",
                "$filter": rule,
                "$select": "applicationId,candidateId,firstName,lastName,contactEmail,cellPhone",
            },
        )
        found: list[ExternalCandidate] = []
        for item in await self._list(path):
            application, candidate = text(item.get("applicationId")), text(item.get("candidateId"))
            name = full_name(item.get("firstName"), item.get("lastName"))
            if not application or not candidate or not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=candidate,
                    application_external_id=application,
                    name=name,
                    email=text(item.get("contactEmail")),
                    phone=text(item.get("cellPhone")),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        if not self._config["write_back"] or not digits(result.application_external_id):
            return False
        await self._http.send_json(
            "POST",
            query("/JobApplicationComments", **{"$format": "json"}),
            {"applicationId": int(result.application_external_id), "content": note(result)},
            self._headers,
        )
        return True
