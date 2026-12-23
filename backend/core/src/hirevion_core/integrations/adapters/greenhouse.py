"""Greenhouse, through its Harvest API v3 (ADR-0065, ADR-0129; v1 and v2 were removed on 31
August 2026).

Documented at https://harvestdocs.greenhouse.io:
- Auth: OAuth client credentials. `POST https://auth.greenhouse.io/token` (HTTP Basic with the
  client id and secret, `grant_type=client_credentials`, and `sub`, the user to act as; without
  one, the integration's own user) gives a bearer token. Lists need a Site Admin.
- Paging: `per_page` (at most 500) on the first request, then the `Link` header's `rel="next"`
  address, whose `cursor` is its only parameter.
- `GET /jobs`: `id`, `name`, `status` (`open`, `closed`, `draft`), `office_ids`, `is_template`,
  `confidential`. A job's `notes` are private to the hiring team, so they are not imported.
- `GET /applications?job_ids=&status=in_process&prospect=false`: `id`, `candidate_id`.
- `GET /candidates?ids=` (at most 50 ids): `first_name`, `last_name`, `email_addresses[].value`,
  `phone_numbers[].value`; `private=false` leaves out those only some people may see.
- `GET /ai_opt_out_statuses?job_ids=&opted_out=true`: who opted out of AI-assisted review of
  their application to the job (`candidate_ids`).
- `POST /notes` with `{candidate_id, application_id, body, visibility, note_type, user_id}`: how
  results are written back.
"""

from __future__ import annotations

import re
from typing import Any

from hirevion_core.integrations.adapters.common import (
    PAGE,
    Bearer,
    basic,
    digits,
    first_value,
    full_name,
    guard_pages,
    note,
    probed,
    query,
    required,
    text,
)
from hirevion_core.integrations.adapters.http import AuthRefused, HttpClient
from hirevion_core.integrations.model import (
    AdapterError,
    ExternalCandidate,
    ExternalJob,
    OutboundResult,
    Probe,
    Probed,
)
from hirevion_core.integrations.net import check_shape

PROVIDER = "greenhouse"
DEFAULT_BASE = "https://harvest.greenhouse.io/v3"
SIGN_IN_AT = "https://auth.greenhouse.io/token"
SECRETS = ("client_id", "client_secret")
IDS = 50
_REMOVED = re.compile(r"^(https://harvest\.greenhouse\.io)/v[12]/?$", re.IGNORECASE)


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    base = _REMOVED.sub(r"\1/v3", text(config.get("base_url")) or DEFAULT_BASE)
    token_url = text(config.get("token_url")) or SIGN_IN_AT
    for address in (base, token_url):
        check_shape(address, allow_private=True)
    checked: dict[str, Any] = {"base_url": base, "token_url": token_url}
    user = text(config.get("on_behalf_of"))
    if user:
        if not digits(user):
            raise AdapterError("on_behalf_of is a Greenhouse user's numeric id", "settings")
        checked["on_behalf_of"] = user
    return checked


def _batches(ids: list[str]) -> list[str]:
    return [",".join(ids[i : i + IDS]) for i in range(0, len(ids), IDS)]


class GreenhouseAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        client = basic(
            required(secrets, "client_id", "the Harvest v3 client ID"),
            required(secrets, "client_secret", "the Harvest v3 client secret"),
        )
        user = self._config.get("on_behalf_of")
        form = {"grant_type": "client_credentials", **({"sub": user} if user else {})}
        self._http = http
        self._auth = Bearer(
            lambda: http.post_form(
                "", form, {"Authorization": client}, at=self._config["token_url"]
            )
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _page(self, path: str) -> tuple[list[dict[str, Any]], str | None]:
        items, more = await self._auth.call(lambda headers: self._http.get_page(path, headers))
        if not isinstance(items, list):
            raise AdapterError(f"GET {path.split('?')[0]}: expected a list")
        return [item for item in items if isinstance(item, dict)], more

    async def _list(self, path: str, **params: object) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        page: str | None = query(path, per_page=PAGE, **params)
        for number in range(1_000_000):
            if page is None:
                break
            guard_pages(number, path)
            items, page = await self._page(page)
            found.extend(items)
        return found

    def probes(self) -> list[Probe]:
        async def one(path: str, **params: object) -> Probed:
            return probed((await self._page(query(path, per_page=1, **params)))[0])

        async def opt_outs() -> Probed:
            await one("/ai_opt_out_statuses")
            return "ok"  # that nobody opted out is as good an answer

        return [
            ("sign_in", self._auth.sign_in),
            ("jobs", lambda: one("/jobs")),
            ("applications", lambda: one("/applications", status="in_process", prospect="false")),
            ("opt_outs", opt_outs),
            ("candidates", lambda: one("/candidates", private="false")),
        ]

    async def _offices(self, ids: list[str]) -> dict[str, str]:
        """The offices' names. A connection that may not read them brings jobs without places."""
        names: dict[str, str] = {}
        try:
            for batch in _batches(ids):
                for office in await self._list("/offices", ids=batch):
                    office_id, name = text(office.get("id")), text(office.get("name"))
                    if office_id and name:
                        names[office_id] = name
        except AuthRefused as error:
            if error.reason != "permission":
                raise
        return names

    async def jobs(self) -> list[ExternalJob]:
        rows: list[tuple[str, str, str | None, bool]] = []
        for item in await self._list("/jobs"):
            external_id, title = text(item.get("id")), text(item.get("name"))
            if not external_id or not title or item.get("status") == "draft":
                continue
            if item.get("is_template") or item.get("confidential"):
                continue  # not a real opening; only for its own hiring team's eyes
            offices = item.get("office_ids") or [None]
            place = text(offices[0]) if isinstance(offices, list) else None
            rows.append((external_id, title, place, item.get("status") == "open"))
        names = await self._offices(sorted({place for _, _, place, _ in rows if place}))
        return [
            ExternalJob(
                external_id=external_id,
                title=title,
                location=names.get(place) if place else None,
                state="open" if is_open else "closed",
            )
            for external_id, title, place, is_open in rows
        ]

    async def _opted_out(self, job_id: str) -> set[str]:
        """Who opted out of AI-assisted review for the job: Hirevion is that, so they stay out.
        Not being allowed to read this stops the sync rather than bringing them in unknowingly."""
        rows = await self._list("/ai_opt_out_statuses", job_ids=job_id, opted_out="true")
        return {str(person) for row in rows for person in row.get("candidate_ids") or []}

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        if not digits(job.external_id):
            return []
        applications = {
            candidate: application
            for item in await self._list(
                "/applications", job_ids=job.external_id, status="in_process", prospect="false"
            )
            if (candidate := text(item.get("candidate_id")))
            and (application := text(item.get("id")))
        }
        if not applications:
            return []
        for person in await self._opted_out(job.external_id):
            applications.pop(person, None)
        found: list[ExternalCandidate] = []
        for batch in _batches(list(applications)):
            for person_row in await self._list("/candidates", ids=batch, private="false"):
                candidate_id = text(person_row.get("id"))
                name = full_name(person_row.get("first_name"), person_row.get("last_name"))
                if not candidate_id or candidate_id not in applications or not name:
                    continue
                found.append(
                    ExternalCandidate(
                        external_id=candidate_id,
                        application_external_id=applications[candidate_id],
                        name=name,
                        email=first_value(person_row.get("email_addresses")),
                        phone=first_value(person_row.get("phone_numbers")),
                    )
                )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        user, person = self._config.get("on_behalf_of"), result.candidate_external_id or ""
        if not user or not digits(person) or not digits(result.application_external_id):
            return False  # writing back needs a Greenhouse user to write as
        body = {
            "candidate_id": int(person),
            "application_id": int(result.application_external_id),
            "user_id": int(user),
            "note_type": "NOTE",
            "visibility": "admin_only",
            "body": note(result),
        }
        await self._auth.call(lambda headers: self._http.send_json("POST", "/notes", body, headers))
        return True
