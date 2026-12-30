"""The edge's container as it would run in the cluster. It needs the built image:

docker build -f infra/images/edge/Dockerfile -t hirevion-edge .
EDGE_IMAGE=hirevion-edge pytest infra/tests/test_edge_running.py
"""

from __future__ import annotations

import datetime
import http.client
import os
import ssl
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

IMAGE = os.environ.get("EDGE_IMAGE", "")
CADDYFILE = Path(__file__).resolve().parents[1] / "images" / "edge" / "Caddyfile"
HOSTS = {
    name: f"{name.lower()}.hirevion.example"
    for name in ("APP", "CANDIDATE", "API", "EYE", "LIVEKIT", "STORAGE")
}

pytestmark = pytest.mark.skipif(not IMAGE, reason="set EDGE_IMAGE to the built image")


def docker(*arguments: str) -> str:
    return subprocess.run(  # noqa: S603
        ["docker", *arguments],  # noqa: S607
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()


def certificate(folder: Path) -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "hirevion.example")])
    now = datetime.datetime.now(datetime.UTC)
    made = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    (folder / "tls.crt").write_bytes(made.public_bytes(serialization.Encoding.PEM))
    (folder / "tls.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    for file in folder.iterdir():
        file.chmod(0o644)  # the program isn't root


@pytest.fixture(scope="module")
def port(tmp_path_factory: pytest.TempPathFactory) -> Iterator[int]:
    tls = tmp_path_factory.mktemp("tls")
    certificate(tls)
    settings = {f"{name}_HOST": host for name, host in HOSTS.items()}
    # Nobody listens there: a request that is let through ends in 502.
    settings |= {f"{name}_UPSTREAM": "127.0.0.1:9" for name in ("API", "WEB", "LIVEKIT", "STORAGE")}
    settings |= {"FRONT_DOOR_ID": "ours", "STORAGE_CONTAINER": "hirevion"}
    given = [part for name, value in settings.items() for part in ("-e", f"{name}={value}")]
    limits = (
        "--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --memory 200m"
    )
    container = docker(
        *("run", "-d", *limits.split(), *given, "-p", "127.0.0.1::8443"),
        *("-v", f"{tls}:/tls:ro", "-v", f"{CADDYFILE}:/etc/caddy/Caddyfile:ro", IMAGE),
    )
    try:
        address = docker("port", container, "8443/tcp").splitlines()[0]
        found = int(address.rsplit(":", 1)[1])
        for _ in range(60):
            try:
                ask(found, "EYE", "/", "ours")
                break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail(docker("logs", container))
        yield found
    finally:
        docker("rm", "-f", container)


def ask(port: int, host: str, path: str, door: str | None) -> int:
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    connection = _Named("127.0.0.1", port, timeout=10, context=context)
    connection.name = HOSTS[host]
    headers = {"Host": HOSTS[host]} | ({"X-Azure-FDID": door} if door else {})
    try:
        connection.request("GET", path, headers=headers)
        return connection.getresponse().status
    finally:
        connection.close()


class _Named(http.client.HTTPSConnection):
    """Connects to this PC and asks for the host by its name, as Front Door does."""

    name = ""

    def connect(self) -> None:
        http.client.HTTPConnection.connect(self)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.name)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("door", ["somebody-elses", None])
def test_only_our_front_door_gets_in(port: int, host: str, door: str | None) -> None:
    for path in ("/", "/api/v1/portal/x", "/rtc", "/hirevion/x"):
        assert ask(port, host, path, door) == 403, path


def test_ours_gets_the_third_eyes_page_and_reaches_the_api(port: int) -> None:
    assert ask(port, "EYE", "/", "ours") == 200
    assert ask(port, "EYE", "/api/v1/jobs", "ours") == 404
    assert ask(port, "API", "/api/v1/health/ready", "ours") == 502
    assert ask(port, "CANDIDATE", "/api/v1/jobs", "ours") == 404
