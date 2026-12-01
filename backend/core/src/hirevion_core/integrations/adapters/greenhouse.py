"""Greenhouse, through its Harvest API v1 (ADR-0065).

Documented at https://developers.greenhouse.io/harvest.html:
- Auth: HTTP Basic with the Harvest API key as the user name and an empty password.
- Paging: `per_page` (at most 500) and `page`; a short page is the last.
- `GET /jobs`: `id`, `name`, `status` (`open`, `closed`, `draft`), `offices[].name`, `notes`.
- `GET /applications?job_id=`: `id`, `candidate_id`, `status`.
- `GET /candidates/{id}`: `first_name`, `last_name`, `email_addresses[].value`,
  `phone_numbers[].value`.
- `POST /candidates/{id}/activity_feed/notes` with the `On-Behalf-Of` header (a Greenhouse user
  id) and `{user_id, body, visibility}`: how results are written back.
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

PROVIDER = "greenhouse"
DEFAULT_BASE = "https://harvest.greenhouse.io/v1"
SECRETS = ("api_key",)


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    checked = {"base_url": text(config.get("base_url")) or DEFAULT_BASE}
    if text(config.get("on_behalf_of")):
        checked["on_behalf_of"] = str(config["on_behalf_of"]).strip()
    return checked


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
            guard_pages(page, path)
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
                    description=text(item.get("notes")),
                    state="open" if item.get("status") == "open" else "closed",
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        found: list[ExternalCandidate] = []
        for application in await self._list("/applications", job_id=job.external_id):
            application_id, candidate_id = (
                text(application.get("id")),
                text(application.get("candidate_id")),
            )
            if not application_id or not candidate_id:
                continue
            person = await self._http.get_json(
                f"/candidates/{segment(candidate_id)}", self._headers
            )
            if not isinstance(person, dict):
                continue
            name = full_name(person.get("first_name"), person.get("last_name"))
            if not name:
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

    async def push_result(self, result: OutboundResult) -> None:
        user = self._config.get("on_behalf_of")
        if not user or not result.candidate_external_id:
            return  # writing back needs a Greenhouse user to write as
        await self._http.send_json(
            "POST",
            f"/candidates/{segment(result.candidate_external_id)}/activity_feed/notes",
            {"user_id": user, "body": note(result), "visibility": "admin_only"},
            {**self._headers, "On-Behalf-Of": str(user)},
        )
