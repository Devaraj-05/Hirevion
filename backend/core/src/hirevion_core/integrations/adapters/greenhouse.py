"""Greenhouse, through its Harvest API v1 (ADR-0065).

Documented at https://developers.greenhouse.io/harvest.html:
- Auth: HTTP Basic with the Harvest API key as the user name and an empty password.
- Paging: `per_page` (at most 500) and `page`; a short page is the last.
- `GET /jobs`: `id`, `name`, `status` (`open`, `closed`, `draft`), `offices[].name`. A job's
  `notes` are private to the hiring team, so they are not imported.
- `GET /candidates?job_id=`: the job's candidates, each with `first_name`, `last_name`,
  `email_addresses[].value`, `phone_numbers[].value` and `applications[]` (`id`, `status`,
  `prospect`, `jobs[].id`); one paged listing, not one request per candidate.
- `POST /candidates/{id}/activity_feed/notes` with the `On-Behalf-Of` header (a numeric
  Greenhouse user id) and `{user_id, body, visibility}`: how results are written back.
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    PAGE,
    basic,
    first_value,
    full_name,
    guard_pages,
    note,
    query,
    required,
    segment,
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

PROVIDER = "greenhouse"
DEFAULT_BASE = "https://harvest.greenhouse.io/v1"
SECRETS = ("api_key",)


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = text(config.get("base_url")) or DEFAULT_BASE
    check_shape(base, allow_private=True)
    checked: dict[str, Any] = {"base_url": base}
    user = text(config.get("on_behalf_of"))
    if user:
        if not user.isdigit():
            raise AdapterError("on_behalf_of is a Greenhouse user's numeric id")
        checked["on_behalf_of"] = user
    return checked


def _application_for(person: dict[str, Any], job_id: str) -> str | None:
    """The person's active application to the job (not a prospect), if any."""
    for application in person.get("applications") or []:
        if not isinstance(application, dict):
            continue
        jobs = {
            text(job.get("id")) for job in application.get("jobs") or [] if isinstance(job, dict)
        }
        if (
            job_id in jobs
            and application.get("status") == "active"
            and not application.get("prospect")
        ):
            return text(application.get("id"))
    return None


class GreenhouseAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._headers = {
            "Authorization": basic(required(secrets, "api_key", "the Harvest API key"))
        }
        self._http = http

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _list(self, path: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        page = 1
        while True:
            guard_pages(page - 1, path)
            items = await self._http.get_json(
                query(path, per_page=PAGE, page=page, **params), self._headers
            )
            if not isinstance(items, list):
                raise AdapterError(f"GET {path}: expected a list")
            found.extend(item for item in items if isinstance(item, dict))
            if len(items) < PAGE:
                return found
            page += 1

    async def jobs(self) -> list[ExternalJob]:
        jobs: list[ExternalJob] = []
        for item in await self._list("/jobs"):
            external_id, title = text(item.get("id")), text(item.get("name"))
            if not external_id or not title or item.get("status") == "draft":
                continue
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=first_value(item.get("offices"), "name"),
                    state="open" if item.get("status") == "open" else "closed",
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        found: list[ExternalCandidate] = []
        for person in await self._list("/candidates", job_id=job.external_id):
            candidate_id = text(person.get("id"))
            application_id = _application_for(person, job.external_id)
            name = full_name(person.get("first_name"), person.get("last_name"))
            if not candidate_id or not application_id or not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=candidate_id,
                    application_external_id=application_id,
                    name=name,
                    email=first_value(person.get("email_addresses")),
                    phone=first_value(person.get("phone_numbers")),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        user = self._config.get("on_behalf_of")
        if not user or not result.candidate_external_id:
            return False  # writing back needs a Greenhouse user to write as
        await self._http.send_json(
            "POST",
            f"/candidates/{segment(result.candidate_external_id)}/activity_feed/notes",
            {"user_id": int(user), "body": note(result), "visibility": "admin_only"},
            {**self._headers, "On-Behalf-Of": str(user)},
        )
        return True
