"""`hv identity-e2e`: single sign-on and provisioning against real identity servers (D4, ADR-0135).

It needs Docker, the browsers Playwright uses, and nothing else: no `.env`, no running stack. It
starts everything for itself, each part in a container named `hv-audit-sso-*` or as a process
of its own, on ports the local stack doesn't use, with secrets made for the run, and removes all
of it at the end, also when it fails.

- **sign-in**: Keycloak, with a clock the tests can move, as an OpenID Connect and a SAML 2.0
  provider (recruitment-platform/e2e/identity/sign-in*.spec.ts).
- **provisioning**: authentik, which pushes people and groups to our SCIM service as they change
  there, and signs them in (provisioning.spec.ts).

One after the other, so that only one identity server needs memory at a time.
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

import httpx
from pydantic import SecretStr

from hirevion_core.db.migrate import migrate
from hirevion_core.db.session import create_database
from hirevion_core.identity.bootstrap import SEED_SSO_DOMAIN, create_super_admin, seed_identity
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.models import VerifiedDomain

from .envfile import generate_local_secrets
from .throwaway import (
    Docker,
    StackError,
    Stores,
    answers,
    clean_up,
    core_settings,
    must,
    psql,
    run_docker,
    start_stores,
    stop,
    wait_until,
)

POSTGRES_PORT = 5463
VALKEY_PORT = 6463
STORES = Stores("hv-audit-sso", POSTGRES_PORT, VALKEY_PORT)
NETWORK = STORES.network
KEYCLOAK = "hv-audit-sso-keycloak"
AUTHENTIK = "hv-audit-sso-authentik"

KEYCLOAK_PORT = 8190
AUTHENTIK_PORT = 9190
API_PORT = 8063
API_URL = f"http://127.0.0.1:{API_PORT}"
KEYCLOAK_URL = f"http://127.0.0.1:{KEYCLOAK_PORT}"
AUTHENTIK_URL = f"http://127.0.0.1:{AUTHENTIK_PORT}"
# The browser suite's gateway: the origin the local realm's redirect addresses name.
WEB_ORIGIN = "http://app.hirevion.localhost:3100"

REALM = Path("infrastructure/local/keycloak/hirevion-dev-realm.json")
KEYCLOAK_BUILD = Path("infrastructure/testing/identity")
KEYCLOAK_IMAGE = "hv-audit-sso-keycloak:local"
# Its SCIM provider pushes in real time, and it has both halves of what Entra ID and Okta do.
AUTHENTIK_IMAGE = (
    "ghcr.io/goauthentik/server:2026.11.1"
    "@sha256:14657b22a2a406c7f33bf4884c6bef5ae69ac328fd9e8df183adccd9b28f1c9d"
)
LOGS = Path(".ci-local/identity-e2e")
CONFIG = "playwright.identity.config.ts"
SUITES = ("sign-in", "provisioning")
# In the provider's domain, but another organisation's account: single sign-on must not reach it.
ELSEWHERE = f"works.elsewhere@{SEED_SSO_DOMAIN}"


def new_secrets() -> dict[str, str]:
    """Every secret of this run."""
    return {
        **generate_local_secrets(),
        "HV_IDENTITY_KEYCLOAK_PASSWORD": secrets.token_urlsafe(24),
        "HV_IDENTITY_AUTHENTIK_TOKEN": secrets.token_urlsafe(32),
        "AUTHENTIK_SECRET_KEY": secrets.token_urlsafe(48),
    }


def identity_settings(values: Mapping[str, str]) -> IdentitySettings:
    return IdentitySettings(
        _env_file=None,  # type: ignore[call-arg]
        mfa_key=SecretStr(values["HV_MFA_KEY"]),
        sso_key=SecretStr(values["HV_SSO_KEY"]),
        sso_allow_private=True,
        hibp_enabled=False,
    )


def api_environment(base: Mapping[str, str], values: Mapping[str, str]) -> dict[str, str]:
    """The API's environment. Each value is set here, because a developer's own `.env` would
    fill in whatever is missing."""
    core = core_settings(values, STORES)
    generated = {name: values[name] for name in generate_local_secrets()}
    return {
        **base,
        **generated,
        "HV_ENVIRONMENT": "development",
        "POSTGRES_HOST": core.postgres_host,
        "POSTGRES_PORT": str(core.postgres_port),
        "POSTGRES_DB": core.postgres_db,
        "POSTGRES_USER": core.postgres_user,
        "VALKEY_HOST": core.valkey_host,
        "VALKEY_PORT": str(core.valkey_port),
        # Azurite isn't started: nothing here stores a file.
        "AZURE_STORAGE_ACCOUNT": "devstoreaccount1",
        "AZURE_STORAGE_ENDPOINT": "http://127.0.0.1:9/devstoreaccount1",
        "HV_WEB_ORIGIN": "https://app.hirevion.localhost",
        "HV_API_ALLOWED_ORIGINS": WEB_ORIGIN,
        "HV_API_RUN_WORKERS": "false",
        "HV_AI_PROFILE": "mock",
        "HV_HIBP_ENABLED": "false",
        "HV_SSO_ALLOW_PRIVATE": "true",
        "HV_SSO_EXTRA_ORIGINS": WEB_ORIGIN,
        "HV_SAML_SP_ENTITY_ID": "",
        # The shortest a sign-in may take at the provider: one test waits for it to run out.
        "HV_SSO_FLOW_MINUTES": "1",
    }


def playwright_command(pnpm: str, suite: str, *, grep: str | None) -> list[str]:
    command = [pnpm, "--filter", "@hirevion/recruitment-platform", "exec", "playwright", "test"]
    command += ["--config", CONFIG, "--project", suite]
    return command + (["--grep", grep] if grep else [])


def _start_keycloak(values: Mapping[str, str], docker: Docker) -> None:
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", KEYCLOAK),
            *("--publish", f"127.0.0.1:{KEYCLOAK_PORT}:{KEYCLOAK_PORT}"),
            *("--cpus", "2", "--memory", "1200m"),
            *("--env", "KC_BOOTSTRAP_ADMIN_USERNAME=admin"),
            *("--env", f"KC_BOOTSTRAP_ADMIN_PASSWORD={values['HV_IDENTITY_KEYCLOAK_PASSWORD']}"),
            *("--env", "JAVA_OPTS_KC_HEAP=-Xms128m -Xmx512m"),
            KEYCLOAK_IMAGE,
            # The browser and the API both reach it here, so the issuer is the same for both.
            *(f"--http-port={KEYCLOAK_PORT}", f"--hostname={KEYCLOAK_URL}"),
        ],
        "Keycloak didn't start",
    )


def import_realm(root: Path, password: str) -> None:
    """The local stack's realm (infrastructure/local/keycloak), through Keycloak's admin API."""
    realm = json.loads((root / REALM).read_text(encoding="utf-8"))
    with httpx.Client(base_url=KEYCLOAK_URL, timeout=60, trust_env=False) as client:
        token = client.post(
            "/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": "admin",
                "password": password,
            },
        )
        token.raise_for_status()
        made = client.post(
            "/admin/realms",
            json=realm,
            headers={"Authorization": f"Bearer {token.json()['access_token']}"},
        )
        made.raise_for_status()


async def _prepare_database(values: Mapping[str, str]) -> None:
    """The schema, one development account per role, and the provider's email domain, with one
    address in it that another organisation has. The tests make the connection, as an admin."""
    core, identity = core_settings(values, STORES), identity_settings(values)
    await migrate(core)
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        seeded = await seed_identity(
            admin,
            db,
            password=values["HV_SEED_PASSWORD"],
            environment="development",
            settings=identity,
        )
        await create_super_admin(db, email=ELSEWHERE, name="Works Elsewhere", settings=identity)
        async with db.tenant(seeded.organization_id) as session:
            # A `.test` domain has no DNS to prove it with.
            session.add(
                VerifiedDomain(
                    organization_id=seeded.organization_id,
                    domain=SEED_SSO_DOMAIN,
                    verification_token=secrets.token_urlsafe(24),
                    verified_at=datetime.now(UTC),
                )
            )
    finally:
        await db.dispose()
        await admin.dispose()


def _start_authentik(values: Mapping[str, str], docker: Docker) -> None:
    psql(docker, STORES, "CREATE DATABASE authentik")
    settings = {
        "AUTHENTIK_POSTGRESQL__HOST": STORES.postgres,
        "AUTHENTIK_POSTGRESQL__NAME": "authentik",
        "AUTHENTIK_POSTGRESQL__USER": "hirevion",
        "AUTHENTIK_POSTGRESQL__PASSWORD": values["POSTGRES_PASSWORD"],
        "AUTHENTIK_SECRET_KEY": values["AUTHENTIK_SECRET_KEY"],
        # It doesn't start without knowing its own address.
        "AUTHENTIK_WEB__BASE_URL": AUTHENTIK_URL,
        "AUTHENTIK_BOOTSTRAP_PASSWORD": values["HV_IDENTITY_KEYCLOAK_PASSWORD"],
        "AUTHENTIK_BOOTSTRAP_TOKEN": values["HV_IDENTITY_AUTHENTIK_TOKEN"],
        # It tells nobody that it runs.
        "AUTHENTIK_DISABLE_UPDATE_CHECK": "true",
        "AUTHENTIK_DISABLE_STARTUP_ANALYTICS": "true",
        "AUTHENTIK_ERROR_REPORTING__ENABLED": "false",
        "AUTHENTIK_WEB__WORKERS": "1",
        "AUTHENTIK_WORKER__PROCESSES": "1",
    }
    must(
        docker,
        [
            *("docker", "run", "--detach", "--name", AUTHENTIK, "--network", NETWORK),
            *("--publish", f"127.0.0.1:{AUTHENTIK_PORT}:9000", "--cpus", "3", "--memory", "2g"),
            # Its pushes come to the API on this PC.
            *("--add-host", "host.docker.internal:host-gateway"),
            *(part for name, value in settings.items() for part in ("--env", f"{name}={value}")),
            *(AUTHENTIK_IMAGE, "allinone"),
        ],
        "authentik didn't start",
    )


def _start_api(root: Path, values: Mapping[str, str], log: IO[bytes]) -> subprocess.Popen[bytes]:
    # On Linux a container reaches this PC through Docker's bridge, not through loopback.
    host = "0.0.0.0" if sys.platform == "linux" else "127.0.0.1"  # noqa: S104  # nosec B104
    command = [sys.executable, "-m", "uvicorn", "hirevion_api.main:app", "--host", host]
    process = subprocess.Popen(  # noqa: S603
        [*command, "--port", str(API_PORT), "--no-access-log"],
        cwd=root,
        env=api_environment(os.environ, values),
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    until = time.monotonic() + 120
    while time.monotonic() < until and process.poll() is None:
        if answers(f"{API_URL}/api/v1/health/live"):
            return process
        time.sleep(1)
    stop(process)
    raise StackError(f"The API didn't start; see {log.name}")


def suite_environment(
    base: Mapping[str, str], values: Mapping[str, str], *, build: bool
) -> dict[str, str]:
    """What the browser suite (and the web app it serves) needs to know."""
    return {
        **base,
        "HV_API_INTERNAL_URL": API_URL,
        "HV_SEED_PASSWORD": values["HV_SEED_PASSWORD"],
        "HV_IDENTITY_BUILD": "true" if build else "false",
        "HV_IDENTITY_VALKEY_CONTAINER": STORES.valkey,
        "HV_IDENTITY_KEYCLOAK_CONTAINER": KEYCLOAK,
        "HV_IDENTITY_KEYCLOAK_URL": KEYCLOAK_URL,
        "HV_IDENTITY_KEYCLOAK_PASSWORD": values["HV_IDENTITY_KEYCLOAK_PASSWORD"],
        "HV_IDENTITY_AUTHENTIK_CONTAINER": AUTHENTIK,
        "HV_IDENTITY_AUTHENTIK_URL": AUTHENTIK_URL,
        "HV_IDENTITY_AUTHENTIK_TOKEN": values["HV_IDENTITY_AUTHENTIK_TOKEN"],
        "HV_IDENTITY_SCIM_URL": f"http://host.docker.internal:{API_PORT}/api/v1/scim/v2",
        "HV_IDENTITY_ELSEWHERE": ELSEWHERE,
        # The browser's own requests stay on this PC.
        "NO_PROXY": "127.0.0.1,localhost,.localhost",
    }


def run(
    root: Path,
    *,
    only: str | None = None,
    grep: str | None = None,
    build: bool = True,
    say: Callable[[str], None] = print,
) -> int:
    """Runs the suite; the browser tests' exit code. `build` False serves the web app's last
    build."""
    docker = run_docker
    pnpm = shutil.which("pnpm")
    if shutil.which("docker") is None or pnpm is None:
        raise StackError("Docker and pnpm are needed (`uv run hv doctor` says more).")
    suites = [only] if only else list(SUITES)
    values = new_secrets()
    clean_up(docker, STORES, (AUTHENTIK, KEYCLOAK))  # what an interrupted run left
    try:
        if "sign-in" in suites:
            say("Building the test Keycloak.")
            must(
                docker,
                [
                    *("docker", "build", "--quiet", "--tag", KEYCLOAK_IMAGE, "--file"),
                    str(root / KEYCLOAK_BUILD / "keycloak.Dockerfile"),
                    str(root / KEYCLOAK_BUILD),
                ],
                "The test Keycloak couldn't be built",
            )
        say("Starting a database for this run.")
        start_stores(root, STORES, values, docker)
        asyncio.run(_prepare_database(values))
        failed = 0
        for index, suite in enumerate(suites):
            say(f"Starting {'Keycloak' if suite == 'sign-in' else 'authentik'}.")
            # The web app is built once: the second half serves the same build.
            code = _run_suite(
                root, suite, values, docker, pnpm=pnpm, grep=grep, build=build and index == 0
            )
            failed = failed or code
        return failed
    finally:
        clean_up(docker, STORES, (AUTHENTIK, KEYCLOAK))


def _run_suite(
    root: Path,
    suite: str,
    values: Mapping[str, str],
    docker: Docker,
    *,
    pnpm: str,
    grep: str | None,
    build: bool,
) -> int:
    server = KEYCLOAK if suite == "sign-in" else AUTHENTIK
    if suite == "sign-in":
        _start_keycloak(values, docker)
        up = f"{KEYCLOAK_URL}/realms/master/.well-known/openid-configuration"
        wait_until("Keycloak", lambda: answers(up), 420, docker, KEYCLOAK)
        import_realm(root, values["HV_IDENTITY_KEYCLOAK_PASSWORD"])
    else:
        _start_authentik(values, docker)
        wait_until(
            "authentik",
            lambda: answers(f"{AUTHENTIK_URL}/-/health/ready/"),
            600,
            docker,
            AUTHENTIK,
        )
    logs = root / LOGS
    logs.mkdir(parents=True, exist_ok=True)
    with (logs / f"api-{suite}.log").open("wb") as log:
        api = _start_api(root, values, log)
        try:
            return subprocess.run(  # noqa: S603
                playwright_command(pnpm, suite, grep=grep),
                check=False,
                cwd=root,
                env=suite_environment(os.environ, values, build=build),
            ).returncode
        finally:
            stop(api)
            docker(["docker", "rm", "--force", "--volumes", server])
