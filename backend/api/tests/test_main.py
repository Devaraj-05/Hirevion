"""The app as uvicorn serves it."""

import os
import subprocess
import sys

CHECK = """
import asyncio, gc
from hirevion_api.main import app
from hirevion_core.models import Interview
from httpx import ASGITransport, AsyncClient
from sqlalchemy import inspect

async def main():
    async with app.router.lifespan_context(app):
        left = len(gc.get_objects())
        at = "http://api.hirevion.localhost"
        async with AsyncClient(transport=ASGITransport(app), base_url=at) as client:
            answer = await client.get("/api/v1/nothing-here")  # looks through every route
        made = len(gc.get_objects()) - left
        configured = inspect(Interview).configured
        print("found", gc.get_freeze_count(), left, configured, answer.status_code, made)

asyncio.run(main())
"""


def test_nobody_waits_for_what_can_be_done_before_the_first_request() -> None:
    """Python looks through every object it knows from time to time, and everybody's requests wait
    meanwhile: 0.2 to 0.3 s with the API's half a million (ADR-0132). FastAPI prepares its routes
    when somebody asks for one: 2 s, with everybody waiting."""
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
    _, frozen, left, configured, status, made = found.split()
    assert int(frozen) > 300_000
    assert int(left) < 10_000
    assert configured == "True"
    assert status == "404"
    assert int(made) < 5_000
