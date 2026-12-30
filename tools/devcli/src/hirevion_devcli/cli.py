"""Hirevion developer CLI. Run `uv run hv --help`."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

import aiosmtplib
import httpx
import segno
import typer
from azure.storage.blob import BlobServiceClient
from rich.console import Console
from rich.markup import escape
from rich.table import Column, Table

from hirevion_core.access.errors import Invalid, Unavailable
from hirevion_core.db.migrate import migrate as migrate_database
from hirevion_core.identity.bootstrap import (
    SEED_ORGANIZATION_NAME,
    AccountExists,
    ProductionRefused,
    seed_emails,
    seed_mfa_emails,
    seed_totp_code,
)
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.jobs.esco import (
    ATTRIBUTION,
    EscoFormatError,
    import_esco_into_database,
    read_package,
)
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.settings import load_core_settings
from hirevion_core.storage.service import ensure_storage, load_storage_settings

from . import doctor as doctor_checks
from .alert_test import COLLECTOR, MAILPIT, Inbox, listen
from .alert_test import fire as fire_alert
from .backup import (
    DEFAULT_FOLDER as BACKUP_FOLDER,
)
from .backup import (
    AzureContainer,
    BackupError,
    RestoreResult,
    Scratch,
    audit_chains,
    drill,
    drill_container,
    restore,
    take_backup,
)
from .checks import CheckResult
from .code_runner import IMAGES as CODE_IMAGES
from .code_runner import build_images, run_runner, unknown
from .domain_check import run_domain_check
from .envfile import generate_local_secrets, init_env, parse_env, sync_env
from .hosts import HOSTS_PATH, ensure_hosts
from .identity import (
    connect_local_saml,
    connect_local_sso,
    invite_super_admin,
    issue_local_scim_token,
    reset_rate_limits,
    seed,
    work,
)
from .identity_e2e import SUITES as IDENTITY_SUITES
from .identity_e2e import run as run_identity_e2e
from .livekit import (
    Grants,
    build_token,
    detect_lan_ip,
    is_lan_ip,
    parse_tunnel_url,
    phone_link,
    route_probe,
)
from .load import (
    DEFAULT_EMAIL,
    DEFAULT_ORIGIN,
    RECRUITER_READS,
    Budget,
    LoadError,
    Mix,
    Report,
    breaches,
    limited,
    load_test,
    route_budgets,
)
from .mail_check import describe_smtp, send_test_mail
from .scheduled_backups import scheduled_command
from .smoke import run_smoke
from .stack import ALL_PROFILES, compose_command, select_profiles
from .throwaway import StackError
from .trust import LOCAL_CA_PATH, export_ca_command, trust_ca_command

app = typer.Typer(help="Hirevion developer CLI.", no_args_is_help=True)

# Caddy's plain-HTTP site for tunnels (/rtc -> LiveKit, everything else -> third-eye dev server).
TUNNEL_TARGET = "http://127.0.0.1:8088"
CLOUDFLARED_INSTALL = "winget install --id Cloudflare.cloudflared"
console = Console()

_STATUS_STYLE = {
    "ok": "[green]ok[/green]",
    "warn": "[yellow]warn[/yellow]",
    "fail": "[red]FAIL[/red]",
}


def repo_root() -> Path:
    here = Path.cwd().resolve()
    for candidate in (here, *here.parents):
        if (candidate / "MASTER_IMPLEMENTATION_PLAN.md").exists():
            return candidate
    raise typer.BadParameter("Run this command inside the Hirevion repository.")


def _run_stream(command: list[str]) -> int:
    """Run a fixed command, streaming its output to the terminal (never a shell)."""
    return subprocess.run(command, check=False).returncode  # noqa: S603


def _require_env(root: Path) -> dict[str, str]:
    env_path = root / ".env"
    if not env_path.exists():
        # A pipeline or a throwaway stack that names its environment sets the rest there too.
        if os.environ.get("HV_ENVIRONMENT"):
            return {}
        console.print(".env is missing; run `uv run hv init-env` first.")
        raise typer.Exit(code=1)
    return parse_env(env_path.read_text(encoding="utf-8"))


def _print_results(title: str, results: Sequence[CheckResult]) -> None:
    table = Table(title=title)
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for result in results:
        table.add_row(result.name, _STATUS_STYLE[result.status], result.detail)
    console.print(table)


def _elevated_copy(source: Path, destination: Path) -> int:
    """Copy source over destination from an elevated PowerShell (one UAC prompt)."""
    script = source.with_suffix(".ps1")
    script.write_text(
        f"Copy-Item -LiteralPath '{source}' -Destination '{destination}' -Force\r\n"
        "ipconfig /flushdns | Out-Null\r\n",
        encoding="utf-8",
    )
    arguments = f"'-NoProfile','-ExecutionPolicy','Bypass','-File','{script}'"
    return _run_stream(
        [
            "powershell",
            "-NoProfile",
            "-Command",
            f"Start-Process powershell -Verb RunAs -Wait -ArgumentList {arguments}",
        ]
    )


@app.command("init-env")
def init_env_command() -> None:
    """Create .env from .env.example with fresh local secrets (never overwrites)."""
    root = repo_root()
    if init_env(root / ".env.example", root / ".env"):
        console.print(
            "Created .env. Add OPENROUTER_API_KEY, NEMOTRON_API_KEY and DEEPGRAM_API_KEY "
            "to it, then run `uv run hv doctor`."
        )
    else:
        console.print(".env already exists; left unchanged.")


@app.command("env-sync")
def env_sync_command() -> None:
    """Add settings that are new in .env.example to .env (existing values are kept)."""
    root = repo_root()
    env_path = root / ".env"
    if not env_path.exists():
        console.print(".env is missing; run `uv run hv init-env` first.")
        raise typer.Exit(code=1)
    new_text, added = sync_env(
        (root / ".env.example").read_text(encoding="utf-8"),
        env_path.read_text(encoding="utf-8"),
        generate_local_secrets(),
    )
    if added:
        env_path.write_text(new_text, encoding="utf-8")
        console.print("Added to .env: " + ", ".join(added))
    else:
        console.print(".env is already up to date.")


@app.command()
def doctor() -> None:
    """Check tools, Docker, hostnames, .env and the AI vendor keys."""
    results, models = doctor_checks.gather(repo_root())
    _print_results("Hirevion doctor", results)
    for provider, provider_models in models.items():
        useful = doctor_checks.summarize_models(provider_models)
        if useful:
            console.print(f"{provider} models usable by Hirevion: " + ", ".join(useful))
    if any(result.status == "fail" for result in results):
        raise typer.Exit(code=1)


@app.command("ffmpeg")
def ffmpeg_command() -> None:
    """Put a portable ffmpeg in .ci-local/ffmpeg, so recordings can be assembled and played."""
    from .ffmpeg_setup import SetupError, install

    folder = repo_root() / ".ci-local" / "ffmpeg"

    def download(url: str) -> bytes:
        console.print(f"Downloading {url}")
        with httpx.Client(follow_redirects=True, timeout=300) as client:
            return client.get(url).raise_for_status().content

    try:
        path = install(folder, download)
    except (SetupError, httpx.HTTPError) as error:
        console.print(f"[red]ffmpeg wasn't installed:[/red] {escape(str(error))}")
        raise typer.Exit(code=1) from error
    console.print(f"ffmpeg is at {path}. The media worker finds it there; no setting is needed.")


@app.command()
def up(
    obs: Annotated[bool, typer.Option("--obs", help="Also start Grafana and GlitchTip.")] = False,
    sso: Annotated[
        bool, typer.Option("--sso", help="Also start Keycloak, a local single sign-on provider.")
    ] = False,
) -> None:
    """Start the local stack and wait until every service is healthy."""
    root = repo_root()
    _require_env(root)
    command = compose_command(
        root,
        select_profiles(obs, sso),
        "up",
        "--detach",
        "--wait",
        "--wait-timeout",
        "600",
        "--remove-orphans",
    )
    raise typer.Exit(code=_run_stream(command))


@app.command()
def down() -> None:
    """Stop the local stack (data is kept)."""
    root = repo_root()
    _require_env(root)
    raise typer.Exit(code=_run_stream(compose_command(root, ALL_PROFILES, "down")))


@app.command()
def reset(
    yes: Annotated[bool, typer.Option("--yes", help="Skip the confirmation.")] = False,
) -> None:
    """Stop the local stack and delete all local data (databases, storage, mail)."""
    root = repo_root()
    _require_env(root)
    if not yes and not typer.confirm("Delete all local Hirevion data?"):
        raise typer.Exit(code=1)
    raise typer.Exit(code=_run_stream(compose_command(root, ALL_PROFILES, "down", "--volumes")))


@app.command()
def ps() -> None:
    """Show the local stack's containers and their health."""
    root = repo_root()
    _require_env(root)
    raise typer.Exit(code=_run_stream(compose_command(root, ALL_PROFILES, "ps")))


@app.command()
def logs(
    service: Annotated[str | None, typer.Argument(help="Only this service.")] = None,
) -> None:
    """Follow the local stack's logs."""
    root = repo_root()
    _require_env(root)
    args = ["logs", "--follow", "--tail", "200", *([service] if service else [])]
    raise typer.Exit(code=_run_stream(compose_command(root, ALL_PROFILES, *args)))


@app.command()
def api(
    port: Annotated[int, typer.Option(help="Port on 127.0.0.1.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Restart when backend code changes.")] = True,
) -> None:
    """Run the API; Caddy serves it at https://api.hirevion.localhost (needs `hv up`)."""
    root = repo_root()
    _require_env(root)
    command = [sys.executable, "-m", "uvicorn", "hirevion_api.main:app", "--host", "127.0.0.1"]
    command += ["--port", str(port), "--no-access-log"]
    if reload:
        command += ["--reload", "--reload-dir", str(root / "backend")]
    raise typer.Exit(code=_run_stream(command))


OPENAPI_DOCUMENT = Path("packages/api-client/openapi.json")


@app.command()
def openapi(
    check: Annotated[bool, typer.Option("--check", help="Only compare; fail if stale.")] = False,
) -> None:
    """Write the API's OpenAPI document for the TypeScript client (or check it is current)."""
    command = [sys.executable, "-m", "hirevion_api.openapi", str(repo_root() / OPENAPI_DOCUMENT)]
    raise typer.Exit(code=_run_stream(command + (["--check"] if check else [])))


# Web apps that upload straight to storage with signed URLs (the desktop uploads from Rust).
STORAGE_ORIGINS = [
    "https://app.hirevion.localhost",
    "https://candidate.hirevion.localhost",
    "https://eye.hirevion.localhost",
    # The end-to-end gateway, which stands in for Caddy (recruitment-platform/e2e/auth).
    "http://candidate.hirevion.localhost:3100",
]


@app.command("storage-init")
def storage_init() -> None:
    """Create the private blob container and allow browser uploads from the web apps."""
    try:
        asyncio.run(ensure_storage(load_storage_settings(), STORAGE_ORIGINS))
    except OSError as error:
        console.print(f"Could not reach blob storage ({error}); is `uv run hv up` running?")
        raise typer.Exit(code=1) from error
    console.print("Blob storage is ready.")


@app.command("migrate")
def migrate_command(
    database: Annotated[
        str | None, typer.Option(help="Database to migrate (default: POSTGRES_DB).")
    ] = None,
) -> None:
    """Create the database roles and apply every migration."""
    root = repo_root()
    _require_env(root)
    try:
        asyncio.run(migrate_database(load_core_settings(), database))
    except OSError as error:
        console.print(f"Could not reach PostgreSQL ({error}); is `uv run hv up` running?")
        raise typer.Exit(code=1) from error
    console.print(f"Migrated {database or 'the default database'}.")


@app.command("create-super-admin")
def create_super_admin_command(
    email: Annotated[str, typer.Option(help="The super admin's email address.")],
    name: Annotated[str, typer.Option(help="Their name, as the app shows it.")],
) -> None:
    """Invite a platform super admin and print their one-time set-password link."""
    _require_env(repo_root())
    try:
        link = asyncio.run(invite_super_admin(email, name))
    except AccountExists:
        console.print(f"An account already uses {email}.")
        raise typer.Exit(code=1) from None
    console.print(f"Invited {email}. Open this link within 72 hours to set a password:")
    # Plain, on its own line: Rich would colour and might wrap it, which breaks copying.
    typer.echo(link)


@app.command("seed-identity")
def seed_identity_command(
    second: Annotated[
        bool,
        typer.Option(
            "--second",
            help="Also create a second organisation with the same roles, to test that neither "
            "reaches the other.",
        ),
    ] = False,
) -> None:
    """Create the development organisation with one user per role (password: HV_SEED_PASSWORD)."""
    values = _require_env(repo_root())
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to seed development users with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    password = os.environ.get("HV_SEED_PASSWORD") or values.get("HV_SEED_PASSWORD", "")
    if len(password) < 15:
        console.print("Set HV_SEED_PASSWORD (15+ characters) in .env, e.g. `uv run hv env-sync`.")
        raise typer.Exit(code=1)
    try:
        created = set(asyncio.run(seed(password, environment)).created)
        if second:
            created |= set(asyncio.run(seed(password, environment, second=True)).created)
    except ProductionRefused:
        console.print("Refusing to seed development users in production.")
        raise typer.Exit(code=1) from None
    except Unavailable:
        console.print("Set HV_MFA_KEY in .env (`uv run hv env-sync`), then seed again.")
        raise typer.Exit(code=1) from None
    for email in [*seed_emails(), *(seed_emails(second=True) if second else [])]:
        console.print(f"{email}  {'created' if email in created else 'already there'}")
    console.print("They sign in with the HV_SEED_PASSWORD from .env.")
    console.print(f"Two-step codes for {', '.join(seed_mfa_emails())}: `uv run hv totp <email>`.")


@app.command("totp")
def totp_command(
    email: Annotated[str, typer.Argument(help="A seeded admin's email address.")],
) -> None:
    """Print a seeded admin's current two-step sign-in code (development only, ADR-0086)."""
    values = _require_env(repo_root())
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to print sign-in codes with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    admins = {email.lower() for email in seed_mfa_emails()}
    if email.strip().lower() not in admins:
        console.print(f"Only a seeded admin has a derived code: {', '.join(sorted(admins))}.")
        raise typer.Exit(code=1)
    password = os.environ.get("HV_SEED_PASSWORD") or values.get("HV_SEED_PASSWORD", "")
    if len(password) < 15:
        console.print("Set HV_SEED_PASSWORD (15+ characters) in .env, e.g. `uv run hv env-sync`.")
        raise typer.Exit(code=1)
    now = datetime.now(UTC)
    left = 30 - int(now.timestamp()) % 30
    console.print(f"{seed_totp_code(password, email, now)}  (expires in {left} s)")


@app.command("reset-limits")
def reset_limits_command() -> None:
    """Clear every rate limit and sign-in lockout in the local Valkey (development only)."""
    values = _require_env(repo_root())
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to clear rate limits with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    removed = asyncio.run(reset_rate_limits())
    console.print(f"Cleared {removed} rate-limit and lockout entries.")


KEYCLOAK_REALM = Path("infrastructure/local/keycloak/hirevion-dev-realm.json")
KEYCLOAK_ISSUER = "http://127.0.0.1:8180/realms/hirevion-dev"
KEYCLOAK_CLIENT = "hirevion-web"
KEYCLOAK_SAML_DESCRIPTOR = f"{KEYCLOAK_ISSUER}/protocol/saml/descriptor"


def fetch_saml_descriptor(url: str) -> str:
    """Keycloak's SAML metadata (the local one, over http)."""
    response = httpx.get(url, timeout=10)
    response.raise_for_status()
    return response.text


@app.command("sso-dev")
def sso_dev_command(
    saml: Annotated[
        bool,
        typer.Option("--saml", help="Connect by SAML 2.0 (D4-3) instead of OpenID Connect."),
    ] = False,
) -> None:
    """Connect the seeded organisation to the local Keycloak (`hv up --sso`; development only)."""
    root = repo_root()
    values = _require_env(root)
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to connect the local Keycloak with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    realm = json.loads((root / KEYCLOAK_REALM).read_text(encoding="utf-8"))
    client = next(c for c in realm["clients"] if c["clientId"] == KEYCLOAK_CLIENT)
    try:
        if saml:
            try:
                descriptor = fetch_saml_descriptor(KEYCLOAK_SAML_DESCRIPTOR)
            except httpx.HTTPError:
                console.print(
                    f"Keycloak isn't answering at {KEYCLOAK_ISSUER}: `uv run hv up --sso`."
                )
                raise typer.Exit(code=1) from None
            asyncio.run(connect_local_saml(environment, descriptor))
        else:
            asyncio.run(
                connect_local_sso(environment, KEYCLOAK_ISSUER, KEYCLOAK_CLIENT, client["secret"])
            )
    except LookupError:
        console.print("Seed the development organisation first: `uv run hv seed-identity`.")
        raise typer.Exit(code=1) from None
    except Unavailable:
        console.print("Set HV_SSO_KEY in .env (`uv run hv env-sync`), then run this again.")
        raise typer.Exit(code=1) from None
    except Invalid:
        console.print(f"Keycloak isn't answering at {KEYCLOAK_ISSUER}: `uv run hv up --sso`.")
        raise typer.Exit(code=1) from None
    how = "SAML 2.0" if saml else "OpenID Connect"
    console.print(f"{SEED_ORGANIZATION_NAME} signs in with Keycloak by {how} ({KEYCLOAK_ISSUER}).")
    for user in realm["users"]:
        groups = ", ".join(group.strip("/") for group in user.get("groups", []))
        password = user["credentials"][0]["value"]
        console.print(f"{user['email']}  password {password}  ({groups})")
    console.print(
        "For `hv api`, set HV_SSO_ALLOW_PRIVATE=true in .env (Keycloak is on this PC, over http)."
    )


@app.command("scim-dev")
def scim_dev_command() -> None:
    """Issue the seeded organisation's SCIM token (D4-4; development only), replacing the last."""
    root = repo_root()
    values = _require_env(root)
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to issue a SCIM token with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    try:
        token = asyncio.run(issue_local_scim_token(environment))
    except LookupError:
        console.print("Seed the development organisation first: `uv run hv seed-identity`.")
        raise typer.Exit(code=1) from None
    origin = load_identity_settings().web_origin.rstrip("/")
    console.print(f"{SEED_ORGANIZATION_NAME}'s SCIM token; the previous one stops working.")
    typer.echo(f"Base URL: {origin}/api/v1/scim/v2")
    typer.echo(f"Token: {token}")
    console.print("It is shown only now. Give both to the identity provider's provisioning.")


@app.command("identity-e2e")
def identity_e2e_command(
    only: Annotated[
        str | None, typer.Option(help="One half: sign-in (Keycloak) or provisioning (authentik).")
    ] = None,
    grep: Annotated[str | None, typer.Option(help="Only the tests whose title matches.")] = None,
    build: Annotated[
        bool, typer.Option(help="Build the web app first; --no-build serves its last build.")
    ] = True,
) -> None:
    """Test single sign-on and provisioning against real identity servers, in throwaway containers
    (ADR-0135). It needs Docker, but no .env and no running stack."""
    if only is not None and only not in IDENTITY_SUITES:
        console.print(f"--only takes {' or '.join(IDENTITY_SUITES)}.")
        raise typer.Exit(code=2)
    try:
        code = run_identity_e2e(repo_root(), only=only, grep=grep, build=build)
    except StackError as error:
        console.print(escape(str(error)))
        raise typer.Exit(code=1) from None
    raise typer.Exit(code=code)


@app.command("whole-path")
def whole_path_command(
    build: Annotated[
        bool, typer.Option(help="Build the web app first; --no-build serves its last build.")
    ] = True,
    whole_clock: Annotated[
        bool,
        typer.Option(
            "--whole-clock", help="Let the interview last its full time (seven minutes more)."
        ),
    ] = False,
) -> None:
    """Walk the whole path once: from adding a recruiter to deleting the candidate's data, through
    the real web app and the real interview (audit Q45, ADR-0165). Needs Docker, but no .env and
    no running stack; it spends nothing."""
    from . import whole_path

    try:
        code = whole_path.run(
            repo_root(), build=build, whole_clock=whole_clock, say=lambda line: typer.echo(line)
        )
    except StackError as error:
        typer.echo(str(error))
        raise typer.Exit(code=1) from None
    raise typer.Exit(code=code)


RESUMES_DIR = Path("tools/devcli/.cache/resumes")
SCENARIOS_DIR = Path("tools/devcli/.cache/scenarios")
RESUME_REPORT = Path("docs/evals/2026-10-resume-parse.md")


@app.command("synth-resumes")
def synth_resumes_command(
    out: Annotated[Path, typer.Option(help="Where to write the files.")] = RESUMES_DIR,
    count: Annotated[int, typer.Option(min=1, max=200)] = 200,
    seed: Annotated[int, typer.Option(help="Same seed, same resumes.")] = 7,
    scenarios: Annotated[
        bool,
        typer.Option(
            "--scenarios",
            help="Write the labelled screening scenarios instead (C8-41) to "
            "tools/devcli/.cache/scenarios.",
        ),
    ] = False,
) -> None:
    """Write the synthetic resumes, with their true values, for `hv eval-resumes`; or, with
    --scenarios, the labelled screening scenarios `hv eval-screening` measures."""
    if scenarios:
        from .screening_scenarios import write

        place = out if out != RESUMES_DIR else SCENARIOS_DIR
        target = place if place.is_absolute() else repo_root() / place
        items = write(target)
        console.print(
            f"Wrote {len(items)} scenario resumes, jobs.json and truth.jsonl to {target}."
        )
        return
    from .synthetic_resumes import generate

    target = out if out.is_absolute() else repo_root() / out
    truths = generate(target, count=count, seed=seed)
    console.print(f"Wrote {len(truths)} resumes and bundle.zip to {target}.")


@app.command("trace")
def trace_command(
    check_only: Annotated[
        bool, typer.Option("--check", help="Exit 1 when the checklist has problems.")
    ] = False,
) -> None:
    """Check the PRD traceability checklist (master plan Appendix A) against the code."""
    from .trace import appendix_rows, check

    root = repo_root()
    problems = check(root)
    rows = appendix_rows((root / "MASTER_IMPLEMENTATION_PLAN.md").read_text(encoding="utf-8"))
    for problem in problems:
        console.print(f"[red]✗[/red] {problem}")
    console.print(f"{len(rows)} rows, {len(problems)} problem(s).")
    if problems and check_only:
        raise typer.Exit(code=1)


taxonomy_app = typer.Typer(help="The shared skills taxonomy.", no_args_is_help=True)
app.add_typer(taxonomy_app, name="taxonomy")


@taxonomy_app.command("import-esco")
def import_esco_command(
    path: Annotated[
        Path,
        typer.Argument(help="The ESCO CSV package (zip or folder) from the ESCO portal."),
    ],
    language: Annotated[str, typer.Option(help="The package's language code.")] = "en",
) -> None:
    """Add ESCO's skills under the curated ones, as migrations run (C8-36, ADR-0094)."""
    _require_env(repo_root())
    try:
        package = read_package(path, language)
    except (EscoFormatError, OSError, zipfile.BadZipFile) as error:
        console.print(f"Couldn't read the ESCO package: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    console.print(f"{len(package.skills)} ESCO skills read; importing.")
    counts = asyncio.run(import_esco_into_database(package))
    console.print(
        f"{counts.attached} attached to curated skills, {counts.added} added, "
        f"{counts.aliases} aliases, {counts.related} related, {counts.broader} broader "
        f"({counts.skipped} skipped as duplicates)."
    )
    console.print(ATTRIBUTION)


@app.command("licenses")
def licenses_command(
    python: Annotated[bool, typer.Option("--python", help="Check the Python packages.")] = False,
    javascript: Annotated[
        bool, typer.Option("--js", help="Check every pnpm workspace package's dependencies.")
    ] = False,
) -> None:
    """Check dependency licences against master plan section 13 (exit 1 on a problem)."""
    from . import licenses

    root = repo_root()
    problems: list[str] = []
    if python or not javascript:
        problems += [f"python: {item}" for item in licenses.run_python(root)]
    if javascript or not python:
        problems += [f"js: {item}" for item in licenses.run_javascript(root)]
    for problem in problems:
        # (a licence text may hold square brackets, which are not markup)
        console.print(f"[red]FAIL[/red] {escape(problem)}", highlight=False)
    console.print(f"{len(problems)} dependency licence problem(s).")
    # The data the product imports, and the notice it needs (C8-36, ADR-0094).
    console.print(f"Data sources: {ATTRIBUTION} See docs/legal/data-sources.md.")
    if problems:
        raise typer.Exit(code=1)


# The owner's fixed test login (2026-12-03: "one default username and password for me to login
# each time for testing"): a synthetic candidate in the development organisation only.
TEST_CANDIDATE_EMAIL = "test.candidate@example.test"
TEST_CANDIDATE_PASSWORD = "hirevion test interview 2026"  # noqa: S105 - a synthetic local login


async def seed_test_interview(*, coding: bool, browser: bool) -> str:
    """A new interview for the fixed test candidate (made the first time); its id."""
    from hirevion_interview_simulator.seed import seed_development_interview

    seeded = await seed_development_interview(
        password=TEST_CANDIDATE_PASSWORD,
        coding=coding,
        email=TEST_CANDIDATE_EMAIL,
    )
    if browser:
        await _allow_browser(seeded.organization_id, seeded.interview_id)
    return str(seeded.interview_id)


async def _allow_browser(organization_id: UUID, interview_id: UUID) -> None:
    """What an administrator and a recruiter do in the web app (ADR-0164)."""
    from hirevion_core.db.session import create_database
    from hirevion_core.interviews import browser
    from hirevion_core.interviews.lifecycle import By
    from hirevion_core.models import Interview, OrganizationSettings

    database = create_database(load_core_settings(), "app")
    try:
        async with database.tenant(organization_id) as session:
            settings = await session.get(OrganizationSettings, organization_id)
            if settings is None:
                settings = OrganizationSettings(organization_id=organization_id)
                session.add(settings)
            settings.candidate_access = {**(settings.candidate_access or {}), browser.SETTING: True}
            interview = await session.get_one(Interview, interview_id)
            await browser.set_browser(session, interview, True, By.system(), organisation=True)
    finally:
        await database.dispose()


@app.command("test-interview")
def test_interview_command(
    coding: Annotated[
        bool, typer.Option("--coding/--no-coding", help="Include a coding question.")
    ] = True,
    browser: Annotated[
        bool, typer.Option("--browser", help="It may be taken in a browser, too (ADR-0164).")
    ] = False,
) -> None:
    """A fresh interview for the test candidate: sign in to the desktop app with the same login
    every time (an interview can be taken once, so each run makes a new one)."""
    from hirevion_core.interviews.browser import browser_page
    from hirevion_interview_simulator.seed import NotSeeded

    values = _require_env(repo_root())
    if (os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT")) == "production":
        console.print("Refusing to seed a test interview with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    try:
        interview_id = asyncio.run(seed_test_interview(coding=coding, browser=browser))
    except NotSeeded:
        console.print("The development organisation isn't seeded: run `uv run hv seed-identity`.")
        raise typer.Exit(code=1) from None
    console.print(f"Email:     {TEST_CANDIDATE_EMAIL}")
    console.print(f"Password:  {TEST_CANDIDATE_PASSWORD}")
    console.print(f"Interview: {interview_id}")
    if browser:
        console.print(f"In a browser: {browser_page(load_identity_settings())}")


async def _wait_for_enter(interview_id: UUID) -> None:
    """Holds the late segment back, for a person or a script that wants to see the recordings
    without it first."""
    typer.echo(f"interview_id={interview_id}")
    typer.echo("late_segment=waiting (press Enter to send it)")
    await asyncio.to_thread(sys.stdin.readline)


@app.command("interview-sim")
def interview_sim_command(
    persona_name: Annotated[
        str,
        typer.Option("--persona", help="strong, partial, weak, silent, adversarial or cheating."),
    ] = "strong",
    api: Annotated[str, typer.Option(help="The running API (`hv api`).")] = "http://127.0.0.1:8000",
    telemetry: Annotated[
        bool,
        typer.Option(
            "--telemetry/--no-telemetry",
            help="Also send the desktop's proctoring events and recording segments.",
        ),
    ] = True,
    password: Annotated[
        str | None,
        typer.Option(
            help="The simulated candidate's password, to sign in to the portal as them "
            "(a throwaway one is made otherwise).",
        ),
    ] = None,
    coding: Annotated[
        bool,
        typer.Option(
            "--coding", help="Include a coding question; the persona types and submits code."
        ),
    ] = False,
    hard_recordings: Annotated[
        bool,
        typer.Option(
            "--hard-recordings",
            help="Record half a minute with a gap, an unplayable file, a phone that joined late "
            "and a segment that waits for Enter once the interview is over (needs ffmpeg).",
        ),
    ] = False,
) -> None:
    """Run one simulated candidate through a text-mode interview on the running API."""
    from .interview_sim import NoFfmpeg, NotSeeded, run_simulation

    values = _require_env(repo_root())
    if (os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT")) == "production":
        console.print("Refusing to simulate interviews with HV_ENVIRONMENT=production.")
        raise typer.Exit(code=1)
    try:
        run = asyncio.run(
            run_simulation(
                persona_name,
                api,
                telemetry=telemetry or hard_recordings,
                password=password,
                coding=coding,
                hard_recordings=hard_recordings,
                before_late_segment=_wait_for_enter,
            )
        )
    except NoFfmpeg:
        console.print("Hard recordings need ffmpeg: run `uv run hv ffmpeg`.")
        raise typer.Exit(code=1) from None
    except NotSeeded:
        console.print("Run `uv run hv seed-identity` first: the simulator uses its recruiter.")
        raise typer.Exit(code=1) from None
    except ValueError as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    table = Table("#", "Question", "Answer")
    for index, exchange in enumerate(run.report.exchanges, start=1):
        table.add_row(str(index), exchange.question[:70], exchange.answer[:50] or "(silence)")
    console.print(table)
    console.print(f"{run.report.persona}: {run.report.status}. Transcript: {run.interview_url}")
    if run.telemetry is not None:
        console.print(
            f"Sent {run.telemetry.events} proctoring events and "
            f"{run.telemetry.segments} recording segments."
        )
    # Unwrapped, for scripts (the end-to-end suite reads it).
    typer.echo(f"interview_id={run.interview_id}")
    typer.echo(f"candidate_email={run.candidate_email}")
    if not run.report.finished:
        raise typer.Exit(code=1)


@app.command("release-fingerprint")
def release_fingerprint_command(
    program: Annotated[
        Path,
        typer.Argument(
            exists=True, dir_okay=False, help="The installed AI-Interview.exe, not the installer."
        ),
    ],
) -> None:
    """Print the SHA-256 the release registry needs, so the server can tell the app we released
    from a changed copy (ADR-0115)."""
    from .backup import sha256_of

    if program.stem.lower().endswith("-setup"):
        console.print(
            "That is the installer. Install it, then give the program file it installed "
            "(by default in %LOCALAPPDATA%\\Hirevion AI Interview)."
        )
        raise typer.Exit(code=1)
    typer.echo(sha256_of(program))


@app.command("audit-tail")
def audit_tail_command(
    action: Annotated[
        str | None, typer.Option(help="Only this action, e.g. report.viewed.")
    ] = None,
    resource: Annotated[
        str | None, typer.Option(help="Only entries about this resource id.")
    ] = None,
    limit: Annotated[int, typer.Option(min=1, max=500)] = 50,
    json_output: Annotated[bool, typer.Option("--json", help="Print JSON for scripts.")] = False,
) -> None:
    """Show the development organisation's newest audit-log entries (read-only)."""
    from .audit_tail import as_json, audit_tail

    _require_env(repo_root())
    rows = asyncio.run(audit_tail(action=action, resource=resource, limit=limit))
    if json_output:
        typer.echo(as_json(rows))
        return
    table = Table("#", "When", "Action", "Actor", "Resource")
    for row in rows:
        table.add_row(
            str(row.seq),
            row.occurred_at[:19],
            row.action,
            f"{row.actor_type}:{(row.actor_id or '')[:8]}",
            f"{row.resource_type}:{(row.resource_id or '')[:8]}",
        )
    console.print(table)


@app.command("eval-resumes")
def eval_resumes_command(
    directory: Annotated[
        Path, typer.Option("--dir", help="From `hv synth-resumes`.")
    ] = RESUMES_DIR,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N resumes.")] = None,
    parallel: Annotated[int, typer.Option(min=1, max=8)] = 4,
    report: Annotated[Path, typer.Option(help="Where to write the results.")] = RESUME_REPORT,
    labels: Annotated[
        Path | None,
        typer.Option(help="Your own labelled resumes instead, from `hv label-resumes`."),
    ] = None,
) -> None:
    """Run the resume pipeline over the synthetic set with the configured AI, and score it."""
    from .resume_eval import TARGET_CONTACT, TARGET_OVERALL, evaluate

    _require_env(repo_root())
    if labels is not None:
        own_report = None if report == RESUME_REPORT else report
        _own_set(labels, own_report, live=True, screening=False, parallel=min(parallel, 2))
        return
    source = directory if directory.is_absolute() else repo_root() / directory
    if not (source / "truth.jsonl").exists():
        console.print(f"No synthetic set in {source}; run `uv run hv synth-resumes` first.")
        raise typer.Exit(code=1)
    result, profile, model = asyncio.run(
        evaluate(source, limit=limit, parallel=parallel, log=console.print)
    )
    target = report if report.is_absolute() else repo_root() / report
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(result.markdown(profile, model), encoding="utf-8", newline="\n")
    table = Table("Field", "Precision", "Recall", "F1")
    for name, score in [*result.fields.items(), ("overall", result.overall)]:
        table.add_row(name, f"{score.precision:.3f}", f"{score.recall:.3f}", f"{score.f1:.3f}")
    console.print(table)
    console.print(
        f"Targets: F1 >= {TARGET_OVERALL} overall, >= {TARGET_CONTACT} for name, email, phone: "
        f"{'met' if result.met() else 'NOT met'}. Report: {target}"
    )
    if not result.met():
        raise typer.Exit(code=1)


SCREENING_REPORT = Path("docs/evals/2026-12-screening-v2.md")


def _own_set(
    directory: Path, report: Path | None, *, live: bool, screening: bool, parallel: int
) -> None:
    """Runs your own labelled resumes (Q30, ADR-0131). The report goes into the set's folder,
    unless you name another place."""
    from .labelled_eval import evaluate, markdown
    from .labelled_set import SetProblem, read_labels, read_set, would_be_committed

    try:
        found = read_labels(read_set(directory))
        if not found.consent:
            raise SetProblem(["set.yaml: say under consent how the people agreed to this use"])
        if would_be_committed(directory):
            raise SetProblem(
                ["Git would take this folder, and it holds personal data: move it elsewhere"]
            )
    except SetProblem as error:
        for problem in error.problems:
            typer.echo(problem)
        raise typer.Exit(code=1) from None
    outcome = asyncio.run(
        evaluate(found, live=live, screening=screening, parallel=parallel, log=typer.echo)
    )
    name = "screening-report.md" if screening else "reading-report.md"
    target = report or directory / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown(outcome, screening=screening), encoding="utf-8", newline="\n")
    typer.echo(
        f"Report: {target}"
        if outcome.accuracy
        else f"This is a trial of the tool, not an accuracy result. Report: {target}"
    )


BULK_REPORT = Path("docs/evals/2026-12-bulk-resumes.md")


@app.command("load-resumes")
def load_resumes_command(
    count: Annotated[int, typer.Option(min=20, max=10_000, help="How many files.")] = 1000,
    workers: Annotated[int, typer.Option(min=1, max=8, help="Worker processes.")] = 2,
    at_once: Annotated[
        int, typer.Option(min=1, max=32, help="Resumes each worker reads at the same time.")
    ] = 8,
    per_minute: Annotated[
        int, typer.Option(min=10, help="Calls a minute the AI vendor allows.")
    ] = 240,
    speed: Annotated[
        float, typer.Option(min=0.01, max=5, help="The vendor's delays, times this; 1 is usual.")
    ] = 1.0,
    report: Annotated[Path, typer.Option(help="Where to write the results.")] = BULK_REPORT,
    keep: Annotated[bool, typer.Option("--keep", help="Keep the made-up files.")] = False,
) -> None:
    """Send a thousand made-up resumes for one job through the real API and workers, with a
    stand-in for the AI, kill a worker on the way, and check that nothing is lost, doubled or slow
    (ADR-0132). Needs Docker and about 2.5 GB of memory; starts and removes its own stack."""
    from .bulk_resumes import Options, markdown, run

    options = Options(count, workers, at_once, per_minute, speed)
    root = repo_root()
    try:
        outcome = run(root, options, say=typer.echo, keep=keep)
    except StackError as error:
        typer.echo(str(error))
        raise typer.Exit(code=1) from None
    target = report if report.is_absolute() else root / report
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown(outcome), encoding="utf-8", newline="\n")
    for check in outcome.checks:
        typer.echo(f"{'ok ' if check.ok else 'NO '} {check.name}: {check.detail}")
    typer.echo(f"Report: {target}")
    if not outcome.ok:
        raise typer.Exit(code=1)


@app.command("load-interviews")
def load_interviews_command(
    interviews: Annotated[
        str, typer.Option(help="How many at once, with commas between: each is a level.")
    ] = "10,25,50",
    sound: Annotated[
        bool,
        typer.Option(
            "--sound/--no-sound",
            help="With LiveKit, voices and real agents, or only the conversation's own work.",
        ),
    ] = True,
    minutes: Annotated[
        float, typer.Option(min=0.5, max=30, help="How long each candidate answers questions.")
    ] = 3.0,
    sessions: Annotated[
        int, typer.Option(min=1, max=50, help="Interviews one agent worker takes.")
    ] = 10,
    json_file: Annotated[
        Path | None, typer.Option("--json", help="Where to write the figures as JSON.")
    ] = None,
    report: Annotated[
        Path | None, typer.Option(help="Where to write the report; else in .ci-local.")
    ] = None,
) -> None:
    """Measure 10, 25 and 50 interviews at once, with stand-ins for the AI and the speech vendors:
    reply times, lost turns, and what each interview needs (audit Q154). Needs Docker; starts and
    removes its own stack, and stops by itself before the PC's memory is used up."""
    from .load_figures import checks, write
    from .load_interviews import FOLDER, Options, levels_of, run

    try:
        levels = levels_of(interviews)
    except ValueError as error:
        raise typer.BadParameter(str(error), param_hint="--interviews") from None
    root = repo_root()
    try:
        outcome = run(root, Options(levels, sound, minutes, sessions), say=typer.echo)
    except StackError as error:
        typer.echo(str(error))
        raise typer.Exit(code=1) from None
    target = root / (report or FOLDER / f"report-{'sound' if sound else 'conversation'}.md")
    write(outcome, target, root / json_file if json_file else None)
    for level in outcome.levels:
        typer.echo(level.name)
        for check in checks(level):
            typer.echo(f"  {'ok ' if check.ok else 'NO '} {check.name}: {check.detail}")
    if outcome.stopped:
        typer.echo(f"Stopped by itself {outcome.stopped}")
    typer.echo(f"Report: {target}")
    if not outcome.ok:
        raise typer.Exit(code=1)


@app.command("label-resumes")
def label_resumes_command(
    directory: Annotated[Path, typer.Option("--dir", help="The set's folder, outside git.")],
    people: Annotated[
        int,
        typer.Option(min=1, max=10, help="How many people label. Two show how far people agree."),
    ] = 2,
) -> None:
    """Prepare your own resumes for labelling: the first run writes set.yaml to fill in, the
    second the sheets and an offline page to label with. Then run `hv eval-screening --labels`."""
    from .labelled_set import (
        TEMPLATE,
        SetProblem,
        read_set,
        would_be_committed,
        write_sheets,
    )

    directory.mkdir(parents=True, exist_ok=True)
    if would_be_committed(directory):
        typer.echo("Git would take this folder, and it will hold personal data: choose another.")
        raise typer.Exit(code=1)
    source = directory / "set.yaml"
    if not source.exists():
        source.write_text(TEMPLATE, encoding="utf-8", newline="\n")
        (directory / "resumes" / "backend").mkdir(parents=True, exist_ok=True)
        typer.echo(
            f"Wrote {source}. Say there how the people agreed and describe the jobs, put the "
            "resumes into resumes/<job>/, then run this again."
        )
        return
    try:
        written, kept = write_sheets(read_set(directory), people)
    except SetProblem as error:
        for problem in error.problems:
            typer.echo(problem)
        raise typer.Exit(code=1) from None
    typer.echo(
        f"Wrote {', '.join(path.name for path in written)}"
        + (f"; kept {kept} sheet(s) that were there" if kept else "")
        + ". Each person opens label.html, picks a number of their own and saves their labels "
        "over their sheet."
    )


VISION_SET = Path("docs/evals/vision-set.json")
VISION_MEDIA = Path(".ci-local/vision-set")
GAZE_FOLDER = Path(".ci-local/gaze")
FETCH_AGENT = "vision-set-fetch/1.0 (research script)"


@app.command("eval-vision")
def eval_vision_command(
    fetch: Annotated[
        bool, typer.Option("--fetch", help="Download the set's photos first (about 10 MB).")
    ] = False,
    manifest: Annotated[
        Path, typer.Option(help="The labelled set; your own is made with recording-guide.md.")
    ] = VISION_SET,
    media: Annotated[
        Path, typer.Option(help="Where the photos and videos are (git-ignored).")
    ] = VISION_MEDIA,
    report: Annotated[
        Path | None, typer.Option(help="Also write the results here, as Markdown.")
    ] = None,
    workers: Annotated[
        int,
        typer.Option(min=1, max=16, help="Processes that share the pictures; about 0.5 GB each."),
    ] = 2,
) -> None:
    """Measure phone detection on a labelled set (C9): the product's own detector and rules, with
    precision, recall and false alarms an hour, for each kind of picture."""
    from . import vision_eval, vision_report
    from .desktop_measure import NotMeasured

    root = repo_root()
    source, folder = root / manifest, root / media
    try:
        items = vision_eval.parse_manifest(source.read_text(encoding="utf-8"))
        if fetch:
            with httpx.Client(
                headers={"User-Agent": FETCH_AGENT}, follow_redirects=True, timeout=60
            ) as client:
                for problem in vision_eval.fetch(items, folder, lambda url: _download(client, url)):
                    console.print(f"[yellow]left out[/yellow] {problem}")
        if not any((folder / item.filename).exists() for item in items):
            console.print(f"There are no photos in {folder}: run `uv run hv eval-vision --fetch`.")
            raise typer.Exit(code=1)
        results = vision_report.measure(
            root,
            items,
            folder,
            ffmpeg=_recording_ffmpeg(),
            say=console.print,
            workers=workers,
        )
    except (vision_eval.ManifestError, NotMeasured, OSError) as error:
        console.print(escape(str(error)))
        raise typer.Exit(code=1) from None
    text = vision_report.render(results, name=source.name)
    if report is not None:
        (root / report).write_text(text, encoding="utf-8", newline="\n")
    typer.echo(text)


def _download(client: httpx.Client, url: str) -> bytes:
    try:
        response = client.get(url)
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise OSError(str(error)) from error
    return response.content


def _recording_ffmpeg() -> str | None:
    from hirevion_core.recordings.ffmpeg import Ffmpeg
    from hirevion_core.recordings.settings import load_recording_settings

    return Ffmpeg(load_recording_settings().ffmpeg_path).resolve()


@app.command("eval-gaze")
def eval_gaze_command(
    people: Annotated[
        int, typer.Option(min=1, max=50, help="Generated people of each kind, 45 minutes each.")
    ] = 6,
    recordings: Annotated[
        Path | None,
        typer.Option(help="Recorded landmarks with a known gaze (recording-guide.md) instead."),
    ] = None,
    report: Annotated[
        Path | None, typer.Option(help="Also write the results here, as Markdown.")
    ] = None,
) -> None:
    """Measure the eye check and the gaze rules (C9) with the desktop's own code: the error in
    degrees, false look-aways, and how often the answer is "not measured"."""
    from . import gaze_eval
    from .desktop_measure import NotMeasured

    root = repo_root()
    try:
        results = gaze_eval.measure(root, root / GAZE_FOLDER, people=people, recordings=recordings)
    except NotMeasured as error:
        console.print(escape(str(error)))
        raise typer.Exit(code=1) from None
    text = gaze_eval.render(results, generated=recordings is None)
    if report is not None:
        (root / report).write_text(text, encoding="utf-8", newline="\n")
    typer.echo(text)


@app.command("eval-screening")
def eval_screening_command(
    split: Annotated[
        str, typer.Option(help="dev, test or both (dev calibrates; test is checked once).")
    ] = "both",
    ai: Annotated[
        str,
        typer.Option(
            help="stand-ins (bag-of-words embeddings and a lexical reader, no cost) or live "
            "(the configured AI: one evidence call per candidate)."
        ),
    ] = "stand-ins",
    runs: Annotated[
        int, typer.Option(min=1, max=2, help="2 screens dev twice, for stability.")
    ] = 2,
    calibrate: Annotated[
        bool, typer.Option(help="Choose credits and thresholds on dev, for test.")
    ] = True,
    report: Annotated[Path, typer.Option(help="Where to write the results.")] = SCREENING_REPORT,
    labels: Annotated[
        Path | None,
        typer.Option(help="Your own labelled resumes instead, from `hv label-resumes`."),
    ] = None,
) -> None:
    """Screen the labelled scenarios (C8-41): matching, eligibility, scoring and ranking on a
    perfect parse, calibrated on dev and checked once on test."""
    from .screening_eval import TARGET_NDCG, evaluate, markdown
    from .screening_scenarios import in_split, scenarios

    if split not in ("dev", "test", "both") or ai not in ("stand-ins", "live"):
        console.print("--split is dev, test or both; --ai is stand-ins or live.")
        raise typer.Exit(code=2)
    _require_env(repo_root())
    if labels is not None:
        own_report = None if report == SCREENING_REPORT else report
        _own_set(labels, own_report, live=ai == "live", screening=True, parallel=2)
        return
    outcome = asyncio.run(
        evaluate(
            in_split(scenarios(), split),
            live=ai == "live",
            calibrate_on_dev=calibrate,
            runs=runs,
            log=console.print,
        )
    )
    target = report if report.is_absolute() else repo_root() / report
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(markdown(outcome), encoding="utf-8", newline="\n")
    final = outcome.test or outcome.dev
    console.print(
        f"NDCG@10 {final.ndcg:.3f} (target {TARGET_NDCG}), skills precision "
        f"{final.skills.precision:.3f} recall {final.skills.recall:.3f}, eligibility "
        f"{final.eligibility:.3f}: {'met' if final.met() else 'NOT met'}. Report: {target}"
    )
    if not final.met():
        raise typer.Exit(code=1)


@app.command("eval-interviews")
def eval_interviews_command(
    live: Annotated[
        bool, typer.Option("--live", help="Use the configured AI vendor, not the mock.")
    ] = False,
    prompt_version: Annotated[
        str | None, typer.Option(help="Try this prompt version (a file in evaluation/prompts).")
    ] = None,
    prompt_file: Annotated[
        Path | None, typer.Option(help="Try the prompt in this file (its name is its version).")
    ] = None,
    rubric_version: Annotated[str | None, typer.Option(help="Try this rubric version.")] = None,
    coding_prompt_version: Annotated[
        str | None, typer.Option(help="Try this coding-review prompt version (SP-16).")
    ] = None,
    no_baseline: Annotated[
        bool, typer.Option("--no-baseline", help="Check the thresholds only.")
    ] = False,
    update_baseline: Annotated[
        bool, typer.Option("--update-baseline", help="Record the metrics of a passing run.")
    ] = False,
    report: Annotated[
        Path | None,
        typer.Option(
            help="Write the results as Markdown. A live run always writes one, by default "
            "docs/evals/<date>-interviews-live.md."
        ),
    ] = None,
) -> None:
    """Run the interview evaluator over the labelled sets (answers, code, pairs of correct and
    broken code, answers with hesitations) and apply the gate. Fails (exit 1) when a prompt or
    rubric change regresses; the mock profile needs no keys and checks the pipeline only."""
    from hirevion_core.evaluation.harness import report_markdown

    from .interview_eval import NotUsable, report_target, run_gate, write_report
    from .interview_eval import update_baseline as write_baseline

    try:
        target = report_target(report, live=live, kind="interviews", root=repo_root())
        outcome = asyncio.run(
            run_gate(
                live=live,
                prompt_version=prompt_version,
                prompt_file=prompt_file,
                rubric_version=rubric_version,
                use_baseline=not no_baseline,
                coding_prompt_version=coding_prompt_version,
            )
        )
    except NotUsable as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    table = Table("Check", "Result", "Value", "Threshold or baseline")
    for check in outcome.result.checks:
        table.add_row(
            check["name"],
            "[green]pass[/green]" if check["ok"] else "[red]FAIL[/red]",
            str(check.get("value", "")),
            str(check.get("threshold", check.get("baseline", ""))),
        )
    console.print(table)
    for failure in outcome.result.failures:
        console.print(f"[red]x[/red] {failure}")
    if target is not None:
        write_report(target, report_markdown(outcome.run, outcome.result, outcome.profile))
        console.print(f"Report: {target}")
    verdict = "passed" if outcome.result.passed else "BLOCKED"
    console.print(
        f"Gate {verdict}: prompt {outcome.run.prompt_version}, "
        f"rubric {outcome.run.rubric_version}, AI profile {outcome.profile}."
    )
    if not live:
        console.print("Mock run: it checks the pipeline and the gate, not a model's judgement.")
    if not outcome.result.passed:
        raise typer.Exit(code=1)
    if update_baseline:
        console.print(f"Baseline written: {write_baseline(outcome.run, outcome.profile)}")


@app.command("eval-consistency")
def eval_consistency_command(
    runs: Annotated[
        int, typer.Option(min=2, max=20, help="How many times to score each interview.")
    ] = 5,
    live: Annotated[
        bool, typer.Option("--live", help="Use the configured AI vendor, not the mock.")
    ] = False,
    report: Annotated[
        Path | None,
        typer.Option(
            help="Write the results as Markdown. A live run always writes one, by default "
            "docs/evals/<date>-consistency-live.md."
        ),
    ] = None,
) -> None:
    """Score the same synthetic interviews several times and report how far the scores move and
    how often the verdict changes. Fails (exit 1) when they move too much."""
    from hirevion_core.evaluation.consistency import report_markdown

    from .interview_eval import NotUsable, check_consistency, report_target, write_report

    try:
        target = report_target(report, live=live, kind="consistency", root=repo_root())
        outcome, profile = asyncio.run(check_consistency(live=live, runs=runs))
    except NotUsable as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    table = Table("Measure", "Value")
    for name, value in outcome.metrics.items():
        table.add_row(name, f"{value:.3f}")
    console.print(table)
    for failure in outcome.failures:
        console.print(f"[red]x[/red] {failure}")
    if target is not None:
        write_report(target, report_markdown(outcome, profile))
        console.print(f"Report: {target}")
    console.print(
        f"Consistency {'passed' if outcome.passed else 'FAILED'}: "
        f"{len(outcome.interviews)} interviews, {runs} runs each, AI profile {profile}."
    )
    if not live:
        console.print("Mock run: it checks the check itself, not a model's consistency.")
    if not outcome.passed:
        raise typer.Exit(code=1)


@app.command("eval-questions")
def eval_questions_command(
    live: Annotated[
        bool, typer.Option("--live", help="Use the configured AI vendor, not the mock.")
    ] = False,
    jobs: Annotated[
        int | None, typer.Option(min=1, max=6, help="Only the first N sample jobs (of 6).")
    ] = None,
    report: Annotated[
        Path | None,
        typer.Option(
            help="Write the results as Markdown. A live run always writes one, by default "
            "docs/evals/<date>-questions-live.md."
        ),
    ] = None,
    sheets: Annotated[
        bool | None,
        typer.Option(
            "--sheets/--no-sheets",
            help="Write a rating sheet for each of two people beside the report (a live run does).",
        ),
    ] = None,
    ratings: Annotated[
        list[Path] | None,
        typer.Option(help="Compare the two filled rating sheets instead: give it twice."),
    ] = None,
) -> None:
    """Measure the questions the AI writes: the quality gate on labelled questions, then plans
    for invented jobs and resumes. Two people rate a sample on the sheets it writes. Fails
    (exit 1) when a threshold is missed; the mock profile checks the pipeline and the rules
    only."""
    from . import question_eval as questions
    from .interview_eval import NotUsable, report_target, write_report

    try:
        if ratings:
            if len(ratings) != 2:
                raise NotUsable("Give --ratings twice: one filled sheet from each person")
            scores = questions.score_ratings(*ratings)
            table = Table("Measure", "First", "Second", "Agree", "Kappa")
            for row in questions.rating_table(scores):
                table.add_row(*row)
            console.print(table)
            if report is not None:
                write_report(report, questions.ratings_markdown(scores))
                console.print(f"Report: {report}")
            return
        target = report_target(report, live=live, kind="questions", root=repo_root())
        wanted = live if sheets is None else sheets
        if wanted and target is None:
            raise NotUsable("--sheets writes beside the report; give --report as well")
        paths = questions.sheet_paths(target) if wanted and target is not None else []
        questions.refuse_filled(paths)
        run = asyncio.run(questions.run_questions(live=live, jobs=jobs))
    except NotUsable as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    table = Table("Measure", "Value")
    for name, value in questions.metric_rows(run):
        table.add_row(name, value)
    console.print(table)
    for failure in run.failures:
        console.print(f"[red]x[/red] {failure}")
    if target is not None:
        questions.write_sheets(run.plans, paths)
        write_report(target, questions.report_markdown(run, paths))
        console.print(f"Report: {target}")
    for path in paths:
        console.print(f"Rating sheet: {path}")
    console.print(
        f"Questions {'passed' if run.passed else 'NOT passed'}: {len(run.judged)} labelled "
        f"questions, {len(run.plans)} sample interviews, AI profile {run.profile}."
    )
    if not live:
        console.print("Mock run: it checks the pipeline and the rules, not a model's writing.")
    if not run.passed:
        raise typer.Exit(code=1)


@app.command("eval-agreement")
def eval_agreement_command(
    organization: Annotated[
        str | None, typer.Option(help="Only this organisation, by its slug.")
    ] = None,
    report: Annotated[
        Path | None,
        typer.Option(help="Write the figures as Markdown: totals only, no names."),
    ] = None,
) -> None:
    """How far the people who scored the same interviews blind agree with each other and with the
    AI: weighted kappa and the mean difference. Says nothing below 10 interviews."""
    from hirevion_core.evaluation.human_agreement import report_markdown

    from .interview_eval import NotUsable, human_agreement, write_report

    _require_env(repo_root())
    try:
        found = asyncio.run(human_agreement(organization))
    except NotUsable as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    scored = {slug: figures for slug, figures in found.items() if figures["interviews"]}
    if not scored:
        console.print("Nobody has scored an interview blind yet.")
        return
    documents = [
        report_markdown(figures, f"Human agreement: {slug}") for slug, figures in scored.items()
    ]
    for text in documents:
        console.print(escape(text))
    if report is not None:
        target = report if report.is_absolute() else Path.cwd() / report
        write_report(target, "\n".join(documents))
        console.print(f"Report: {target}")


@app.command("score-results")
def score_results_command(
    organization: Annotated[
        str | None, typer.Option(help="Only this organisation, by its slug.")
    ] = None,
    job: Annotated[int | None, typer.Option(min=1, help="Only this job, by its number.")] = None,
    report: Annotated[
        Path | None, typer.Option(help="Write the figures as Markdown: totals only, no names.")
    ] = None,
) -> None:
    """Whether the resume scores match what happened later: the interview, what interviewers
    recommended, the decision and how the job went (ADR-0133). Changes nothing, and says nothing
    below 30 people."""
    from .interview_eval import NotUsable, write_report
    from .score_results import gather, markdown

    _require_env(repo_root())
    try:
        found = asyncio.run(gather(organization, job))
    except NotUsable as error:
        console.print(str(error))
        raise typer.Exit(code=1) from None
    documents = [markdown(slug, result) for slug, result in found.items() if result.screened]
    if not documents:
        console.print("Nobody has been ranked yet.")
        return
    for text in documents:
        console.print(escape(text))
    if report is not None:
        target = report if report.is_absolute() else Path.cwd() / report
        write_report(target, "\n".join(documents))
        console.print(f"Report: {target}")


@app.command("bias-check")
def bias_check_command(
    source: Annotated[
        Path,
        typer.Argument(
            exists=True,
            dir_okay=False,
            help="A CSV with a row per person: 'selected' (yes/no), 'score' or both, 'job' if "
            "there are several, and the columns to group by. No names, no ids.",
        ),
    ],
    together: Annotated[
        str | None,
        typer.Option(help="Also group by these columns at once, such as sex,age_band."),
    ] = None,
    report: Annotated[
        Path | None, typer.Option(help="Write the figures as Markdown: groups only, no person.")
    ] = None,
) -> None:
    """Compare how often groups of people were selected, and their scores, from a file prepared
    with their consent (docs/legal/eu-ai-act/bias-examination.md). Reads only that file and keeps
    nothing of it."""
    from . import group_check
    from .interview_eval import write_report

    try:
        dimensions, rows = group_check.read(source)
        comparisons = [group_check.compare(rows, dimension) for dimension in dimensions]
        if together is not None:
            name, crossed = group_check.together(
                rows, [part.strip().lower() for part in together.split(",") if part.strip()]
            )
            comparisons.append(group_check.compare(crossed, name))
    except (group_check.NotReadable, UnicodeDecodeError) as error:
        known = isinstance(error, group_check.NotReadable)
        console.print(escape(str(error)) if known else "The file isn't UTF-8 text.")
        raise typer.Exit(code=1) from None
    text = group_check.markdown(comparisons, len(rows))
    console.print(escape(text))
    if report is not None:
        write_report(report if report.is_absolute() else Path.cwd() / report, text)
        console.print(f"Report: {report}")
    console.print(f"Nothing was stored. Delete {source.name} once the report has been read.")


@app.command("eval-rerun")
def eval_rerun_command(
    interview_id: Annotated[str, typer.Argument(help="The interview's id.")],
    dimension: Annotated[float, typer.Option(min=0, help="Allowed move per dimension.")] = 1.0,
    overall: Annotated[
        float, typer.Option(min=0, help="Allowed move per question and overall.")
    ] = 0.5,
) -> None:
    """Repeat an interview's evaluation with the prompt, rubric and skill weights it recorded,
    and report the difference. Exits 1 when it is outside the tolerance."""
    from uuid import UUID

    from hirevion_core.access.errors import AccessError
    from hirevion_core.evaluation.compare import Tolerance

    from .interview_eval import NotUsable, rerun

    _require_env(repo_root())
    try:
        target = UUID(interview_id)
    except ValueError:
        console.print("Give the interview's id (a UUID).")
        raise typer.Exit(code=1) from None
    try:
        evaluation = asyncio.run(rerun(target, Tolerance(dimension, overall)))
    except (NotUsable, AccessError) as error:
        console.print(getattr(error, "title", str(error)))
        raise typer.Exit(code=1) from None
    diff = evaluation.diff or {}
    table = Table("Question", "Original", "Re-run", "Moved", "Largest dimension move")
    for item in diff.get("questions", []):
        table.add_row(
            item["question_id"][:8],
            f"{item['base']:.2f}",
            f"{item['rerun']:.2f}",
            f"{item['diff']:.2f}",
            f"{item['max_dimension_diff']:.2f}",
        )
    console.print(table)
    final = diff.get("overall", {})
    console.print(
        f"Overall {final.get('base')} -> {final.get('rerun')}. Prompt {evaluation.prompt_version}, "
        f"rubric {evaluation.rubric_version}, model {diff.get('models', {}).get('rerun')}."
    )
    if diff.get("inputs_changed"):
        console.print(f"The transcript changed for: {', '.join(diff['inputs_changed'])}")
    if diff.get("model_changed"):
        console.print("The model differs from the one the evaluation used.")
    within = bool(diff.get("within_tolerance"))
    console.print(
        f"Within tolerance ({dimension} per dimension, {overall} per question): "
        f"{'yes' if within else 'NO'}."
    )
    if not within:
        raise typer.Exit(code=1)


@app.command()
def worker() -> None:
    """Relay the outbox and send email until Ctrl+C (for an API with HV_API_RUN_WORKERS=false)."""
    _require_env(repo_root())
    console.print("Relaying the outbox and sending email; Ctrl+C stops.")
    try:
        asyncio.run(work())
    except KeyboardInterrupt:
        console.print("Stopped.")


@app.command("mail-test")
def mail_test(
    to: Annotated[str, typer.Argument(help="Where to send the test email.")],
) -> None:
    """Send one test email through the SMTP server in .env (HV_SMTP_*, HV_MAIL_FROM)."""
    if "@" not in to.strip("@") or any(char.isspace() for char in to):
        console.print(f"{escape(to)} isn't an email address.")
        raise typer.Exit(code=2)
    _require_env(repo_root())
    settings = load_mail_settings()
    server = describe_smtp(settings)
    try:
        asyncio.run(send_test_mail(to, settings))
    except aiosmtplib.SMTPAuthenticationError:
        console.print(
            f"The server refused the sign-in ({escape(server)}). Check HV_SMTP_USERNAME and "
            "HV_SMTP_PASSWORD; Gmail and Outlook need an app password, not the account's own."
        )
        raise typer.Exit(code=1) from None
    except (aiosmtplib.SMTPException, OSError) as error:
        console.print(f"Couldn't send through {escape(server)}: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    console.print(f"Sent a test email to {escape(to)} through {escape(server)}.")


@app.command("alert-test")
def alert_test_command(
    listen_on: Annotated[
        int | None,
        typer.Option("--listen", help="Also wait at a webhook server of its own on this port."),
    ] = None,
    no_mail: Annotated[
        bool, typer.Option("--no-mail", help="Don't look in the local Mailpit.")
    ] = False,
    mailpit: Annotated[str, typer.Option(help="Mailpit's address.")] = MAILPIT,
    collector: Annotated[str, typer.Option(help="The OTLP collector's address.")] = COLLECTOR,
    wait: Annotated[float, typer.Option(help="How long to wait, in seconds.")] = 120.0,
) -> None:
    """Fire a test alert through Grafana and wait until it arrives (needs `hv up --obs`)."""
    inbox = Inbox() if listen_on else None
    server = listen(listen_on, inbox) if listen_on and inbox is not None else None
    try:
        with httpx.Client(timeout=10) as client:
            outcome = fire_alert(
                client,
                collector=collector.rstrip("/"),
                mailpit=None if no_mail else mailpit.rstrip("/"),
                inbox=inbox,
                wait=wait,
            )
    except httpx.HTTPError as error:
        console.print(f"The test alert couldn't be sent or looked for: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    finally:
        if server is not None:
            server.shutdown()
    for line in outcome.lines(looked_in_mail=not no_mail, listened=inbox is not None):
        console.print(escape(line))
    if not outcome.arrived(looked_in_mail=not no_mail, listened=inbox is not None):
        raise typer.Exit(code=1)


@app.command("domain-check")
def domain_check_command(
    domain: Annotated[
        str | None, typer.Argument(help="Another domain than the one in HV_MAIL_FROM.")
    ] = None,
    selector: Annotated[
        list[str] | None, typer.Option(help="A name a DKIM key is kept under. Give it again.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="For a script.")] = False,
) -> None:
    """Check SPF, DKIM and DMARC of the domain emails come from, and say what to add."""
    _require_env(repo_root())
    settings = load_mail_settings()
    code = run_domain_check(
        console, settings, domain=domain, selectors=selector or (), as_json=as_json
    )
    raise typer.Exit(code=code)


@app.command("code-images")
def code_images_command(
    names: Annotated[
        list[str] | None, typer.Argument(help="Only these: python, node, java, cpp, go, csharp.")
    ] = None,
) -> None:
    """Build the images candidates' code is run in (ADR-0141): about 1 GB for all of them, and
    2.3 GB of base images that can be removed afterwards."""
    wrong = unknown(names or ())
    if wrong:
        console.print(
            f"There is no image called {', '.join(wrong)}. Known: {', '.join(CODE_IMAGES)}."
        )
        raise typer.Exit(code=2)
    docker = shutil.which("docker")
    if docker is None:
        console.print("Docker isn't installed, or isn't on the PATH.")
        raise typer.Exit(code=1)
    raise typer.Exit(build_images(console, repo_root(), names or CODE_IMAGES, docker=docker))


@app.command("code-runner")
def code_runner_command() -> None:
    """Run candidates' code in locked-down containers until this is stopped (ADR-0141). Without
    it everything goes on and every answer says that its code wasn't run."""
    _require_env(repo_root())
    raise typer.Exit(run_runner())


@app.command("voice-check")
def voice_check(
    text: Annotated[
        str | None, typer.Option(help="What to say: at most 120 characters, as it is paid for.")
    ] = None,
    out: Annotated[Path | None, typer.Option(help="The WAV file to write.")] = None,
    backup: Annotated[bool, typer.Option(help="Only the backup vendor speaks.")] = False,
) -> None:
    """Say one sentence with the interviewer's voice (ElevenLabs, or its backup) into a file."""
    command = [sys.executable, "-m", "hirevion_interview_agent.voice_check"]
    command += ["--text", text] if text else []
    command += ["--out", str(out)] if out else []
    command += ["--backup"] if backup else []
    done = subprocess.run(command, check=False)  # noqa: S603 - our own module
    raise typer.Exit(code=done.returncode)


@app.command("voice-sheet")
def voice_sheet(
    yes: Annotated[bool, typer.Option("--yes", help="Speak: this is a paid service.")] = False,
    backup: Annotated[bool, typer.Option(help="The backup vendor's voice.")] = False,
    group: Annotated[
        str | None, typer.Option(help="Only the groups whose name holds this.")
    ] = None,
    results: Annotated[
        list[Path] | None, typer.Option(help="A listener's results file; give one or two.")
    ] = None,
    apply: Annotated[bool, typer.Option(help="Write the corrections to the word list.")] = False,
) -> None:
    """Make a page to check by ear how the voice says technical terms, and read its results.

    Without --yes it only says how many characters it would take."""
    command = [sys.executable, "-m", "hirevion_interview_agent.voice_sheet"]
    command += ["--yes"] if yes else []
    command += ["--backup"] if backup else []
    command += ["--group", group] if group else []
    for path in results or []:
        command += ["--results", str(path)]
    command += ["--apply"] if apply else []
    done = subprocess.run(command, check=False)  # noqa: S603 - our own module
    raise typer.Exit(code=done.returncode)


@app.command("eval-stt")
def eval_stt(
    recordings: Annotated[
        Path | None, typer.Option("--set", help="The folder of recordings with its set.json.")
    ] = None,
    yes: Annotated[bool, typer.Option("--yes", help="Send them: this is a paid service.")] = False,
    backup: Annotated[bool, typer.Option(help="Measure the backup recogniser too.")] = True,
    report: Annotated[Path | None, typer.Option(help="Also write the results here.")] = None,
    script: Annotated[
        Path | None, typer.Option(help="Write the reading script for the speakers here, and stop.")
    ] = None,
) -> None:
    """Measure speech recognition on your own recordings: words and technical terms wrong, by
    accent, microphone and noise. Without --yes it only says how long and how much."""
    command = [sys.executable, "-m", "hirevion_voice_bench.stt_eval"]
    command += ["--set", str(recordings)] if recordings else []
    command += ["--yes"] if yes else []
    command += [] if backup else ["--no-backup"]
    command += ["--report", str(report)] if report else []
    command += ["--script", str(script)] if script else []
    done = subprocess.run(command, check=False)  # noqa: S603 - our own module
    raise typer.Exit(code=done.returncode)


@app.command()
def hosts() -> None:
    """Point *.hirevion.localhost at this PC in the Windows hosts file (asks for admin)."""
    missing = ensure_hosts(HOSTS_PATH, Path(tempfile.gettempdir()), _elevated_copy)
    if missing:
        console.print("These names still don't resolve to this PC: " + ", ".join(missing))
        raise typer.Exit(code=1)
    console.print("All *.hirevion.localhost names resolve to this PC.")


@app.command("trust-ca")
def trust_ca() -> None:
    """Trust Caddy's local certificate authority for your Windows user (Windows asks)."""
    root = repo_root()
    _require_env(root)
    (root / LOCAL_CA_PATH).parent.mkdir(parents=True, exist_ok=True)
    if _run_stream(export_ca_command(root)) != 0:
        console.print("Could not copy the certificate out of Caddy; is `uv run hv up` running?")
        raise typer.Exit(code=1)
    raise typer.Exit(code=_run_stream(trust_ca_command(root / LOCAL_CA_PATH)))


@app.command()
def smoke(
    obs: Annotated[bool, typer.Option("--obs", help="Also check Grafana and GlitchTip.")] = False,
) -> None:
    """Prove each local service works with a real round-trip."""
    root = repo_root()
    values = _require_env(root)
    results = run_smoke(root, values, obs)
    _print_results("Hirevion smoke checks", results)
    if any(result.status == "fail" for result in results):
        raise typer.Exit(code=1)


def run_load_test(**options: Any) -> Report:
    return asyncio.run(load_test(**options))


@app.command("load-data")
def load_data_command(
    organizations: Annotated[int, typer.Option(min=1, max=200, help="How many companies.")] = 20,
    candidates: Annotated[int, typer.Option(min=100, help="Candidates in all of them.")] = 50_000,
    interviews: Annotated[int, typer.Option(min=0, help="Finished interviews.")] = 5_000,
) -> None:
    """Fill the development database with made-up companies, candidates and interviews, so that a
    load test measures something real. The development company gets the largest share."""
    from .load_data import Amounts, LoadDataError, load_data

    environment = _require_env(repo_root()).get("HV_ENVIRONMENT", "development")
    amounts = Amounts(organizations, candidates, interviews)
    try:
        there = asyncio.run(load_data(amounts, environment, typer.echo))
    except LoadDataError as error:
        typer.echo(str(error))
        raise typer.Exit(code=1) from None
    typer.echo(", ".join(f"{count} {table}" for table, count in there.items()))


@app.command("load")
def load_command(
    users: Annotated[int, typer.Option(min=1, max=500, help="Concurrent virtual users.")] = 3,
    duration: Annotated[
        float, typer.Option(min=1, help="Seconds measured, after a 1-second warm-up.")
    ] = 30.0,
    base_url: Annotated[
        str, typer.Option(help="The API instance under test (see docs/runbooks/load-testing.md).")
    ] = "http://127.0.0.1:8010",
    email: Annotated[str, typer.Option(help="A seeded user (`hv seed-identity`).")] = (
        DEFAULT_EMAIL
    ),
    origin: Annotated[str, typer.Option(help="An origin the API allows sign-in from.")] = (
        DEFAULT_ORIGIN
    ),
    p95_ms: Annotated[
        float,
        typer.Option("--budget-p95-ms", min=1, help="UI reads' p95 (reports keep their own)."),
    ] = 200.0,
    max_error_rate: Annotated[
        float,
        typer.Option(
            "--max-error-rate", min=0, max=1, help="The share of requests that may fail (0-1)."
        ),
    ] = 0.01,
    seed_value: Annotated[int, typer.Option("--seed", help="The request order's seed.")] = 1,
    mix: Annotated[
        Mix,
        typer.Option(help="`reads`: the lists. `mixed`: a working day, on `hv load-data`'s data."),
    ] = "reads",
    json_out: Annotated[Path | None, typer.Option("--json", help="Write the report here.")] = None,
) -> None:
    """Load-test one API instance on the mock profile: recruiter reads, p95 per route (ADR-0067)."""
    root = repo_root()
    values = _require_env(root)
    password = os.environ.get("HV_SEED_PASSWORD") or values.get("HV_SEED_PASSWORD", "")
    if not password:
        console.print("Set HV_SEED_PASSWORD in .env and run `uv run hv seed-identity` first.")
        raise typer.Exit(code=1)
    if json_out is not None and not json_out.parent.is_dir():
        console.print(f"There is no folder {escape(str(json_out.parent))} for the report.")
        raise typer.Exit(code=1)
    ca = root / LOCAL_CA_PATH
    verify: bool | ssl.SSLContext = True
    if base_url.startswith("https://") and ca.exists():
        verify = ssl.create_default_context(cafile=str(ca))
    try:
        report = run_load_test(
            base_url=base_url,
            email=email,
            password=password,
            origin=origin,
            users=users,
            duration=duration,
            seed=seed_value,
            verify=verify,
            mix=mix,
        )
    except LoadError as error:
        console.print(escape(str(error)))
        raise typer.Exit(code=1) from None
    table = Table(
        Column("Route", no_wrap=True, min_width=10),
        "Requests",
        "Errors",
        "p50 ms",
        "p95 ms",
        "p99 ms",
        "Max ms",
        "Statuses",
        title=f"{users} users, {report.elapsed:.0f} s",
    )
    for name, stats in sorted(report.routes.items()):
        table.add_row(
            name,
            str(stats.count),
            str(stats.errors),
            f"{stats.p50:.1f}",
            f"{stats.p95:.1f}",
            f"{stats.p99:.1f}",
            f"{stats.max:.1f}",
            " ".join(f"{code}x{n}" for code, n in sorted(stats.statuses.items())),
        )
    console.print(table)
    console.print(
        f"{report.total} requests, {report.throughput:.1f}/s, errors {report.error_rate:.2%}"
    )
    budget = Budget(p95_ms, max_error_rate, per_route=route_budgets(RECRUITER_READS))
    found = breaches(report, budget)
    if json_out is not None:
        try:
            json_out.write_text(json.dumps(report.as_dict(), indent=2) + "\n", encoding="utf-8")
        except OSError as error:
            found.append(f"the report couldn't be written ({error.strerror})")
    if limited(report):
        console.print(
            f"{limited(report)} answers were 429: the rate limiter was measured. Start the instance"
            " under test with HV_API_IP_RATE_LIMIT raised (docs/runbooks/load-testing.md)."
        )
    for line in found:
        console.print(f"[red]Over budget:[/red] {escape(line)}")
    if found:
        raise typer.Exit(code=1)


def _blob_service() -> BlobServiceClient:
    """The blob service the API uses (its own storage settings)."""
    settings = load_storage_settings()
    credential = {
        "account_name": settings.azure_storage_account,
        "account_key": settings.azure_storage_key.get_secret_value(),
    }
    return BlobServiceClient(account_url=settings.internal_endpoint, credential=credential)


def _live_container() -> AzureContainer:
    return AzureContainer(_blob_service(), load_storage_settings().azure_storage_container)


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


@app.command("backup")
def backup_command(
    to: Annotated[
        Path | None, typer.Option(help="The new backup folder (default: a dated one).")
    ] = None,
) -> None:
    """Back up the database and the blobs into a folder with a manifest (ADR-0068)."""
    root = repo_root()
    values = _require_env(root)
    folder = to or root / BACKUP_FOLDER / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    try:
        manifest = take_backup(root, values["POSTGRES_DB"], folder, _live_container())
    except BackupError as error:
        console.print(f"Backup failed: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    rows = sum(manifest.inventory.tables.values())
    blob_bytes = sum(b.size for b in manifest.blobs)
    console.print(f"Backed up to {escape(str(folder))}")
    console.print(
        f"Database {manifest.database} at migration {manifest.inventory.migration}: "
        f"{len(manifest.inventory.tables)} tables, {rows} rows,"
        f" dump {_megabytes(manifest.dump_bytes)}"
    )
    console.print(f"Blobs: {len(manifest.blobs)}, {_megabytes(blob_bytes)}")
    console.print(
        "Keep .env apart (a password manager): it isn't in the backup, and holds the keys."
    )


@app.command("backups")
def scheduled_backups(
    action: Annotated[str, typer.Argument(help="start, stop, list, run, test, check or fetch.")],
    name: Annotated[str, typer.Argument(help="For fetch: a name `list` gives.")] = "newest",
    to: Annotated[
        Path | None, typer.Option(help="For fetch: the new folder (default: a dated one).")
    ] = None,
) -> None:
    """The scheduled, encrypted backups and their tested restores (ADR-0139)."""
    root = repo_root()
    _require_env(root)
    folder = to or root / BACKUP_FOLDER / f"fetched-{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    try:
        command = scheduled_command(root, action, name, folder)
    except BackupError as error:
        console.print(escape(str(error)))
        raise typer.Exit(code=2) from None
    raise typer.Exit(code=subprocess.run(command, check=False).returncode)  # noqa: S603


def restore_backup(
    root: Path, folder: Path, values: dict[str, str], other_database: bool
) -> RestoreResult:
    return restore(
        root,
        values["POSTGRES_DB"],
        folder,
        _live_container(),
        chains=audit_chains,
        other_database=other_database,
    )


@app.command("restore")
def restore_command(
    folder: Annotated[Path, typer.Argument(help="A folder made by `hv backup`.")],
    yes: Annotated[bool, typer.Option("--yes", help="Replace the data: no going back.")] = False,
    other_database: Annotated[
        bool, typer.Option("--other-database", help="Allow a backup of another database.")
    ] = False,
) -> None:
    """Replace the local database and blobs with a backup (stop the API and workers first)."""
    root = repo_root()
    values = _require_env(root)
    environment = os.environ.get("HV_ENVIRONMENT") or values.get("HV_ENVIRONMENT", "development")
    if environment == "production":
        console.print("Refusing to restore over a production environment from this tool.")
        raise typer.Exit(code=1)
    if not yes:
        console.print(
            "This replaces the local database and blobs with the backup. The backup is restored"
            " into a database of its own and checked first; the live one is swapped out only"
            " if it matches. Stop the API and workers, then run it again with --yes."
        )
        raise typer.Exit(code=1)
    try:
        result = restore_backup(root, folder, values, other_database)
    except BackupError as error:
        console.print(f"Restore refused: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    for line in result.problems:
        console.print(f"[red]Mismatch:[/red] {escape(line)}")
    if result.previous:
        console.print(f"The database before the restore is kept as {result.previous}.")
    if result.extra:
        listing = folder / "extra-blobs.txt"
        listing.write_text("\n".join(result.extra) + "\n", encoding="utf-8")
        console.print(
            f"{len(result.extra)} blob(s) in storage aren't in the backup (added after it);"
            f" they were left in place and are listed in {escape(str(listing))}."
        )
    if result.problems:
        raise typer.Exit(code=1)
    console.print(
        "Restored: the migration, policies, row counts, audit chains and every backed-up blob"
        " match the backup."
    )


@app.command("dr-drill")
def dr_drill_command(
    keep: Annotated[bool, typer.Option("--keep", help="Keep the drill's backup.")] = False,
) -> None:
    """Back up, restore into scratch copies, check everything, then delete the copies."""
    root = repo_root()
    values = _require_env(root)
    scratch = AzureContainer(_blob_service(), drill_container())
    try:
        result = drill(
            root,
            values["POSTGRES_DB"],
            root / BACKUP_FOLDER,
            live=_live_container(),
            scratch=Scratch(store=scratch, create=scratch.create, delete=scratch.delete),
            chains=audit_chains,
            keep=keep,
        )
    except BackupError as error:
        console.print(f"Drill failed: {escape(str(error))}")
        raise typer.Exit(code=1) from None
    table = Table("Step", "Seconds", title="Recovery drill")
    for step, seconds in result.timings.items():
        table.add_row(step, f"{seconds:.1f}")
    console.print(table)
    if result.manifest is not None:
        inventory_ = result.manifest.inventory
        console.print(
            f"{len(inventory_.tables)} tables, {sum(inventory_.tables.values())} rows,"
            f" {inventory_.policies} policies, {len(result.manifest.blobs)} blobs"
            f" ({_megabytes(sum(b.size for b in result.manifest.blobs))})"
        )
    for line in result.problems:
        console.print(f"[red]Mismatch:[/red] {escape(line)}")
    where = escape(str(result.folder))
    console.print(f"The backup is kept in {where}." if result.kept else "The backup was removed.")
    if result.problems:
        raise typer.Exit(code=1)
    console.print(
        "Restored copy matches: migration, RLS policies, row counts, audit chains and blobs."
    )


def _copy_to_clipboard(text: str) -> None:
    subprocess.run(["clip.exe"], input=text, text=True, check=True)  # noqa: S607


def _print_qr(link: str) -> None:
    segno.make(link, error="l").terminal(compact=True)


def find_cloudflared() -> str | None:
    """cloudflared on PATH, or where winget installs it."""
    found = shutil.which("cloudflared")
    if found:
        return found
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES")):
        candidate = Path(base or "") / "cloudflared" / "cloudflared.exe"
        if base and candidate.exists():
            return str(candidate)
    return None


class _Tunnel:
    """A running cloudflared quick tunnel; cloudflared logs to stderr."""

    def __init__(self, command: list[str]) -> None:
        self._process = subprocess.Popen(  # noqa: S603
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def lines(self) -> Iterator[str]:
        if self._process.stderr is not None:
            yield from self._process.stderr

    def wait(self) -> int:
        return self._process.wait()

    def terminate(self) -> None:
        self._process.terminate()


def _start_tunnel(command: list[str]) -> _Tunnel:
    return _Tunnel(command)


def _livekit_keys(values: dict[str, str]) -> tuple[str, str]:
    key, secret = values.get("LIVEKIT_API_KEY", ""), values.get("LIVEKIT_API_SECRET", "")
    if not key or not secret:
        console.print("LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be set in .env.")
        raise typer.Exit(code=1)
    return key, secret


@app.command("lk-token")
def lk_token(
    room: Annotated[str, typer.Option(help="Room to join.")],
    identity: Annotated[str, typer.Option(help="Participant identity.")],
    camera_only: Annotated[
        bool, typer.Option("--camera-only", help="Only allow publishing a camera (third eye).")
    ] = False,
    ttl: Annotated[int, typer.Option(help="Seconds the token stays valid.")] = 600,
    copy: Annotated[
        bool, typer.Option("--copy", help="Copy the token to the clipboard instead of printing.")
    ] = False,
) -> None:
    """Mint a short-lived LiveKit token for the local stack (development only)."""
    key, secret = _livekit_keys(_require_env(repo_root()))
    grants = Grants.camera_only(room) if camera_only else Grants.participant(room)
    token = build_token(
        key,
        secret,
        identity=identity,
        name=identity,
        grants=grants,
        ttl_seconds=ttl,
        now=int(time.time()),
    )
    if copy:
        _copy_to_clipboard(token)
        console.print(f"Token for {identity} in {room} copied to the clipboard (valid {ttl} s).")
    else:
        typer.echo(token)


@app.command("eye-tunnel")
def eye_tunnel(
    room: Annotated[str, typer.Option(help="Room the phone joins.")] = "spike",
    ttl: Annotated[int, typer.Option(help="Seconds the phone's token stays valid.")] = 900,
    page_only: Annotated[
        bool,
        typer.Option(
            "--page-only",
            help="Mint no token: open the tunnel for real pairing (the desktop's QR code).",
        ),
    ] = False,
) -> None:
    """Open the third-eye page to a phone through a Cloudflare quick tunnel (development only)."""
    values = _require_env(repo_root())
    key, secret = _livekit_keys(values)
    node_ip = values.get("LIVEKIT_NODE_IP", "")
    if not is_lan_ip(node_ip):
        detected = detect_lan_ip(route_probe)
        hint = (
            f"this PC's LAN address looks like {detected}"
            if detected
            else "find this PC's LAN address with `ipconfig`"
        )
        console.print(
            f"LIVEKIT_NODE_IP is {node_ip or 'not set'}, so a phone can't reach LiveKit's media "
            f"ports. Set it in .env ({hint}), then run `uv run hv up`."
        )
        raise typer.Exit(code=1)
    cloudflared = find_cloudflared()
    if cloudflared is None:
        console.print(
            f"cloudflared is not installed. Run `{CLOUDFLARED_INSTALL}`, then open a new terminal."
        )
        raise typer.Exit(code=1)

    tunnel = _start_tunnel([cloudflared, "tunnel", "--no-autoupdate", "--url", TUNNEL_TARGET])
    try:
        url = next(filter(None, map(parse_tunnel_url, tunnel.lines())), None)
        if url is None:
            console.print("cloudflared stopped before reporting a tunnel address.")
            raise typer.Exit(code=1)
        if page_only:
            # SP-13: the API issues the pairing; its QR code must point at this tunnel.
            console.print("Set this in .env and restart the API, then pair from the desktop:")
            typer.echo(f"HV_THIRD_EYE_URL={url}")
            console.print("Keep this running while you test; press Ctrl+C to close the tunnel.")
            tunnel.wait()
            return
        token = build_token(
            key,
            secret,
            identity=f"third-eye-{secrets.token_hex(3)}",
            name="Third eye",
            grants=Grants.camera_only(room),
            ttl_seconds=ttl,
            now=int(time.time()),
        )
        link = phone_link(url, token)
        console.print(f"Open this on a phone on the same Wi-Fi (valid {ttl // 60} minutes):")
        typer.echo(link)
        _print_qr(link)
        console.print("Keep this running while you test; press Ctrl+C to close the tunnel.")
        tunnel.wait()
    except KeyboardInterrupt:
        pass
    finally:
        tunnel.terminate()
