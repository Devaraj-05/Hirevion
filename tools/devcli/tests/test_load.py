"""`hv load`: the API load test on the mock profile (SP-23 D7-2, ADR-0067)."""

import json
from collections import Counter
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from hirevion_devcli import cli, load
from hirevion_devcli.cli import app
from hirevion_devcli.load import (
    Budget,
    LoadError,
    Route,
    Sample,
    breaches,
    percentile,
    run_load,
    sign_in,
    summarise,
)
from hirevion_devcli.load_data import Amounts, LoadDataError, load_data, shares

ORIGIN = "https://app.hirevion.localhost"


def test_percentiles_are_nearest_rank() -> None:
    values = sorted(float(v) for v in range(1, 101))
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 95
    assert percentile(values, 99) == 99
    assert percentile(values, 100) == 100
    assert percentile([7.0], 95) == 7
    with pytest.raises(ValueError):
        percentile([], 95)


def test_a_summary_has_each_route_and_the_whole_run() -> None:
    samples = [Sample("jobs", 200, float(ms)) for ms in range(1, 101)]
    samples += [Sample("session", 200, 5.0), Sample("session", 503, 900.0)]
    report = summarise(samples, elapsed=2.0)
    jobs = report.routes["jobs"]
    assert (jobs.count, jobs.errors, jobs.p50, jobs.p95, jobs.p99) == (100, 0, 50, 95, 99)
    assert (report.routes["session"].errors, report.routes["session"].max) == (1, 900)
    assert report.total == 102 and report.errors == 1
    assert report.throughput == pytest.approx(51.0)
    assert report.error_rate == pytest.approx(1 / 102)
    as_json = report.as_dict()
    assert as_json["routes"]["jobs"]["p95_ms"] == 95 and as_json["throughput_rps"] == 51.0
    # Which statuses came back, so a limiter's 429s can't pass for slow answers.
    assert report.routes["session"].statuses == {200: 1, 503: 1}
    assert as_json["routes"]["session"]["statuses"] == {"200": 1, "503": 1}


def test_a_budget_names_each_breach() -> None:
    samples = [Sample("jobs", 200, 300.0)] * 20 + [Sample("session", 200, 10.0)] * 20
    samples.append(Sample("session", 500, 10.0))
    report = summarise(samples, elapsed=1.0)
    found = breaches(report, Budget(p95_ms=200, max_error_rate=0.01))
    assert any("jobs" in b and "p95" in b for b in found)
    assert any("error rate" in b for b in found)
    assert not any("session" in b and "p95" in b for b in found)
    assert breaches(summarise([Sample("jobs", 200, 10.0)], 1.0), Budget()) == []
    # A report route has its own, looser budget.
    reports = Budget(p95_ms=200, max_error_rate=1.0, per_route={"jobs": 400})
    assert breaches(report, reports) == []


def test_the_recruiter_mix_gives_report_routes_their_own_budget() -> None:
    budgets = load.route_budgets(load.RECRUITER_READS)
    assert budgets == {"analytics": 500.0}
    assert sum(r.weight for r in load.RECRUITER_READS) > 10
    assert breaches(summarise([], 1.0), Budget()) == ["no requests were made"]


async def test_signing_in_returns_the_cookie_and_csrf_headers_for_later_requests() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            204,
            headers=[
                ("set-cookie", "__Host-hv_session=sess-1; Path=/; Secure; HttpOnly; SameSite=lax"),
                ("set-cookie", "__Host-hv_csrf=csrf-1; Path=/; Secure; SameSite=lax"),
            ],
        )

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(answer), base_url="http://127.0.0.1:8000"
    ) as client:
        headers = await sign_in(client, "recruiter@acme.example.test", "pw" * 8, ORIGIN)
    request = seen[0]
    assert (request.method, request.url.path) == ("POST", "/api/v1/auth/login")
    assert request.headers["origin"] == ORIGIN
    assert json.loads(request.content) == {
        "email": "recruiter@acme.example.test",
        "password": "pw" * 8,
    }
    assert headers["cookie"] == "__Host-hv_session=sess-1; __Host-hv_csrf=csrf-1"
    assert headers["x-csrf-token"] == "csrf-1"
    assert headers["origin"] == ORIGIN


async def test_a_refused_sign_in_says_so_without_the_password() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": "invalid-credentials"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(refuse), base_url="http://127.0.0.1:8000"
    ) as client:
        with pytest.raises(load.LoadError) as refused:
            await sign_in(client, "recruiter@acme.example.test", "secret-password-1", ORIGIN)
    assert "401" in str(refused.value) and "secret-password-1" not in str(refused.value)


async def test_virtual_users_follow_the_mix_until_the_time_is_up() -> None:
    calls: Counter[str] = Counter()

    def answer(request: httpx.Request) -> httpx.Response:
        calls[request.url.path] += 1
        assert request.headers["cookie"] == "a=b"
        return httpx.Response(500 if request.url.path.endswith("/jobs") else 200, json={})

    routes = [
        Route("session", "/api/v1/auth/session", weight=3),
        Route("jobs", "/api/v1/jobs?limit=25", weight=1),
    ]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(answer), base_url="http://127.0.0.1:8000"
    ) as client:
        samples = await run_load(
            client,
            routes,
            users=4,
            duration=0.3,
            headers={"cookie": "a=b"},
            seed=1,
        )
    by_route = Counter(s.route for s in samples)
    assert by_route["session"] > by_route["jobs"] > 0
    assert sum(calls.values()) == len(samples)
    assert all(s.status == 500 for s in samples if s.route == "jobs")
    assert all(s.ms >= 0 for s in samples)


async def test_a_request_that_fails_to_connect_counts_as_an_error() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(broken), base_url="http://127.0.0.1:8000"
    ) as client:
        samples = await run_load(
            client,
            [Route("session", "/api/v1/auth/session")],
            users=1,
            duration=0.05,
            headers={},
            seed=1,
        )
    assert samples and all(s.status == 0 for s in samples)
    assert summarise(samples, 0.05).error_rate == 1.0


def test_the_command_reports_and_fails_on_a_breach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    (tmp_path / ".env").write_text("HV_SEED_PASSWORD=a-long-seed-password\n", encoding="utf-8")
    slow = summarise([Sample("jobs", 200, 450.0)] * 10, elapsed=1.0)
    fast = summarise([Sample("jobs", 200, 20.0)] * 10, elapsed=1.0)
    received: dict[str, object] = {}

    def fake_run(**options: object) -> load.Report:
        received.update(options)
        return slow if options["users"] == 50 else fast

    monkeypatch.setattr(cli, "run_load_test", fake_run)
    out = tmp_path / "load.json"
    runner = CliRunner()
    good = runner.invoke(app, ["load", "--users", "5", "--duration", "1", "--json", str(out)])
    assert good.exit_code == 0, good.output
    assert received["password"] == "a-long-seed-password"  # noqa: S105 - a test value
    assert "a-long-seed-password" not in good.output
    assert json.loads(out.read_text(encoding="utf-8"))["routes"]["jobs"]["p95_ms"] == 20
    bad = runner.invoke(app, ["load", "--users", "50", "--duration", "1"])
    assert bad.exit_code == 1 and "p95" in bad.output


async def test_a_seed_repeats_each_users_order() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    routes = [Route("a", "/a", weight=1), Route("b", "/b", weight=1), Route("c", "/c", weight=2)]
    orders = []
    for _ in range(2):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(answer), base_url="http://127.0.0.1:8010"
        ) as client:
            samples = await run_load(client, routes, users=1, duration=0.05, headers={}, seed=7)
        orders.append([s.route for s in samples])
    shortest = min(len(o) for o in orders)
    assert shortest > 5 and orders[0][:shortest] == orders[1][:shortest]


def test_the_command_says_when_the_limiter_answered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    (tmp_path / ".env").write_text("HV_SEED_PASSWORD=a-long-seed-password\n", encoding="utf-8")
    limited = summarise([Sample("jobs", 429, 2.0)] * 5 + [Sample("jobs", 200, 9.0)] * 5, 1.0)
    monkeypatch.setattr(cli, "run_load_test", lambda **options: limited)
    result = CliRunner().invoke(app, ["load"])
    assert result.exit_code == 1
    assert "HV_API_IP_RATE_LIMIT" in result.output


def test_a_report_path_without_a_folder_is_refused_before_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    (tmp_path / ".env").write_text("HV_SEED_PASSWORD=a-long-seed-password\n", encoding="utf-8")

    def never(**options: object) -> load.Report:
        raise AssertionError("the run started")

    monkeypatch.setattr(cli, "run_load_test", never)
    missing = tmp_path / "nowhere" / "load.json"
    result = CliRunner().invoke(app, ["load", "--json", str(missing)])
    assert result.exit_code == 1 and "no folder" in result.output


def test_an_error_rate_above_one_is_refused() -> None:
    result = CliRunner().invoke(app, ["load", "--max-error-rate", "5"])
    assert result.exit_code == 2


async def test_the_mixed_day_opens_what_it_found_and_changes_something() -> None:
    seen: set[tuple[str, str]] = set()

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/auth/login"):
            cookies = [("set-cookie", f"{name}=x; Path=/") for name in load.SESSION_COOKIES]
            return httpx.Response(204, headers=cookies)
        seen.add((request.method, path))
        if path == "/api/v1/candidates/search":
            assert json.loads(request.content)["words"] in load.SEARCHES
        return httpx.Response(200, json={"items": [{"id": path.rsplit("/", 1)[-1] + "-1"}]})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(answer), base_url="http://127.0.0.1:8010"
    ) as client:
        headers = await sign_in(client, "a@example.test", "p", ORIGIN)
        jobs = await load._ids(client, "/api/v1/jobs", headers)
        people = await load._ids(client, "/api/v1/candidates", headers)
        routes = load.mixed(jobs, people)
        assert {
            s.route
            for s in await run_load(client, routes, users=2, duration=0.4, headers=headers, seed=3)
        } == {route.name for route in routes}
    assert ("GET", "/api/v1/jobs/jobs-1/screening-results") in seen
    assert ("POST", "/api/v1/candidates/candidates-1/notes") in seen
    with pytest.raises(LoadError, match="load-data"):
        load.mixed([], people)


def test_the_load_data_is_shared_out_unevenly_and_completely() -> None:
    for total, organizations in ((50_000, 20), (5_003, 20), (100, 1), (100, 2), (101, 7)):
        parts = shares(total, organizations)
        assert sum(parts) == total and len(parts) == organizations
        assert parts == sorted(parts, reverse=True)
    assert shares(50_000, 20)[:3] == [15_000, 7_500, 1_528]


async def test_made_up_data_never_goes_into_production() -> None:
    with pytest.raises(LoadDataError, match="production"):
        await load_data(Amounts(), "production")
    with pytest.raises(LoadDataError, match="more interviews"):
        await load_data(Amounts(candidates=10, interviews=11), "development")
