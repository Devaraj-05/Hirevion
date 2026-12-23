"""The custom REST adapter (D6-2; ADR-0064): any ATS with a JSON REST API, described by a
field mapping instead of code.

```json
{
  "base_url": "https://ats.example.com/api",
  "auth": {"scheme": "bearer"},  // or {"scheme": "header", "header": "X-Api-Key"}
  "jobs": {"path": "/jobs", "items": "/data",
           "fields": {"external_id": "/id", "title": "/name", "location": "/office",
                      "description": "/body", "state": "/status"},
           "closed_values": ["closed", "archived"]},
  "candidates": {"path": "/jobs/{job_id}/applications", "items": "/data",
                 "fields": {"application_external_id": "/id", "external_id": "/candidate/id",
                            "name": "/candidate/name", "email": "/candidate/email",
                            "phone": "/candidate/phone"}},
  "results": {"method": "POST", "path": "/applications/{application_id}/results",
              "fields": {"score": "overall_score", "status": "hiring_status"}}
}
```

Reading uses RFC 6901 JSON pointers into each answer; writing maps the result's neutral fields
to the ATS's names. The credentials (`{"token": ...}`) are sealed apart from this mapping.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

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

PROVIDER = "custom_rest"
JOB_FIELDS = ("external_id", "title", "location", "description", "state")
CANDIDATE_FIELDS = ("application_external_id", "external_id", "name", "email", "phone")
RESULT_FIELDS = (
    "application_external_id",
    "candidate_external_id",
    "interview_id",
    "evaluation_id",
    "overall_score",
    "communication_score",
    "hiring_status",
    "completed_at",
    "skills",
    "withheld_reason",
)


def pointer(document: Any, path: str) -> Any:
    """RFC 6901: `""` is the whole document; `/a/0/b` walks objects and arrays."""
    if path == "":
        return document
    if not path.startswith("/"):
        raise AdapterError(f"Not a JSON pointer: {path!r}")
    current = document
    for raw in path[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            current = current.get(token)
        elif isinstance(current, list) and token.isdigit() and int(token) < len(current):
            current = current[int(token)]
        else:
            return None
        if current is None:
            return None
    return current


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    """The mapping, checked: required parts present and every pointer well-formed."""
    if not isinstance(config.get("base_url"), str):
        raise AdapterError("Give the ATS's base URL")
    check_shape(config["base_url"], allow_private=True)
    auth = config.get("auth") or {"scheme": "bearer"}
    if not isinstance(auth, dict):
        raise AdapterError('auth is an object, like {"scheme": "bearer"}')
    if auth.get("scheme") not in ("bearer", "header") or (
        auth.get("scheme") == "header" and not str(auth.get("header") or "").strip()
    ):
        raise AdapterError('auth is {"scheme": "bearer"} or {"scheme": "header", "header": "…"}')
    for part, names, required in (
        ("jobs", JOB_FIELDS, ("external_id", "title")),
        ("candidates", CANDIDATE_FIELDS, ("application_external_id", "external_id", "name")),
    ):
        section = config.get(part)
        if not isinstance(section, dict) or not str(section.get("path") or "").startswith("/"):
            raise AdapterError(f"{part}.path must start with /")
        fields = section.get("fields") or {}
        if not isinstance(fields, dict):
            raise AdapterError(f"{part}.fields is an object")
        closed = section.get("closed_values", [])
        if not isinstance(closed, list) or not all(isinstance(v, str) for v in closed):
            raise AdapterError(f"{part}.closed_values is a list of strings")
        missing = [name for name in required if not fields.get(name)]
        unknown = [name for name in fields if name not in names]
        if missing or unknown:
            raise AdapterError(f"{part}.fields: missing {missing}, unknown {unknown}")
        for path in [section.get("items", ""), *fields.values()]:
            if not isinstance(path, str) or (path and not path.startswith("/")):
                raise AdapterError(f"{part}: {path!r} isn't a JSON pointer")
    results = config.get("results")
    if results is not None:
        if not isinstance(results, dict) or not isinstance(results.get("fields") or {}, dict):
            raise AdapterError("results is an object with a fields object")
        if results.get("method", "POST") not in ("POST", "PUT", "PATCH"):
            raise AdapterError("results.method is POST, PUT or PATCH")
        if not str(results.get("path") or "").startswith("/"):
            raise AdapterError("results.path must start with /")
        unknown = [v for v in (results.get("fields") or {}).values() if v not in RESULT_FIELDS]
        if unknown:
            raise AdapterError(f"results.fields name unknown values: {unknown}")
    return {**config, "auth": auth}


class CustomRestAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        token = str(secrets.get("token") or "")
        if not token:
            raise AdapterError("The ATS token is missing", "settings")
        auth = self._config["auth"]
        header = "Authorization" if auth["scheme"] == "bearer" else str(auth["header"])
        value = f"Bearer {token}" if auth["scheme"] == "bearer" else token
        self._http = http
        self._headers = {header: value, "Accept": "application/json"}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get_items(self, path: str, items: str) -> list[Any]:
        found = pointer(await self._http.get_json(path, self._headers), items)
        if not isinstance(found, list):
            raise AdapterError(f"The answer to {path} has no list at {items or '/'}")
        return found

    def probes(self) -> list[Probe]:
        first: list[ExternalJob] = []

        async def jobs() -> Probed:
            items = await self._job_items()
            first.extend(self._read_jobs(items)[:1])
            if items and not first:
                raise AdapterError(
                    f"{len(items)} jobs came, but none has an id and a title "
                    "where the mapping looks"
                )
            return "ok" if first else "empty"

        async def applications() -> Probed:
            if not first:
                return "skip"  # its address needs a job
            items = await self._candidate_items(first[0])
            if items and not self._read_candidates(items):
                raise AdapterError(
                    f"{len(items)} applications came, but none has its ids and a name "
                    "where the mapping looks"
                )
            return "ok" if items else "empty"

        return [("jobs", jobs), ("applications", applications)]

    async def _job_items(self) -> list[Any]:
        section = self._config["jobs"]
        return await self._get_items(section["path"], section.get("items", ""))

    async def jobs(self) -> list[ExternalJob]:
        return self._read_jobs(await self._job_items())

    def _read_jobs(self, items: list[Any]) -> list[ExternalJob]:
        section = self._config["jobs"]
        fields, closed = (
            section["fields"],
            {str(v).lower() for v in section.get("closed_values", [])},
        )
        jobs: list[ExternalJob] = []
        for item in items:
            external_id, title = (
                _text(pointer(item, fields["external_id"])),
                _text(pointer(item, fields["title"])),
            )
            if not external_id or not title:
                continue
            state = _text(pointer(item, fields["state"])) if fields.get("state") else None
            jobs.append(
                ExternalJob(
                    external_id=external_id,
                    title=title,
                    location=_text(pointer(item, fields["location"]))
                    if fields.get("location")
                    else None,
                    description=_text(pointer(item, fields["description"]))
                    if fields.get("description")
                    else None,
                    state="closed" if state and state.lower() in closed else "open",
                )
            )
        return jobs

    async def _candidate_items(self, job: ExternalJob) -> list[Any]:
        section = self._config["candidates"]
        path = section["path"].replace("{job_id}", quote(job.external_id, safe=""))
        return await self._get_items(path, section.get("items", ""))

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        return self._read_candidates(await self._candidate_items(job))

    def _read_candidates(self, items: list[Any]) -> list[ExternalCandidate]:
        fields = self._config["candidates"]["fields"]
        found: list[ExternalCandidate] = []
        for item in items:
            values = {name: _text(pointer(item, p)) for name, p in fields.items()}
            if (
                not values.get("application_external_id")
                or not values.get("external_id")
                or not values.get("name")
            ):
                continue
            found.append(
                ExternalCandidate(
                    external_id=str(values["external_id"]),
                    application_external_id=str(values["application_external_id"]),
                    name=str(values["name"]),
                    email=values.get("email"),
                    phone=values.get("phone"),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        section = self._config.get("results")
        if section is None:
            return False
        neutral: dict[str, Any] = {
            "application_external_id": result.application_external_id,
            "candidate_external_id": result.candidate_external_id,
            "interview_id": str(result.interview_id),
            "evaluation_id": str(result.evaluation_id),
            "overall_score": result.overall_score,
            "communication_score": result.communication_score,
            "hiring_status": result.hiring_status,
            "completed_at": result.completed_at.isoformat() if result.completed_at else None,
            "skills": result.skills,
            "withheld_reason": result.withheld_reason,
        }
        fields = section.get("fields") or {name: name for name in RESULT_FIELDS}
        body = {key: neutral[value] for key, value in fields.items()}
        path = section["path"].replace(
            "{application_id}", quote(result.application_external_id, safe="")
        )
        await self._http.send_json(section.get("method", "POST"), path, body, self._headers)
        return True
