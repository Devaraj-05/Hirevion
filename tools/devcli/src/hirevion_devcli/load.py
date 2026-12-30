"""`hv load`: a load test of one API instance on the `mock` profile (SP-23 D7-2, ADR-0067).

It signs in once as a seeded recruiter (sign-in is rate limited per address, so many sign-ins
from one machine would measure the limiter, not the API), then `users` virtual users each send
the next request of a weighted mix of the recruiter app's reads as soon as the last one answers,
for `duration` seconds. Each route's p50/p95/p99 and errors are checked against the budget
(PRD §100: normal UI interaction under 100-200 ms; MASTER §13: p95 UI under 200 ms).

The driver is asyncio and httpx, already dependencies of the CLI: no load-test tool to install.
"""

from __future__ import annotations

import asyncio
import math
import random
import ssl
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from typing import Any, Literal

import httpx

DEFAULT_ORIGIN = "https://app.hirevion.localhost"
DEFAULT_EMAIL = "recruiter@acme.example.test"
SESSION_COOKIES = ("__Host-hv_session", "__Host-hv_csrf")


class LoadError(Exception):
    """The load test couldn't start (the API refused the sign-in, or isn't there)."""


@dataclass(frozen=True, slots=True)
class Route:
    """One request of the mix, picked in proportion to `weight`."""

    name: str
    path: str
    weight: int = 1
    method: str = "GET"
    p95_ms: float | None = None  # a report's own budget; UI reads use the run's
    paths: tuple[str, ...] = ()
    """One of these each time instead of `path`: the records found after signing in."""
    json: Mapping[str, Any] | None = None


# What a recruiter's screens read most (the dashboard, lists and the session check).
RECRUITER_READS: tuple[Route, ...] = (
    Route("session", "/api/v1/auth/session", weight=3),
    Route("dashboard", "/api/v1/dashboard", weight=2),
    Route("jobs", "/api/v1/jobs?limit=25", weight=3),
    Route("candidates", "/api/v1/candidates?limit=25", weight=3),
    Route("interviews", "/api/v1/interviews?limit=25", weight=3),
    Route("questions", "/api/v1/questions?limit=25", weight=1),
    Route("templates", "/api/v1/interview-templates", weight=1),
    # A report: the §106 KPIs in about 20 aggregate queries, so it has a report's budget.
    Route("analytics", "/api/v1/analytics", weight=1, p95_ms=500.0),
)


Mix = Literal["reads", "mixed"]
SEARCHES = ("python pune", "postgresql 8 years", "meera", "docker chennai")


def mixed(jobs: Sequence[str], candidates: Sequence[str]) -> tuple[Route, ...]:
    """A working day rather than only the lists: also the ranking, a candidate's page, searches,
    the bell in the corner, and one change in about thirty requests."""
    if not jobs or not candidates:
        raise LoadError("There are no jobs or candidates to open; run `hv load-data` first")
    return (
        *RECRUITER_READS,
        Route("job", "", weight=2, paths=tuple(f"/api/v1/jobs/{one}" for one in jobs)),
        Route(
            "ranking",
            "",
            weight=3,
            paths=tuple(f"/api/v1/jobs/{one}/screening-results?limit=25" for one in jobs),
        ),
        Route(
            "candidate",
            "",
            weight=3,
            paths=tuple(f"/api/v1/candidates/{one}/360" for one in candidates),
        ),
        *(
            Route("search", "/api/v1/candidates/search", method="POST", json={"words": words})
            for words in SEARCHES
        ),
        Route("bell", "/api/v1/notifications/unread-count", weight=3),
        Route(
            "note",
            "",
            method="POST",
            paths=tuple(f"/api/v1/candidates/{one}/notes" for one in candidates),
            json={"body": "Written by the load test."},
        ),
    )


async def _ids(client: httpx.AsyncClient, path: str, headers: Mapping[str, str]) -> list[str]:
    response = await client.get(path, headers=dict(headers))
    if response.status_code != 200:
        raise LoadError(f"{path} was refused ({response.status_code})")
    return [str(item["id"]) for item in response.json()["items"]]


def route_budgets(routes: Sequence[Route]) -> dict[str, float]:
    return {r.name: r.p95_ms for r in routes if r.p95_ms is not None}


@dataclass(frozen=True, slots=True)
class Sample:
    """One request: its route, the status (0 when it never got an answer) and its time."""

    route: str
    status: int
    ms: float

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 400


@dataclass(frozen=True, slots=True)
class RouteStats:
    count: int
    errors: int
    p50: float
    p95: float
    p99: float
    max: float
    statuses: dict[int, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "count": self.count,
            "errors": self.errors,
            "p50_ms": self.p50,
            "p95_ms": self.p95,
            "p99_ms": self.p99,
            "max_ms": self.max,
            "statuses": {str(code): n for code, n in sorted(self.statuses.items())},
        }


@dataclass(frozen=True, slots=True)
class Report:
    elapsed: float
    routes: dict[str, RouteStats] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(r.count for r in self.routes.values())

    @property
    def errors(self) -> int:
        return sum(r.errors for r in self.routes.values())

    @property
    def throughput(self) -> float:
        return self.total / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def error_rate(self) -> float:
        return self.errors / self.total if self.total else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "elapsed_s": round(self.elapsed, 3),
            "requests": self.total,
            "errors": self.errors,
            "error_rate": round(self.error_rate, 5),
            "throughput_rps": round(self.throughput, 2),
            "routes": {name: stats.as_dict() for name, stats in sorted(self.routes.items())},
        }


@dataclass(frozen=True, slots=True)
class Budget:
    """Each route's p95 (UI reads, or a route's own), and the share of requests that may fail."""

    p95_ms: float = 200.0
    max_error_rate: float = 0.01
    per_route: Mapping[str, float] = field(default_factory=dict)


def percentile(ordered: Sequence[float], q: float) -> float:
    """The nearest-rank percentile of already sorted values."""
    if not ordered:
        raise ValueError("no values")
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def summarise(samples: Sequence[Sample], elapsed: float) -> Report:
    by_route: dict[str, list[Sample]] = {}
    for sample in samples:
        by_route.setdefault(sample.route, []).append(sample)
    routes: dict[str, RouteStats] = {}
    for name, group in by_route.items():
        times = sorted(s.ms for s in group)
        routes[name] = RouteStats(
            count=len(group),
            errors=sum(not s.ok for s in group),
            p50=round(percentile(times, 50), 2),
            p95=round(percentile(times, 95), 2),
            p99=round(percentile(times, 99), 2),
            max=round(times[-1], 2),
            statuses=dict(Counter(s.status for s in group)),
        )
    return Report(elapsed=elapsed, routes=routes)


def breaches(report: Report, budget: Budget) -> list[str]:
    """What broke the budget, one line each; empty when the run is within it."""
    if report.total == 0:
        return ["no requests were made"]
    found = [
        f"{name}: p95 {stats.p95:.0f} ms is over {limit:.0f} ms"
        for name, stats in sorted(report.routes.items())
        if stats.p95 > (limit := budget.per_route.get(name, budget.p95_ms))
    ]
    if report.error_rate > budget.max_error_rate:
        found.append(
            f"error rate {report.error_rate:.2%} is over {budget.max_error_rate:.2%}"
            f" ({report.errors} of {report.total})"
        )
    return found


async def sign_in(
    client: httpx.AsyncClient, email: str, password: str, origin: str
) -> dict[str, str]:
    """Signs in and returns the headers later requests need: the session and CSRF cookies (sent
    by hand, since they are `Secure` and the API may be plain HTTP locally), the CSRF header and
    the allowed origin."""
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"origin": origin},
    )
    if response.status_code != 204:
        raise LoadError(f"The sign-in as {email} was refused ({response.status_code})")
    jar: SimpleCookie = SimpleCookie()
    for line in response.headers.get_list("set-cookie"):
        jar.load(line)
    missing = [name for name in SESSION_COOKIES if name not in jar]
    if missing:
        raise LoadError(f"The sign-in didn't set {', '.join(missing)}")
    session, csrf = (jar[name].value for name in SESSION_COOKIES)
    return {
        "cookie": f"{SESSION_COOKIES[0]}={session}; {SESSION_COOKIES[1]}={csrf}",
        "x-csrf-token": csrf,
        "origin": origin,
    }


async def run_load(
    client: httpx.AsyncClient,
    routes: Sequence[Route],
    *,
    users: int,
    duration: float,
    headers: Mapping[str, str],
    seed: int,
) -> list[Sample]:
    """`users` closed-loop virtual users, each sending its next request when the last answers.
    Each user draws its routes from its own sequence (`seed` and its number), so a seed repeats
    every user's order whatever the response times."""
    samples: list[Sample] = []
    weights = [r.weight for r in routes]
    deadline = time.perf_counter() + duration

    async def user(number: int) -> None:
        rng = random.Random(f"{seed}:{number}")  # noqa: S311 - the request order, not a secret
        while time.perf_counter() < deadline:
            route = rng.choices(routes, weights)[0]
            started = time.perf_counter()
            try:
                response = await client.request(
                    route.method,
                    rng.choice(route.paths) if route.paths else route.path,
                    headers=dict(headers),
                    json=route.json,
                )
                status = response.status_code
            except httpx.HTTPError:
                status = 0
            samples.append(Sample(route.name, status, (time.perf_counter() - started) * 1000))

    await asyncio.gather(*(user(n) for n in range(users)))
    return samples


async def load_test(
    *,
    base_url: str,
    email: str,
    password: str,
    origin: str,
    users: int,
    duration: float,
    seed: int,
    verify: bool | ssl.SSLContext = True,
    mix: Mix = "reads",
) -> Report:
    """Signs in, warms up for a second, then runs the mix and summarises it."""
    limits = httpx.Limits(max_connections=users + 1, max_keepalive_connections=users + 1)
    async with httpx.AsyncClient(
        base_url=base_url, limits=limits, timeout=30.0, verify=verify
    ) as client:
        try:
            headers = await sign_in(client, email, password, origin)
        except httpx.HTTPError as error:
            raise LoadError(
                f"The API at {base_url} didn't answer ({type(error).__name__})"
            ) from error
        routes = RECRUITER_READS
        if mix == "mixed":
            jobs = await _ids(client, "/api/v1/jobs?limit=25", headers)
            routes = mixed(jobs, await _ids(client, "/api/v1/candidates?limit=100", headers))
        # The warm-up has its own sequences, so the measured run's order depends on the seed alone.
        await run_load(client, routes, users=users, duration=1.0, headers=headers, seed=-seed - 1)
        started = time.perf_counter()
        samples = await run_load(
            client, routes, users=users, duration=duration, headers=headers, seed=seed
        )
        return summarise(samples, time.perf_counter() - started)


def limited(report: Report) -> int:
    """How many answers were 429: the limiter, not the API, was measured."""
    return sum(stats.statuses.get(429, 0) for stats in report.routes.values())
