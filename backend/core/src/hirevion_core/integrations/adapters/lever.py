"""Lever, through its Data API v1 (ADR-0065).

Documented at https://hire.lever.co/developer/documentation:
- Auth: HTTP Basic with the API key as the user name and an empty password.
- Paging: `limit` (1 to 100) and `offset`; answers are `{data, hasNext, next}`, `next` being the
  offset of the following page.
- `GET /postings?state=published`: `id`, `text` (the title), `categories.location`, `content`.
- `GET /opportunities?posting_id=&archived=false`: `id` (one per application), `contact` (the
  person, the same across their applications), `name`, `emails[]`, `phones[].value`.
- Errors: 401 no valid API key, 403 the account's settings don't allow it, 429 too many requests.
- `POST /opportunities/{id}/notes?perform_as=` with `{value}`: how results are written back
  (`perform_as` is a Lever user id).
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    PAGE,
    basic,
    first_value,
    guard_pages,
    note,
    probed,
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
    Probe,
    Probed,
)
from hirevion_core.integrations.net import check_shape

PROVIDER = "lever"
DEFAULT_BASE = "https://api.lever.co/v1"
SECRETS = ("api_key",)


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = text(config.get("base_url")) or DEFAULT_BASE
    check_shape(base, allow_private=True)
    checked = {"base_url": base}
    if text(config.get("perform_as")):
        checked["perform_as"] = str(config["perform_as"]).strip()
    return checked


class LeverAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._headers = {"Authorization": basic(required(secrets, "api_key", "the Lever API key"))}
        self._http = http

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _page(self, path: str, **params: object) -> dict[str, Any]:
        answer = await self._http.get_json(query(path, **params), self._headers)
        if not isinstance(answer, dict) or not isinstance(answer.get("data"), list):
            raise AdapterError(f"GET {path}: expected {{data, hasNext, next}}")
        return answer

    def probes(self) -> list[Probe]:
        async def one(path: str, **params: object) -> Probed:
            return probed((await self._page(path, limit=1, **params))["data"])

        return [
            ("jobs", lambda: one("/postings", state="published")),
            ("applications", lambda: one("/opportunities", archived="false")),
        ]

    async def _list(self, path: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        offset: str | None = None
        for page in range(1_000_000):
            guard_pages(page, path)
            answer = await self._page(path, limit=PAGE, offset=offset, **params)
            found.extend(item for item in answer["data"] if isinstance(item, dict))
            offset = text(answer.get("next"))
            if not answer.get("hasNext") or not offset:
                break
        return found

    async def jobs(self) -> list[ExternalJob]:
        jobs: list[ExternalJob] = []
        for item in await self._list("/postings", state="published"):
            external_id, title = text(item.get("id")), text(item.get("text"))
            if not external_id or not title:
                continue
            raw_categories, raw_content = item.get("categories"), item.get("content")
            categories: dict[str, Any] = raw_categories if isinstance(raw_categories, dict) else {}
            content: dict[str, Any] = raw_content if isinstance(raw_content, dict) else {}
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=text(categories.get("location")),
                    description=text(content.get("descriptionPlain")),
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        found: list[ExternalCandidate] = []
        for item in await self._list(
            "/opportunities", posting_id=job.external_id, archived="false"
        ):
            opportunity, name = text(item.get("id")), text(item.get("name"))
            person = text(item.get("contact")) or opportunity
            if not opportunity or not person or not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=person,
                    application_external_id=opportunity,
                    name=name,
                    email=first_value(item.get("emails")),
                    phone=first_value(item.get("phones")),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        user = self._config.get("perform_as")
        if not user:
            return False  # writing back needs a Lever user to write as
        await self._http.send_json(
            "POST",
            query(
                f"/opportunities/{segment(result.application_external_id)}/notes",
                perform_as=user,
            ),
            {"value": note(result)},
            self._headers,
        )
        return True
