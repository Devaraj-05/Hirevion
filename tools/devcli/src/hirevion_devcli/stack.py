"""Docker Compose command lines for the local stack."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

PROJECT_NAME = "hirevion"
COMPOSE_FILE = Path("infrastructure/local/compose.yaml")
DEFAULT_PROFILES: tuple[str, ...] = ("core", "edge", "media")
OBS_PROFILE = "obs"
# A local identity provider (Keycloak) for single sign-on (ADR-0087); never deployed.
SSO_PROFILE = "sso"
# The scheduled backups (ADR-0139): a container of their own, started by `hv backups start`.
BACKUP_PROFILE = "backup"
OPTIONAL_PROFILES: tuple[str, ...] = (OBS_PROFILE, SSO_PROFILE, BACKUP_PROFILE)
ALL_PROFILES: tuple[str, ...] = (*DEFAULT_PROFILES, *OPTIONAL_PROFILES)


def select_profiles(include_obs: bool, include_sso: bool = False) -> list[str]:
    return [
        *DEFAULT_PROFILES,
        *((OBS_PROFILE,) if include_obs else ()),
        *((SSO_PROFILE,) if include_sso else ()),
    ]


def compose_command(repo_root: Path, profiles: Sequence[str], *args: str) -> list[str]:
    command = [
        "docker",
        "compose",
        "--project-name",
        PROJECT_NAME,
        "--env-file",
        str(repo_root / ".env"),
        "--file",
        str(repo_root / COMPOSE_FILE),
    ]
    for profile in profiles:
        command += ["--profile", profile]
    return [*command, *args]
