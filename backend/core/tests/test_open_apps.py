"""The server decides whether an interview may start with other apps open (C8-29, owner
2026-12-07): a development server lets it, so testing doesn't mean closing Docker and VS Code; a
production server never does."""

import pytest

from hirevion_core.interview_session.open_apps import OpenAppsSettings, open_apps_policy


def policy(environment: str, setting: str | None = None) -> str:
    return open_apps_policy(
        OpenAppsSettings(environment=environment, interview_open_apps=setting)  # type: ignore[arg-type]
    )


def test_development_and_test_servers_allow_open_apps_by_default() -> None:
    assert policy("development") == "allow"
    assert policy("test") == "allow"


def test_any_other_server_is_strict_unless_told() -> None:
    assert policy("staging") == "close"
    assert policy("staging", "allow") == "allow"
    assert policy("development", "close") == "close"


def test_production_is_always_strict() -> None:
    assert policy("production") == "close"
    assert policy("production", "allow") == "close"


def test_the_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HV_ENVIRONMENT", "staging")
    monkeypatch.setenv("HV_INTERVIEW_OPEN_APPS", "allow")
    assert open_apps_policy(OpenAppsSettings()) == "allow"
    monkeypatch.setenv("HV_ENVIRONMENT", "production")
    assert open_apps_policy(OpenAppsSettings()) == "close"


def test_an_empty_setting_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example` lists it empty; `hv env-sync` copies it so."""
    monkeypatch.setenv("HV_ENVIRONMENT", "development")
    monkeypatch.setenv("HV_INTERVIEW_OPEN_APPS", "")
    assert open_apps_policy(OpenAppsSettings()) == "allow"
