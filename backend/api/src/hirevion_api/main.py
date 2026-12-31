"""The ASGI app uvicorn serves: `uvicorn hirevion_api.main:app` (or `uv run hv api`)."""

from importlib.metadata import version

from fastapi.routing import iter_route_contexts
from sqlalchemy.orm import configure_mappers

from hirevion_api.app import create_app
from hirevion_core.logging import configure_logging
from hirevion_core.steady import settle
from hirevion_core.telemetry import setup_telemetry


def ready() -> None:
    """What would otherwise happen with the first request, and everybody waiting for it."""
    configure_mappers()
    for _ in iter_route_contexts(app.routes):  # FastAPI prepares a route when it is looked at
        pass
    settle()


configure_logging()
app = create_app(
    telemetry=setup_telemetry("hirevion-api", service_version=version("hirevion-api")), ready=ready
)
