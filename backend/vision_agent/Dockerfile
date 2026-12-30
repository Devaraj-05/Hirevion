# syntax=docker/dockerfile:1
# The watcher of the third eye's picture: a LiveKit agent. Build from the repository root:
#   docker build -f backend/vision_agent/Dockerfile -t hirevion-vision-agent .

FROM ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 AS uv

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_CONCURRENT_DOWNLOADS=4 \
    UV_HTTP_TIMEOUT=120 \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
# Every workspace member's pyproject.toml is needed to check the lock; only core and this ship.
COPY pyproject.toml uv.lock ./
COPY tools/devcli/pyproject.toml tools/devcli/
COPY tools/voice_bench/pyproject.toml tools/voice_bench/
COPY tools/interview-simulator/pyproject.toml tools/interview-simulator/
COPY backend/api/pyproject.toml backend/api/
COPY backend/interview_agent/pyproject.toml backend/interview_agent/
COPY backend/core backend/core
COPY backend/vision_agent backend/vision_agent
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package hirevion-vision-agent

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
# Debian's security fixes published since the base image was built, and the graphics libraries
# MediaPipe loads even when it only uses the processor.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libegl1 libgles2 libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hirevion
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    MPLCONFIGDIR=/tmp/matplotlib \
    PYTHONUNBUFFERED=1
USER 10001
# The agent server's own health page: it answers 503 when the connection to LiveKit is lost.
EXPOSE 8081
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --retries=4 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/', timeout=2)"]
CMD ["python", "-m", "hirevion_vision_agent.agent", "start"]
