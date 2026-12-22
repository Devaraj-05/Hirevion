"""What a candidate's computer needs, in one place (Q17, Q18; ADR-0110).

`computer_requirements.json` holds the numbers and why each was chosen. The invitation email and
the candidate portal print `system_requirements()`. The desktop app can't import this package, so
its checks repeat the numbers and its tests compare them with the JSON file
(`src/checks/requirements.test.ts`, `crates/system-check/src/classify.rs`).
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

THIRD_EYE_REQUIREMENT = "A smartphone with a camera, on the same Wi-Fi, as a second camera"


@lru_cache(maxsize=1)
def computer_requirements() -> dict[str, Any]:
    """The definition itself. Read only: every caller shares it."""
    source = files("hirevion_core.interviews") / "computer_requirements.json"
    loaded: dict[str, Any] = json.loads(source.read_text(encoding="utf-8"))
    return loaded


def system_requirements() -> tuple[str, ...]:
    """The lines a candidate reads, in the order they can act on them."""
    needs = computer_requirements()
    windows, memory, disk = needs["windows"], needs["memory"], needs["disk"]
    camera, network = needs["camera"], needs["network"]
    return (
        f"{windows['recommended_name']}, or {windows['minimum_name']}, 64-bit or ARM",
        f"A webcam ({camera['minimum_width']} x {camera['minimum_height']} or better), "
        "a microphone, and speakers or a headset",
        f"{memory['minimum_free_gb']} GB of free memory "
        f"({memory['recommended_free_gb']} GB recommended)",
        f"{disk['minimum_free_gb']} GB of free disk space "
        f"({disk['recommended_free_gb']} GB recommended)",
        f"Internet with at least {network['minimum_upload_mbps']} Mbps upload "
        f"({network['recommended_upload_mbps']} Mbps recommended)",
        "A quiet, well-lit room where you can be alone",
    )


def portal_requirements() -> list[str]:
    """The portal's download page serves every interview, so the phone is named as a maybe."""
    return [*system_requirements(), f"{THIRD_EYE_REQUIREMENT} (if asked)"]
