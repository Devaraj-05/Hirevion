"""Whether an interview may start with other apps open (C8-29, ADR-0088; owner 2026-12-07).

The desktop asks the candidate to close every running app before Start (C8-17, ADR-0074). The
server decides how strict that is, and tells the desktop in the briefing (`open_apps`):
- `close`: Start waits until the apps are closed;
- `allow`: the candidate may go on with apps open (a test server, where closing Docker and VS Code
  isn't practical). Everything running is still recorded.

A production server is always strict, whatever `HV_INTERVIEW_OPEN_APPS` says.
"""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from hirevion_core.settings import repo_env_file

OpenApps = Literal["close", "allow"]
LENIENT_ENVIRONMENTS = frozenset({"development", "test"})


class OpenAppsSettings(BaseSettings):
    # An empty value (as `.env.example` lists it) is unset.
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", env_ignore_empty=True)

    interview_open_apps: OpenApps | None = None
    """`HV_INTERVIEW_OPEN_APPS`: `allow` or `close`; unset, development and test servers allow
    and any other closes."""
    environment: str = "development"


def load_open_apps_settings() -> OpenAppsSettings:
    return OpenAppsSettings(_env_file=repo_env_file())  # type: ignore[call-arg]


def open_apps_policy(settings: OpenAppsSettings) -> OpenApps:
    if settings.environment == "production":
        return "close"
    if settings.interview_open_apps is not None:
        return settings.interview_open_apps
    return "allow" if settings.environment in LENIENT_ENVIRONMENTS else "close"
