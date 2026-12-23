"""`hv identity-e2e` (ADR-0135): what it starts, what it hands on, and that it cleans up."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_devcli import cli, identity_e2e
from hirevion_devcli.identity_e2e import (
    AUTHENTIK,
    KEYCLOAK,
    STORES,
    api_environment,
    new_secrets,
    playwright_command,
)
from hirevion_devcli.throwaway import (
    StackError,
    clean_up,
    compose_image,
    core_settings,
    last_words,
    wait_until,
)

REPO = Path(__file__).resolve().parents[3]


class FakeDocker:
    """Records the docker commands; answers success unless told otherwise."""

    def __init__(self, failing: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.failing = failing

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        failed = self.failing is not None and self.failing in command
        return subprocess.CompletedProcess(list(command), 1 if failed else 0, "", "it broke")


def test_images_are_the_ones_the_local_stack_pins() -> None:
    compose = (REPO / "infrastructure/local/compose.yaml").read_text(encoding="utf-8")
    assert compose_image(compose, "postgres").startswith("pgvector/pgvector:pg17@sha256:")
    assert compose_image(compose, "valkey").startswith("valkey/valkey:8@sha256:")
    with pytest.raises(StackError):
        compose_image(compose, "nothing-like-it")


def test_the_test_keycloak_is_the_version_the_local_stack_runs() -> None:
    compose = (REPO / "infrastructure/local/compose.yaml").read_text(encoding="utf-8")
    dockerfile = (REPO / identity_e2e.KEYCLOAK_BUILD / "keycloak.Dockerfile").read_text("utf-8")
    assert f"FROM {compose_image(compose, 'keycloak')}" in dockerfile


def test_the_api_never_takes_a_value_from_the_owners_environment() -> None:
    secrets = new_secrets()
    env = api_environment({"PATH": "/bin", "POSTGRES_HOST": "the-owners-database"}, secrets)
    core = core_settings(secrets, STORES)
    assert env["PATH"] == "/bin"
    # Its own database and Valkey, on ports the local stack doesn't use.
    assert (env["POSTGRES_HOST"], env["POSTGRES_PORT"]) == (core.postgres_host, "5463")
    assert (env["VALKEY_HOST"], env["VALKEY_PORT"]) == ("127.0.0.1", "6463")
    # Nothing it does costs money or leaves this PC.
    assert env["HV_AI_PROFILE"] == "mock"
    assert env["HV_HIBP_ENABLED"] == "false"
    assert env["HV_ENVIRONMENT"] == "development"
    # Its secrets are made for the run.
    assert env["HV_SSO_KEY"] == secrets["HV_SSO_KEY"] != new_secrets()["HV_SSO_KEY"]
    assert "HV_IDENTITY_KEYCLOAK_PASSWORD" not in env


def test_the_suite_can_run_one_half_or_the_tests_that_match() -> None:
    everything = playwright_command("pnpm", "sign-in", grep=None)
    assert everything[-2:] == ["--project", "sign-in"]
    assert "playwright.identity.config.ts" in everything
    assert playwright_command("pnpm", "provisioning", grep="leaver")[-2:] == ["--grep", "leaver"]


def test_cleaning_up_removes_only_its_own_containers() -> None:
    docker = FakeDocker()
    clean_up(docker, STORES, (AUTHENTIK, KEYCLOAK))
    removed = docker.calls[0]
    assert removed[:5] == ["docker", "rm", "--force", "--volumes", AUTHENTIK]
    assert len(removed) == 8 and all(name.startswith("hv-audit-sso-") for name in removed[4:])
    assert docker.calls[1] == ["docker", "network", "rm", identity_e2e.NETWORK]


def test_containers_are_removed_when_starting_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    docker = FakeDocker(failing="build")
    monkeypatch.setattr(identity_e2e, "run_docker", docker)
    monkeypatch.setattr(identity_e2e.shutil, "which", lambda name: name)
    with pytest.raises(StackError, match="it broke"):
        identity_e2e.run(REPO, only="sign-in")
    assert docker.calls[-1] == ["docker", "network", "rm", identity_e2e.NETWORK]


def test_the_command_says_what_went_wrong(monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(*_: object, **__: object) -> int:
        raise StackError("Docker isn't answering.")

    monkeypatch.setattr(cli, "run_identity_e2e", fails)
    result = CliRunner().invoke(cli.app, ["identity-e2e"])
    assert result.exit_code == 1
    assert "Docker isn't answering." in result.output


def test_the_command_ends_as_the_suite_did(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: dict[str, object] = {}

    def ran(root: Path, **options: object) -> int:
        asked.update(options)
        return 3

    monkeypatch.setattr(cli, "run_identity_e2e", ran)
    result = CliRunner().invoke(
        cli.app, ["identity-e2e", "--only", "provisioning", "--grep", "leaver", "--no-build"]
    )
    assert result.exit_code == 3
    assert asked == {"only": "provisioning", "grep": "leaver", "build": False}


def test_a_server_that_stops_says_what_went_wrong_in_plain_characters() -> None:
    def docker(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        told = "starting\nError: no base URL is configured\n\u2501\u2501 trace\n" + "noise\n" * 40
        return subprocess.CompletedProcess(
            list(command), 0, "false" if "inspect" in command else told, ""
        )

    with pytest.raises(StackError) as stopped:
        wait_until("authentik", lambda: False, 60, docker, "some-container")
    words = str(stopped.value)
    assert words == "authentik didn't start.\nError: no base URL is configured"
    assert last_words("\u2501\u2501 done").isascii()
