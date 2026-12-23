"""iCIMS, through its Search and Workflows APIs (ADR-0065).

Documented at https://developer-community.icims.com (Applicant Tracking):
- Base: `https://api.icims.com/customers/{customerId}`.
- Auth: HTTP Basic with an integration user (a member of the Integration User group). iCIMS calls
  this its legacy sign-in; its newer one (OAuth) is described to its partners only.
- Search API: `POST /search/{profile}` with `{"filters": [{name, value: [...], operator}],
  "operator": "&"}` answers `{"searchResults": [{"id": …}]}`, at most 1,000 per call; the next
  page asks for ids greater than the last one (`job.id` / `applicantworkflow.id` > n).
- `GET /jobs/{id}?fields=jobtitle,joblocation,folder`: the job's title, location and folder
  (a "Closed" folder means closed).
- `POST /search/applicantworkflows` filtered by `applicantworkflow.job.id`, then
  `GET /applicantworkflows/{id}` (`associatedprofile.id`, and `status`: rejected, withdrawn or
  declined ones are skipped, renameable as `skip_statuses`) and
  `GET /people/{id}?fields=firstname,lastname,email,phones`.
iCIMS has no bulk read for these, so a job's applicants are read one by one (429s are retried
after their wait). Results aren't written back until certified.
"""

from __future__ import annotations

from typing import Any

from hirevion_core.integrations.adapters.common import (
    basic,
    digits,
    first_value,
    full_name,
    guard_pages,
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

PROVIDER = "icims"
SECRETS = ("username", "password")
DEFAULT_BASE = "https://api.icims.com"
SEARCH_PAGE = 1000
MAX_IDS = 20_000  # the same cap as other listings (ADR-0065)


def validate_config(config: dict[str, Any]) -> dict[str, Any]:
    customer = required(config, "customer_id", "the iCIMS customer id")
    if not digits(customer):
        raise AdapterError("customer_id is iCIMS's numeric customer id")
    base = text(config.get("base_url")) or DEFAULT_BASE
    check_shape(base, allow_private=True)
    skip = config.get("skip_statuses", ["rejected", "withdrawn", "declined"])
    if not isinstance(skip, list) or not all(isinstance(v, str) for v in skip):
        raise AdapterError("skip_statuses is a list of strings")
    # The host only: the customer path is added per request, so checking again changes nothing.
    return {
        "base_url": base.rstrip("/"),
        "customer_id": customer,
        "skip_statuses": [v.lower() for v in skip],
    }


def _value(field: Any) -> str | None:
    if isinstance(field, dict):
        return text(field.get("value")) or text(field.get("formattedvalue"))
    if isinstance(field, list) and field:
        return _value(field[0])
    return text(field)


class IcimsAdapter:
    provider = PROVIDER

    def __init__(self, config: dict[str, Any], secrets: dict[str, Any], http: HttpClient) -> None:
        self._config = validate_config(config)
        self._headers = {
            "Authorization": basic(
                required(secrets, "username", "the integration user"),
                required(secrets, "password", "the password"),
            ),
            "Accept": "application/json",
        }
        self._http = http
        self._prefix = f"/customers/{self._config['customer_id']}"

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _search(self, profile: str, filters: list[dict[str, Any]]) -> list[str]:
        """Every id a search finds, paging by id."""
        ids: list[str] = []
        last = 0
        for page in range(1_000_000):
            guard_pages(page, profile)
            found, full = await self._search_after(profile, filters, last)
            new = [i for i in found if i > last]
            ids.extend(str(i) for i in new)
            if len(ids) > MAX_IDS:
                raise AdapterError(f"/search/{profile}: more than {MAX_IDS} results; stopping")
            if not full or not new:
                return ids
            last = new[-1]
        return ids

    async def _search_after(
        self, profile: str, filters: list[dict[str, Any]], last: int
    ) -> tuple[list[int], bool]:
        """One search: the ids above `last`, in order, and whether there may be more."""
        after = {"name": f"{profile.rstrip('s')}.id", "value": [str(last)], "operator": ">"}
        answer = await self._http.post_json(
            f"{self._prefix}/search/{profile}",
            {"filters": [*filters, after], "operator": "&"},
            self._headers,
        )
        results = answer.get("searchResults") if isinstance(answer, dict) else None
        if not isinstance(results, list):
            raise AdapterError(f"POST /search/{profile}: expected searchResults")
        ids = {
            int(r["id"]) for r in results if isinstance(r, dict) and digits(str(r.get("id", "")))
        }
        return sorted(ids), len(results) >= SEARCH_PAGE

    def probes(self) -> list[Probe]:
        workflows: list[int] = []

        async def jobs() -> Probed:
            found, _ = await self._search_after("jobs", [], 0)
            if found:
                await self._http.get_json(
                    query(f"{self._prefix}/jobs/{found[0]}", fields="jobtitle"), self._headers
                )
            return probed(found)

        async def applications() -> Probed:
            found, _ = await self._search_after("applicantworkflows", [], 0)
            workflows.extend(found[:1])
            return probed(found)

        async def people() -> Probed:
            person = await self._person_of(str(workflows[0])) if workflows else None
            if not person:
                return "skip"  # nobody to read yet
            await self._http.get_json(
                query(f"{self._prefix}/people/{segment(person)}", fields="firstname"),
                self._headers,
            )
            return "ok"

        return [("jobs", jobs), ("applications", applications), ("candidates", people)]

    async def _person_of(self, workflow_id: str) -> str | None:
        """The person of an applicant workflow that is still going on."""
        workflow = await self._http.get_json(
            f"{self._prefix}/applicantworkflows/{segment(workflow_id)}", self._headers
        )
        if not isinstance(workflow, dict):
            return None
        status = (_value(workflow.get("status")) or "").lower()
        if any(word in status for word in self._config["skip_statuses"]):
            return None
        profile = workflow.get("associatedprofile")
        return text(profile.get("id")) if isinstance(profile, dict) else None

    async def jobs(self) -> list[ExternalJob]:
        jobs: list[ExternalJob] = []
        for job_id in await self._search("jobs", []):
            job = await self._http.get_json(
                query(
                    f"{self._prefix}/jobs/{segment(job_id)}", fields="jobtitle,joblocation,folder"
                ),
                self._headers,
            )
            if not isinstance(job, dict):
                continue
            title = text(job.get("jobtitle"))
            if not title:
                continue
            folder = (_value(job.get("folder")) or "").lower()
            jobs.append(
                ExternalJob(
                    external_id=job_id,
                    title=title,
                    location=_value(job.get("joblocation")),
                    state="closed" if "closed" in folder else "open",
                )
            )
        return jobs

    async def candidates(self, job: ExternalJob) -> list[ExternalCandidate]:
        if not digits(job.external_id):
            return []
        workflows = await self._search(
            "applicantworkflows",
            [{"name": "applicantworkflow.job.id", "value": [job.external_id], "operator": "="}],
        )
        found: list[ExternalCandidate] = []
        for workflow_id in workflows:
            person_id = await self._person_of(workflow_id)
            if not person_id:
                continue
            person = await self._http.get_json(
                query(
                    f"{self._prefix}/people/{segment(person_id)}",
                    fields="firstname,lastname,email,phones",
                ),
                self._headers,
            )
            if not isinstance(person, dict):
                continue
            name = full_name(person.get("firstname"), person.get("lastname"))
            if not name:
                continue
            found.append(
                ExternalCandidate(
                    external_id=person_id,
                    application_external_id=workflow_id,
                    name=name,
                    email=text(person.get("email")),
                    phone=first_value(person.get("phones"), "phonenumber"),
                )
            )
        return found

    async def push_result(self, result: OutboundResult) -> bool:
        return False  # no write endpoint certified yet (ADR-0065)
