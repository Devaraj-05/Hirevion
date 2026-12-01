"""Workday Recruiting, through Workday's REST API (ADR-0065).

Workday's REST conventions, documented in its REST API directory (Workday Community):
- Host and tenant: `https://{host}`, resources under `/ccx/api/recruiting/v4/{tenant}`.
- Auth: OAuth 2.0 with an API client's refresh token: `POST /ccx/oauth2/{tenant}/token`
  (`grant_type=refresh_token`, HTTP Basic with the client id and secret) gives a bearer access
  token for the run.
- Collections: `{total, data: [...]}`, paged with `limit` (at most 100) and `offset`.
- Objects carry `id` and `descriptor`; references are `{id, descriptor}`.
Which recruiting resources a tenant exposes depends on its REST directory, so the requisition
and application paths can be renamed. Results aren't written back until certified.
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    NAME,
    PAGE,
    basic,
    first_value,
    full_name,
    guard_pages,
    query,
    required,
    segment,
    text,
)
from hirevion_core.integrations.adapters.http import AuthRefused, HttpClient
from hirevion_core.integrations.model import (
    AdapterError,
    ExternalCandidate,
    ExternalJob,
    OutboundResult,
)
from hirevion_core.integrations.net import check_shape

PROVIDER = "workday"
SECRETS = ("client_id", "client_secret", "refresh_token")
DEFAULT_PATHS = {
    "requisitions": "jobRequisitions",
    "applications": "jobApplications",
    "application_filter": "jobRequisition",
}


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = required(config, "base_url", "the Workday host (https://…)")
    check_shape(base, allow_private=True)
    tenant = required(config, "tenant", "the Workday tenant name")
    renamed = config.get("paths") or {}
    if not isinstance(renamed, dict):
        raise AdapterError("paths is an object of resource names")
    paths = {**DEFAULT_PATHS, **renamed}
    if paths["application_filter"] in ("limit", "offset"):
        raise AdapterError("application_filter can't be limit or offset")
    if (
        not NAME.fullmatch(tenant)
        or any(not isinstance(v, str) or not NAME.fullmatch(v) for v in paths.values())
        or set(paths) != set(DEFAULT_PATHS)
    ):
        raise AdapterError("The tenant and resource names are letters, digits and _")
    return {"base_url": base.rstrip("/"), "tenant": tenant, "paths": paths}


def _ref(value: Any) -> str | None:
    """A Workday reference's descriptor."""
    return text(value.get("descriptor")) if isinstance(value, dict) else text(value)


class WorkdayAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._client = basic(
            required(secrets, "client_id", "the API client id"),
            required(secrets, "client_secret", "the API client secret"),
        )
        self._refresh = required(secrets, "refresh_token", "the refresh token")
        self._http = http
        self._token: str | None = None
        tenant = segment(self._config["tenant"])
        self._api = f"/ccx/api/recruiting/v4/{tenant}"
        self._token_path = f"/ccx/oauth2/{tenant}/token"

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _headers(self) -> dict[str, str]:
        if self._token is None:
            answer = await self._http.post_form(
                self._token_path,
                {"grant_type": "refresh_token", "refresh_token": self._refresh},
                {"Authorization": self._client},
            )
            token = text(answer.get("access_token")) if isinstance(answer, dict) else None
            if not token:
                raise AdapterError("Workday didn't give an access token")
            self._token = token
        return {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}

    async def _get(self, path: str) -> Any:
        """A GET with the run's token; a refused token is renewed once (a long run outlives it)."""
        try:
            return await self._http.get_json(path, await self._headers())
        except AuthRefused:
            self._token = None
            return await self._http.get_json(path, await self._headers())

    async def _list(
        self, resource: str, params: dict[str, object] | None = None
    ) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        offset = 0
        for page in range(1_000_000):
            guard_pages(page, resource)
            answer = await self._get(
                query(f"{self._api}/{resource}", **(params or {}), limit=PAGE, offset=offset)
            )
            data = answer.get("data") if isinstance(answer, dict) else None
            if not isinstance(data, list):
                raise AdapterError(f"GET {resource}: expected {{total, data}}")
            found.extend(item for item in data if isinstance(item, dict))
            offset += len(data)
            total = answer.get("total")
            if not data or not isinstance(total, int) or offset >= total:
                break
        return found

    async def jobs(self) -> list[ExternalJob]:
        jobs: list[ExternalJob] = []
        for item in await self._list(self._config["paths"]["requisitions"]):
            external_id = text(item.get("id"))
            title = text(item.get("jobPostingTitle")) or text(item.get("descriptor"))
            if not external_id or not title:
                continue
            status = (_ref(item.get("status")) or "").lower()
            ended = any(word in status for word in ("closed", "filled", "frozen", "cancel"))
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=_ref(item.get("primaryLocation")),
                    description=text(item.get("jobDescription")),
                    state="closed" if ended else "open",
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        paths = self._config["paths"]
        found: list[ExternalCandidate] = []
        rows = await self._list(
            paths["applications"], {paths["application_filter"]: job.external_id}
        )
        for item in rows:
            application = text(item.get("id"))
            raw = item.get("candidate")
            person: dict[str, Any] = raw if isinstance(raw, dict) else {}
            candidate = text(person.get("id"))
            name = full_name(person.get("firstName"), person.get("lastName")) or _ref(person)
            if not application or not candidate or not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=candidate,
                    application_external_id=application,
                    name=name,
                    email=text(person.get("email"))
                    or first_value(person.get("emails"), "emailAddress"),
                    phone=text(person.get("phone")),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        return False  # no write endpoint certified yet (ADR-0065)
