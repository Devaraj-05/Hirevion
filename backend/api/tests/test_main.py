"""The app as uvicorn serves it."""

import os
import subprocess
import sys

CHECK = """
import asyncio, gc
from hirevion_api.main import app
from hirevion_core.models import Interview
from sqlalchemy import inspect

async def main():
    async with app.router.lifespan_context(app):
        left = len(gc.get_objects())
        print("found", gc.get_freeze_count(), left, inspect(Interview).configured)

asyncio.run(main())
"""


def test_a_request_never_waits_for_a_collection_over_the_loaded_code() -> None:
    """Python looks through every object it knows from time to time, and everybody's requests wait
    meanwhile: 0.2 to 0.3 s with the API's half a million (ADR-0132)."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", CHECK],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
        env={
            **os.environ,
            # Connections open with the first query, and there is none.
            **dict.fromkeys(
                (
                    "POSTGRES_USER",
                    "POSTGRES_DB",
                    "POSTGRES_PASSWORD",
                    "POSTGRES_ADMIN_PASSWORD",
                    "POSTGRES_APP_PASSWORD",
                    "POSTGRES_RELAY_PASSWORD",
                    "VALKEY_PASSWORD",
                ),
                "unused",
            ),
            "HV_API_RUN_WORKERS": "false",
            "HV_HIBP_ENABLED": "false",
            "HV_ENVIRONMENT": "development",
        },
    )
    assert done.returncode == 0, done.stderr[-2_000:]
    # The log goes to the same place.
    found = next(line for line in done.stdout.splitlines() if line.startswith("found "))
    _, frozen, left, configured = found.split()
    assert int(frozen) > 300_000
    assert int(left) < 10_000
    assert configured == "True"
