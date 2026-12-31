"""The ASGI app uvicorn serves: `uvicorn hirevion_api.main:app` (or `uv run hv api`)."""

from importlib.metadata import version

from sqlalchemy.orm import configure_mappers

from hirevion_api.app import create_app
from hirevion_core.logging import configure_logging
from hirevion_core.steady import settle
from hirevion_core.telemetry import setup_telemetry


def ready() -> None:
    configure_mappers()  # the first query would do it, with somebody waiting
    settle()


configure_logging()
app = create_app(
    telemetry=setup_telemetry("hirevion-api", service_version=version("hirevion-api")), ready=ready
)
