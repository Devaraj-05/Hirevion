"""Fills in the ${NAMES} of the manifests that `kubectl kustomize` prints.

    kubectl kustomize infra/k8s/overlays/production |
        python infra/scripts/render.py release.json --version 1.4.0 > release.yaml

`release.json` is `tofu output -json release`, with the few answers of
k8s/overlays/<name>/answers.json added to it. A name without a value stops the release: better now
than in a pod that starts with an empty address. `${env:...}` belongs to the collector and stays.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

NAME = re.compile(r"\$\{([A-Z][A-Z0-9_]*)\}")


def values_from(release: dict[str, object], version: str) -> dict[str, str]:
    """The flat list of names, with those that follow from others."""
    given = dict(release)
    clients = given.pop("CLIENT_IDS", {})
    assert isinstance(clients, dict)  # noqa: S101 (Terraform's output)
    values = {name: str(value) for name, value in given.items()}
    for service, client in clients.items():
        values[f"CLIENT_ID_{str(service).upper().replace('-', '_')}"] = str(client)
    values["VERSION"] = version
    # Only production has the safety catches of "production" switched on by itself; staging is
    # meant to behave the same (hirevion_core: open_apps, tokens, app_check).
    values["HV_ENVIRONMENT"] = "development" if values["ENVIRONMENT"] == "dev" else "production"
    if values["LIVEKIT_MODE"] == "self_hosted":
        values["LIVEKIT_UPSTREAM"] = "livekit.hirevion-media:7880"
        values["LIVEKIT_URL"] = "ws://livekit.hirevion-media:7880"
        values["LIVEKIT_PUBLIC_URL"] = f"wss://livekit.{values['DOMAIN']}"
        values["EGRESS_OUTPUT"] = "local"
        values["LIVEKIT_AUTO_CREATE"] = "false"
    else:
        # LiveKit Cloud's address, from k8s/overlays/<name>/answers.json. Its recorder writes only
        # to an account with a key, which we don't have, so it records nothing (ADR-0171).
        cloud = values.get("LIVEKIT_CLOUD_HOST", "")
        if not cloud:
            raise SystemExit("livekit_mode is cloud: LIVEKIT_CLOUD_HOST is missing")
        values["LIVEKIT_UPSTREAM"] = f"https://{cloud}"
        values["LIVEKIT_URL"] = values["LIVEKIT_PUBLIC_URL"] = f"wss://{cloud}"
        values["EGRESS_OUTPUT"] = "off"
    return values


def render(text: str, values: dict[str, str]) -> str:
    missing = sorted({name for name in NAME.findall(text) if not values.get(name)})
    if missing:
        raise SystemExit(f"no value for: {', '.join(missing)}")
    return NAME.sub(lambda found: values[found.group(1)], text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("release", type=Path, nargs="+", help="JSON files; later ones win")
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}", args.version):
        raise SystemExit("a version is letters, digits, dots and dashes")
    given: dict[str, object] = {}
    for path in args.release:
        given |= json.loads(path.read_text(encoding="utf-8"))
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")  # type: ignore[union-attr]
    sys.stdout.write(render(sys.stdin.read(), values_from(given, args.version)))


if __name__ == "__main__":
    main()
