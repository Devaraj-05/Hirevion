"""The cloud's front door has the same routes as the local one: a route added there and forgotten
here would work on a developer's PC and be missing in production."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "infrastructure" / "local" / "caddy" / "Caddyfile"
CLOUD = ROOT / "infra" / "images" / "edge" / "Caddyfile"


def site(text: str, head: str) -> str:
    """The block of one host."""
    start = text.index(head)
    end = text.index("\n}\n", start)
    return text[start:end]


def routes(block: str) -> dict[str, str]:
    """Each path of a host, and what answers it."""
    found: dict[str, str] = {}
    for path, body in re.findall(
        r"^\thandle ?(\S*) \{\n(.*?)^\t\}", block, re.DOTALL | re.MULTILINE
    ):
        if "respond 404" in body:
            to = "nothing"
        elif "import api" in body or ":8000" in body:
            to = "api"
        elif "import livekit" in body or "livekit:7880" in body:
            to = "livekit"
        elif "import web" in body or ":3000" in body:
            to = "web"
        elif "/srv/third-eye" in body or ":5174" in body:
            to = "third eye"
        else:
            to = body.strip()
        found[path] = to
    return found


def test_every_host_has_the_same_routes_as_locally() -> None:
    local, cloud = (path.read_text(encoding="utf-8") for path in (LOCAL, CLOUD))
    for name, host in (("app", "APP"), ("candidate", "CANDIDATE"), ("eye", "EYE")):
        here = routes(site(local, f"{name}.hirevion.localhost {{"))
        # Nothing answers /ws/ any more; the local file still names it.
        here.pop("/ws/*", None)
        assert here, name
        assert routes(site(cloud, f"https://{{${host}_HOST}}:8443 {{")) == here, name


def test_every_host_checks_who_is_asking() -> None:
    cloud = CLOUD.read_text(encoding="utf-8")
    for host in ("APP", "CANDIDATE", "API", "EYE", "LIVEKIT", "STORAGE"):
        assert "import tls" in site(cloud, f"https://{{${host}_HOST}}:8443 {{"), host
    assert "@stranger not header X-Azure-FDID {$FRONT_DOOR_ID}\n\terror @stranger 403" in cloud
    # Without this Caddy asks last, and lets everybody in. test_edge_running.py tries it.
    assert "\torder error first\n" in cloud
