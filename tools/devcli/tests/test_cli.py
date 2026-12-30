import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner

from hirevion_core.identity.bootstrap import seed_totp_code
from hirevion_devcli import cli
from hirevion_devcli.cli import app

runner = CliRunner()


def make_repo(root: Path) -> None:
    (root / "MASTER_IMPLEMENTATION_PLAN.md").write_text("# plan\n", encoding="utf-8")
    (root / ".env.example").write_text("POSTGRES_PASSWORD=\nOPENAI_API_KEY=\n", encoding="utf-8")


def test_init_env_creates_env_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    first = runner.invoke(app, ["init-env"])
    assert first.exit_code == 0
    assert "Created .env" in first.output
    assert (tmp_path / ".env").exists()
    second = runner.invoke(app, ["init-env"])
    assert "already exists" in second.output


def test_env_sync_adds_new_keys_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_repo(tmp_path)
    (tmp_path / ".env.example").write_text("A=\nGEMINI_API_KEY=\n", encoding="utf-8")
    (tmp_path / ".env").write_text("A=mine\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    first = runner.invoke(app, ["env-sync"])
    assert first.exit_code == 0
    assert "GEMINI_API_KEY" in first.output
    assert (tmp_path / ".env").read_text(encoding="utf-8").startswith("A=mine\n")
    second = runner.invoke(app, ["env-sync"])
    assert "up to date" in second.output


def test_env_sync_requires_existing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["env-sync"]).exit_code == 1


def test_doctor_exits_nonzero_when_env_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_repo(tmp_path)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 1
    assert ".env" in result.output


def identity_repo(root: Path, env: str) -> None:
    make_repo(root)
    (root / ".env").write_text(env, encoding="utf-8")


def test_seed_identity_refuses_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    identity_repo(tmp_path, "HV_SEED_PASSWORD=a-local-seed-password\nHV_ENVIRONMENT=production\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    result = runner.invoke(app, ["seed-identity"])
    assert result.exit_code == 1
    assert "production" in result.output


def test_create_super_admin_prints_a_plain_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Playwright and CI set FORCE_COLOR; the link must still be copyable as printed. The
    # console picks its colours when it is created, as `hv` does at startup.
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setattr(cli, "console", Console())
    link = "https://app.hirevion.localhost/set-password/" + "a1-B_" * 9

    async def invite(email: str, name: str) -> str:
        return link

    monkeypatch.setattr(cli, "invite_super_admin", invite)
    result = runner.invoke(app, ["create-super-admin", "--email", "a@x.test", "--name", "A"])
    assert result.exit_code == 0
    assert link in result.output.splitlines()


def test_seed_identity_needs_a_seed_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    result = runner.invoke(app, ["seed-identity"])
    assert result.exit_code == 1
    assert "HV_SEED_PASSWORD" in result.output


def test_totp_prints_a_seeded_admins_current_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\nHV_SEED_PASSWORD=a-local-seed-password\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    address = "Org-Admin@acme.example.test"
    before = seed_totp_code("a-local-seed-password", address, datetime.now(UTC))
    result = runner.invoke(app, ["totp", address])
    after = seed_totp_code("a-local-seed-password", address, datetime.now(UTC))
    assert result.exit_code == 0, result.output
    # The step may turn while the command runs.
    assert result.output.split()[0] in {before, after}


def test_totp_is_only_for_the_seeded_admins_and_never_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\nHV_SEED_PASSWORD=a-local-seed-password\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    monkeypatch.delenv("HV_SEED_PASSWORD", raising=False)
    other = runner.invoke(app, ["totp", "someone@acme.example.test"])
    assert other.exit_code == 1 and "seeded admin" in other.output
    identity_repo(tmp_path, "HV_ENVIRONMENT=production\nHV_SEED_PASSWORD=a-local-seed-password\n")
    refused = runner.invoke(app, ["totp", "org-admin@acme.example.test"])
    assert refused.exit_code == 1 and "production" in refused.output


def sso_repo(root: Path, env: str) -> None:
    identity_repo(root, env)
    realm = Path(__file__).parents[3] / "infrastructure" / "local" / "keycloak"
    target = root / "infrastructure" / "local" / "keycloak"
    target.mkdir(parents=True)
    for file in realm.glob("*.json"):
        (target / file.name).write_text(file.read_text(encoding="utf-8"), encoding="utf-8")


def test_sso_dev_connects_the_seeded_organisation_to_the_local_keycloak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sso_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    seen: dict[str, str] = {}

    async def connect(environment: str, issuer: str, client_id: str, client_secret: str) -> str:
        seen.update(environment=environment, issuer=issuer, client_id=client_id)
        seen["secret"] = client_secret
        return "0190-connection"

    monkeypatch.setattr(cli, "connect_local_sso", connect)
    result = runner.invoke(app, ["sso-dev"])
    assert result.exit_code == 0, result.output
    assert seen == {
        "environment": "development",
        "issuer": "http://127.0.0.1:8180/realms/hirevion-dev",
        "client_id": "hirevion-web",
        "secret": "dev-only-hirevion-web-client-secret",
    }
    assert "sso.admin@acme-sso.example.test" in result.output
    assert "sso.recruiter@acme-sso.example.test" in result.output
    assert "HV_SSO_ALLOW_PRIVATE" in result.output


def test_sso_dev_saml_connects_with_keycloaks_saml_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sso_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    seen: dict[str, str] = {}

    def fetch(url: str) -> str:
        seen["url"] = url
        return "<md:EntityDescriptor/>"

    async def connect(environment: str, metadata_xml: str) -> str:
        seen.update(environment=environment, metadata=metadata_xml)
        return "0190-connection"

    monkeypatch.setattr(cli, "fetch_saml_descriptor", fetch)
    monkeypatch.setattr(cli, "connect_local_saml", connect)
    result = runner.invoke(app, ["sso-dev", "--saml"])
    assert result.exit_code == 0, result.output
    assert seen == {
        "url": "http://127.0.0.1:8180/realms/hirevion-dev/protocol/saml/descriptor",
        "environment": "development",
        "metadata": "<md:EntityDescriptor/>",
    }
    assert "SAML" in result.output and "sso.admin@acme-sso.example.test" in result.output


def test_scim_dev_issues_the_seeded_organisations_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    monkeypatch.setenv("HV_WEB_ORIGIN", "https://app.hirevion.localhost")
    seen: list[str] = []

    async def issue(environment: str) -> str:
        seen.append(environment)
        return "hv_0123456789ab_secret"

    monkeypatch.setattr(cli, "issue_local_scim_token", issue)
    result = runner.invoke(app, ["scim-dev"])
    assert result.exit_code == 0, result.output
    assert seen == ["development"]
    assert "https://app.hirevion.localhost/api/v1/scim/v2" in result.output
    assert "hv_0123456789ab_secret" in result.output


def test_scim_dev_refuses_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=production\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    result = runner.invoke(app, ["scim-dev"])
    assert result.exit_code == 1
    assert "production" in result.output


def test_the_realm_has_a_saml_client_for_our_entity_id() -> None:
    realm = json.loads(
        (
            Path(__file__).parents[3]
            / "infrastructure"
            / "local"
            / "keycloak"
            / "hirevion-dev-realm.json"
        ).read_text(encoding="utf-8")
    )
    client = next(c for c in realm["clients"] if c["protocol"] == "saml")
    assert client["clientId"] == "https://app.hirevion.localhost/api/v1/auth/sso/saml/metadata"
    assert client["attributes"]["saml.assertion.signature"] == "true"
    assert client["attributes"]["saml.client.signature"] == "false"
    assert "http://app.hirevion.localhost:3100/api/v1/auth/sso/saml/acs" in client["redirectUris"]
    mapped = {mapper["config"]["attribute.name"] for mapper in client["protocolMappers"]}
    assert {"email", "groups", "givenName", "surname"} <= mapped


def test_sso_dev_refuses_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sso_repo(tmp_path, "HV_ENVIRONMENT=production\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    result = runner.invoke(app, ["sso-dev"])
    assert result.exit_code == 1
    assert "production" in result.output


def test_reset_limits_refuses_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=production\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    result = runner.invoke(app, ["reset-limits"])
    assert result.exit_code == 1
    assert "production" in result.output


def test_reset_limits_says_how_many_it_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)

    async def reset() -> int:
        return 3

    monkeypatch.setattr(cli, "reset_rate_limits", reset)
    result = runner.invoke(app, ["reset-limits"])
    assert result.exit_code == 0
    assert "3" in result.output


def test_test_interview_gives_the_same_login_with_a_new_interview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The owner, 2026-12-03: one username and password for every test run.
    identity_repo(tmp_path, "HV_ENVIRONMENT=development\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    seeded: list[dict[str, object]] = []

    async def seed(**options: object) -> str:
        seeded.append(options)
        return f"01a23c61-0000-7000-8000-00000000000{len(seeded)}"

    monkeypatch.setattr(cli, "seed_test_interview", seed)
    first = runner.invoke(app, ["test-interview"])
    second = runner.invoke(app, ["test-interview", "--no-coding"])
    assert first.exit_code == 0 and second.exit_code == 0
    for result in (first, second):
        assert cli.TEST_CANDIDATE_EMAIL in result.output
        assert cli.TEST_CANDIDATE_PASSWORD in result.output
    assert "00000000001" in first.output and "00000000002" in second.output
    assert [options["coding"] for options in seeded] == [True, False]
    # The page for a browser (ADR-0164) only when it was asked for.
    assert "/interview/" not in first.output
    in_browser = runner.invoke(app, ["test-interview", "--browser"])
    assert in_browser.exit_code == 0
    assert "https://candidate.hirevion.localhost/interview/" in in_browser.output
    assert [options["browser"] for options in seeded] == [False, False, True]


def test_test_interview_refuses_production(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    identity_repo(tmp_path, "HV_ENVIRONMENT=production\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    result = runner.invoke(app, ["test-interview"])
    assert result.exit_code == 1
    assert "production" in result.output


def test_a_releases_fingerprint_is_the_installed_programs(tmp_path: Path) -> None:
    program = tmp_path / "AI-Interview.exe"
    program.write_bytes(b"abc")
    told = runner.invoke(app, ["release-fingerprint", str(program)])
    assert told.exit_code == 0
    # The SHA-256 of "abc", FIPS 180-2's own example.
    assert told.output.strip() == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )
    installer = tmp_path / "Hirevion_1.0.0_x64-setup.exe"
    installer.write_bytes(b"abc")
    refused = runner.invoke(app, ["release-fingerprint", str(installer)])
    assert refused.exit_code == 1
    assert "installer" in refused.output
