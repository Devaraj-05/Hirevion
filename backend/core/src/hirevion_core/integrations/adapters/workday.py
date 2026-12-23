"""Workday Recruiting, through Workday's REST API (ADR-0065, ADR-0129).

Documented in Workday's REST directory
(https://community.workday.com/sites/default/files/file-hosting/restapi/):
- Host and tenant: `https://{host}`, services under `/ccx/api/{service}/{version}/{tenant}`.
- Auth: OAuth 2.0 with an API client's refresh token: `POST /ccx/oauth2/{tenant}/token`
  (`grant_type=refresh_token`, HTTP Basic with the client id and secret) gives a bearer access
  token for the run.
- Collections: `{total, data: [...]}`, paged with `limit` (at most 100) and `offset`. References
  are `{id, descriptor}`. 401 means the credentials aren't valid, 403 that the client may not.
- Jobs: recruiting v4 `GET /jobPostings`: `id`, `title`, `jobDescription` (HTML),
  `primaryLocation`, `endDate`. The directory has no resource for requisitions.
- Applications: the directory has none either. Workday's query language does read them (wql v1
  `GET /data?query=`), but which sources and fields a tenant has is its own, so the organisation
  gives the query (`candidates_query`), naming its columns `application_id`, `candidate`, `name`,
  `email` and `phone`, with `{job_id}` where the posting's id goes. Without one, only jobs come.
Results aren't written back until certified.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

from hirevion_core.integrations.adapters.common import (
    NAME,
    PAGE,
    Bearer,
    basic,
    guard_pages,
    plain,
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

PROVIDER = "workday"
SECRETS = ("client_id", "client_secret", "refresh_token")
JOB_ID = "{job_id}"
MAX_QUERY = 1500
"""Workday takes a query of up to 2,048 characters in an address, the escaping included."""
_ID = re.compile(r"^[A-Za-z0-9_.=-]{1,100}$")


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = required(config, "base_url", "the Workday host (https://…)")
    check_shape(base, allow_private=True)
    tenant = required(config, "tenant", "the Workday tenant name")
    if not NAME.fullmatch(tenant):
        raise AdapterError("The tenant name is letters, digits and _", "settings")
    checked = {"base_url": base.rstrip("/"), "tenant": tenant}
    asked = text(config.get("candidates_query"))
    if asked:
        if (
            not re.match(r"select\s", asked, re.IGNORECASE)
            or JOB_ID not in asked
            or len(asked) > MAX_QUERY
        ):
            raise AdapterError(
                f"The applications query starts with SELECT, names the job as {JOB_ID} and is at "
                f"most {MAX_QUERY} characters",
                "settings",
            )
        checked["candidates_query"] = asked
    return checked


def _shown(value: Any) -> str | None:
    """A value, or what a reference calls itself."""
    return text(value.get("descriptor")) if isinstance(value, dict) else text(value)


def _key(value: Any) -> str | None:
    """A value, or the id of a reference."""
    return text(value.get("id")) if isinstance(value, dict) else text(value)


def _ended(value: Any) -> bool:
    try:
        return date.fromisoformat((text(value) or "")[:10]) < datetime.now(UTC).date()
    except ValueError:
        return False


class WorkdayAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        client = basic(
            required(secrets, "client_id", "the API client id"),
            required(secrets, "client_secret", "the API client secret"),
        )
        form = {
            "grant_type": "refresh_token",
            "refresh_token": required(secrets, "refresh_token", "the refresh token"),
        }
        tenant = segment(self._config["tenant"])
        self._http = http
        self._auth = Bearer(
            lambda: http.post_form(f"/ccx/oauth2/{tenant}/token", form, {"Authorization": client})
        )
        self._postings = f"/ccx/api/recruiting/v4/{tenant}/jobPostings"
        self._data = f"/ccx/api/wql/v1/{tenant}/data"

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _page(self, path: str, **params: object) -> dict[str, Any]:
        answer = await self._auth.call(
            lambda headers: self._http.get_json(query(path, **params), headers)
        )
        if not isinstance(answer, dict) or not isinstance(answer.get("data"), list):
            raise AdapterError(f"GET {path}: expected {{total, data}}")
        return answer

    async def _list(self, path: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        offset = 0
        for page in range(1_000_000):
            guard_pages(page, path)
            answer = await self._page(path, **params, limit=PAGE, offset=offset)
            found.extend(item for item in answer["data"] if isinstance(item, dict))
            offset += len(answer["data"])
            total = answer.get("total")
            if not answer["data"] or not isinstance(total, int) or offset >= total:
                break
        return found

    def probes(self) -> list[Probe]:
        first: list[str] = []

        async def jobs() -> Probed:
            rows = (await self._page(self._postings, limit=1))["data"]
            first.extend(filter(None, (_key(row) for row in rows)))
            return probed(rows)

        async def applications() -> Probed:
            asked = self._query(first[0]) if first else None
            if "candidates_query" not in self._config:
                return "not_set_up"
            if asked is None:
                return "skip"  # the query needs a job
            rows = (await self._page(self._data, query=asked, limit=1))["data"]
            if rows and not self._candidate(rows[0]):
                raise AdapterError(
                    "The applications query answers, but without the columns application_id, "
                    "candidate and name"
                )
            return probed(rows)

        return [("sign_in", self._auth.sign_in), ("jobs", jobs), ("applications", applications)]

    async def jobs(self) -> list[ExternalJob]:
        jobs: list[ExternalJob] = []
        for item in await self._list(self._postings):
            external_id, title = text(item.get("id")), text(item.get("title"))
            if not external_id or not title:
                continue
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=_shown(item.get("primaryLocation")),
                    description=plain(text(item.get("jobDescription"))),
                    state="closed" if _ended(item.get("endDate")) else "open",
                )
            )
        return jobs

    def _query(self, job_id: str) -> str | None:
        """The organisation's query for one job; only an id that can't change it goes in."""
        asked = self._config.get("candidates_query")
        return asked.replace(JOB_ID, job_id) if asked and _ID.fullmatch(job_id) else None

    @staticmethod
    def _candidate(row: Any) -> ExternalCandidate | None:
        if not isinstance(row, dict):
            return None
        application, candidate = _key(row.get("application_id")), _key(row.get("candidate"))
        name = _shown(row.get("name"))
        if not application or not candidate or not name:
            return None
        return ExternalCandidate(
            external_id=candidate,
            application_external_id=application,
            name=name,
            email=_shown(row.get("email")),
            phone=_shown(row.get("phone")),
        )

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        asked = self._query(job.external_id)
        if asked is None:
            return []
        rows = await self._list(self._data, query=asked)
        return [found for row in rows if (found := self._candidate(row))]

    async def push_result(self, result: OutboundResult) -> bool:
        return False  # no write endpoint certified yet (ADR-0065)
