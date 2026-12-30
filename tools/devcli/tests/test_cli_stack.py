import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_devcli import cli
from hirevion_devcli.checks import CheckResult
from hirevion_devcli.stack import ALL_PROFILES, compose_command
from hirevion_devcli.trust import LOCAL_CA_PATH, export_ca_command, trust_ca_command

runner = CliRunner()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (tmp_path / ".env").write_text("POSTGRES_USER=hirevion\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return Path.cwd().resolve()


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    recorded: list[list[str]] = []

    def fake_run(command: list[str]) -> int:
        recorded.append(command)
        return 0

    monkeypatch.setattr(cli, "_run_stream", fake_run)
    return recorded


def test_up_starts_default_profiles_and_waits(repo: Path, calls: list[list[str]]) -> None:
    result = runner.invoke(cli.app, ["up"])
    assert result.exit_code == 0
    assert calls == [
        compose_command(
            repo,
            ["core", "edge", "media"],
            "up",
            "--detach",
            "--wait",
            "--wait-timeout",
            "600",
            "--remove-orphans",
        )
    ]


def test_up_with_obs_adds_the_obs_profile(repo: Path, calls: list[list[str]]) -> None:
    assert runner.invoke(cli.app, ["up", "--obs"]).exit_code == 0
    assert "obs" in calls[0]


def test_up_with_sso_adds_the_keycloak_profile(repo: Path, calls: list[list[str]]) -> None:
    assert runner.invoke(cli.app, ["up", "--sso"]).exit_code == 0
    assert "sso" in calls[0]
    assert "obs" not in calls[0]


def test_up_requires_env(repo: Path, calls: list[list[str]]) -> None:
    (repo / ".env").unlink()
    assert runner.invoke(cli.app, ["up"]).exit_code == 1
    assert calls == []


def test_down_stops_every_profile(repo: Path, calls: list[list[str]]) -> None:
    assert runner.invoke(cli.app, ["down"]).exit_code == 0
    assert calls == [compose_command(repo, ALL_PROFILES, "down")]


def test_reset_needs_confirmation(repo: Path, calls: list[list[str]]) -> None:
    assert runner.invoke(cli.app, ["reset"], input="n\n").exit_code == 1
    assert calls == []
    assert runner.invoke(cli.app, ["reset", "--yes"]).exit_code == 0
    assert calls == [compose_command(repo, ALL_PROFILES, "down", "--volumes")]


def test_trust_ca_exports_then_trusts(repo: Path, calls: list[list[str]]) -> None:
    assert runner.invoke(cli.app, ["trust-ca"]).exit_code == 0
    assert calls == [export_ca_command(repo), trust_ca_command(repo / LOCAL_CA_PATH)]


def test_smoke_exit_code_follows_results(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def ok(*args: object, **kwargs: object) -> list[CheckResult]:
        return [CheckResult("postgres", "ok", "fine")]

    def failing(*args: object, **kwargs: object) -> list[CheckResult]:
        return [CheckResult("postgres", "fail", "down")]

    monkeypatch.setattr(cli, "run_smoke", ok)
    assert runner.invoke(cli.app, ["smoke"]).exit_code == 0
    monkeypatch.setattr(cli, "run_smoke", failing)
    assert runner.invoke(cli.app, ["smoke"]).exit_code == 1


def test_api_runs_uvicorn_on_localhost(repo: Path, calls: list[list[str]]) -> None:
    serve = [sys.executable, "-m", "uvicorn", "hirevion_api.main:app", "--host", "127.0.0.1"]
    assert runner.invoke(cli.app, ["api"]).exit_code == 0
    assert runner.invoke(cli.app, ["api", "--port", "9000", "--no-reload"]).exit_code == 0
    assert calls == [
        [
            *serve,
            "--port",
            "8000",
            "--no-access-log",
            "--reload",
            "--reload-dir",
            str(repo / "backend"),
        ],
        [*serve, "--port", "9000", "--no-access-log"],
    ]


def test_openapi_writes_or_checks_the_committed_document(
    repo: Path, calls: list[list[str]]
) -> None:
    (repo / ".env").unlink()  # the document needs no secrets, so no .env either
    document = str(repo / "packages" / "api-client" / "openapi.json")
    assert runner.invoke(cli.app, ["openapi"]).exit_code == 0
    assert runner.invoke(cli.app, ["openapi", "--check"]).exit_code == 0
    assert calls == [
        [sys.executable, "-m", "hirevion_api.openapi", document],
        [sys.executable, "-m", "hirevion_api.openapi", document, "--check"],
    ]


def test_storage_init_prepares_storage_for_the_web_origins(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prepared: list[tuple[object, list[str]]] = []
    settings = object()

    async def fake_ensure(given: object, origins: list[str]) -> None:
        prepared.append((given, list(origins)))

    monkeypatch.setattr(cli, "load_storage_settings", lambda: settings)
    monkeypatch.setattr(cli, "ensure_storage", fake_ensure)
    assert runner.invoke(cli.app, ["storage-init"]).exit_code == 0
    assert prepared == [
        (
            settings,
            [
                "https://app.hirevion.localhost",
                "https://candidate.hirevion.localhost",
                "https://eye.hirevion.localhost",
                "http://candidate.hirevion.localhost:3100",
            ],
        )
    ]


def test_migrate_runs_the_core_migration(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    migrated: list[tuple[object, str | None]] = []
    settings = object()

    async def fake_migrate(given: object, database: str | None = None) -> None:
        migrated.append((given, database))

    monkeypatch.setattr(cli, "load_core_settings", lambda: settings)
    monkeypatch.setattr(cli, "migrate_database", fake_migrate)
    assert runner.invoke(cli.app, ["migrate"]).exit_code == 0
    assert runner.invoke(cli.app, ["migrate", "--database", "hirevion_test"]).exit_code == 0
    assert migrated == [(settings, None), (settings, "hirevion_test")]


def test_migrate_explains_an_unreachable_database(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(given: object, database: str | None = None) -> None:
        raise ConnectionRefusedError("connection refused")

    monkeypatch.setattr(cli, "load_core_settings", object)
    monkeypatch.setattr(cli, "migrate_database", refused)
    result = runner.invoke(cli.app, ["migrate"])
    assert result.exit_code == 1
    assert "hv up" in result.output


def test_hosts_reports_names_that_still_fail(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "ensure_hosts", lambda *args, **kwargs: ["api.hirevion.localhost"])
    result = runner.invoke(cli.app, ["hosts"])
    assert result.exit_code == 1
    assert "api.hirevion.localhost" in result.output
    monkeypatch.setattr(cli, "ensure_hosts", lambda *args, **kwargs: [])
    assert runner.invoke(cli.app, ["hosts"]).exit_code == 0


def test_a_named_environment_needs_no_settings_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, calls: list[list[str]]
) -> None:
    """A pipeline or a throwaway stack sets everything in its environment (C9)."""
    (tmp_path / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    refused = runner.invoke(cli.app, ["api", "--no-reload"])
    assert refused.exit_code == 1 and "init-env" in refused.output
    assert calls == []
    monkeypatch.setenv("HV_ENVIRONMENT", "ci")
    assert runner.invoke(cli.app, ["api", "--no-reload"]).exit_code == 0
    assert calls[0][-3:] == ["--port", "8000", "--no-access-log"]
