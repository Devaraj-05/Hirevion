# syntax=docker/dockerfile:1
# The interviewer: a LiveKit agent that listens, thinks and speaks. Build from the repository root:
#   docker build -f backend/interview_agent/Dockerfile -t hirevion-interview-agent .
# One container holds several interviews at once (HV_AGENT_MAX_SESSIONS). When it is told to stop
# it takes no new interview and lets the running ones finish, so give it hours, not seconds
# (infra/k8s/base/agents.yaml).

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
COPY backend/vision_agent/pyproject.toml backend/vision_agent/
COPY backend/core backend/core
COPY backend/interview_agent backend/interview_agent
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package hirevion-interview-agent

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
# Debian's security fixes published since the base image was built.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hirevion
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    HF_HOME=/app/models \
    PYTHONUNBUFFERED=1
# The turn detector's model, for HV_TURN_DETECTION=multilingual: part of the image, so a new
# container asks no model store for anything. It leaves by os._exit, because LiveKit's native
# library aborts while Python shuts down in the ordinary way; a failed download still fails here.
RUN python <<'EOF'
import os

import livekit.plugins.silero
import livekit.plugins.turn_detector.multilingual
from livekit.agents import Plugin

for plugin in Plugin.registered_plugins:
    plugin.download_files()
print("the models are here", flush=True)
os._exit(0)
EOF
ENV HF_HUB_OFFLINE=1
USER 10001
# The agent server's own health page: it answers 503 when the connection to LiveKit is lost.
EXPOSE 8081
HEALTHCHECK --interval=15s --timeout=3s --start-period=60s --retries=4 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8081/', timeout=2)"]
CMD ["python", "-m", "hirevion_interview_agent.agent", "start"]
