"""What the candidates' host passes on to the API for an interview taken in a browser (ADR-0164).

The page needs the interview's own routes, and nothing of the recruiters'. The list is written by
hand in two Caddyfiles, so it is compared here with the routes there are: a route added to the
interview and forgotten there would work in the app and be missing in the browser.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hirevion_api.authz import UNGUARDED

ROOT = Path(__file__).resolve().parents[3]
SITES = {
    "local": ROOT / "infrastructure" / "local" / "caddy" / "Caddyfile",
    "cloud": ROOT / "infra" / "images" / "edge" / "Caddyfile",
}
ID = "0192f0e0-0000-7000-8000-000000000001"
# The interview's routes a browser has no use for: only the app is asked what it is, and nothing
# in the page revokes a pairing.
APP_ONLY = {
    "/api/v1/interviews/{interview_id}/app-check/challenge",
    "/api/v1/interviews/{interview_id}/app-check",
    "/api/v1/third-eye/pairings/{pairing_id}/revoke",
}
SIGN_IN = {
    "/api/v1/time",
    "/api/v1/candidate-auth/me",
    "/api/v1/candidate-auth/interviews/{interview_id}/session-token",
}


def passed_on(site: str) -> re.Pattern[str]:
    found = re.findall(r"^\t\t@interview path_regexp (\S+)$", SITES[site].read_text("utf-8"), re.M)
    assert len(found) == 1, site
    return re.compile(found[0])


def called(path: str) -> str:
    return re.sub(r"\{\w+\}", ID, path)


def page_routes() -> set[str]:
    paths = {
        route.split(" ", 1)[1]: kind for route, kind in UNGUARDED.items() if "{rest" not in route
    }
    interview = {path for path, kind in paths.items() if kind == "interview"} - APP_ONLY
    browser = {path for path in paths if path.startswith("/api/v1/candidate-auth/browser/")}
    assert len(browser) == 5 and len(interview) > 20
    return interview | browser | SIGN_IN


@pytest.mark.parametrize("site", SITES)
def test_the_page_reaches_every_route_of_an_interview(site: str) -> None:
    allowed = passed_on(site)
    assert [path for path in sorted(page_routes()) if not allowed.search(called(path))] == []


@pytest.mark.parametrize("site", SITES)
def test_the_page_reaches_no_other_route(site: str) -> None:
    from hirevion_api.app import create_app

    allowed = passed_on(site)
    every = set(create_app().openapi()["paths"])
    assert len(every) > 100
    reached = {path for path in every if allowed.search(called(path))}
    assert reached - page_routes() == set()
    for path in (
        "/api/v1/candidate-auth/login",  # the app's: its answer carries the refresh token
        "/api/v1/candidate-auth/refresh",
        f"/api/v1/interviews/{ID}",
        f"/api/v1/interviews/{ID}/start/../transcript",
        f"/api/v1/interviews/{ID}/start/",
        "/api/v1/interviews/x/y/start",
        "/x/api/v1/time",
    ):
        assert not allowed.search(path), path


def test_the_cloud_passes_on_the_same_routes() -> None:
    assert passed_on("local").pattern == passed_on("cloud").pattern
