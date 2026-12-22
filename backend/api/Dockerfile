# syntax=docker/dockerfile:1
# The Hirevion API image. Build it from the repository root:
#   docker build -f backend/api/Dockerfile -t hirevion-api .
# Locally the API runs natively (`uv run hv api`); this image is what CI proves and the cloud runs.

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
# Every workspace member's pyproject.toml is needed to check the lock; only core and api ship.
COPY pyproject.toml uv.lock ./
COPY tools/devcli/pyproject.toml tools/devcli/
COPY tools/voice_bench/pyproject.toml tools/voice_bench/
COPY tools/interview-simulator/pyproject.toml tools/interview-simulator/
COPY backend/interview_agent/pyproject.toml backend/interview_agent/
COPY backend/vision_agent/pyproject.toml backend/vision_agent/
COPY backend/core backend/core
COPY backend/api backend/api
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package hirevion-api

# The media worker joins an interview's recordings with ffmpeg, as a separate process (SP-12). The
# static LGPL build, pinned by checksum; `hv ffmpeg` puts the same one on a development PC.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS ffmpeg
ADD --checksum=sha256:254dbd9798cfd2248168239121a3385f06c6d41919051ebe11a5317c2ac2af5e \
    https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n8.1.3-1018-g945159fc5b-linux64-lgpl-8.1.tar.xz \
    /tmp/ffmpeg.tar.xz
RUN mkdir /ffmpeg \
    && python -c "import tarfile; tarfile.open('/tmp/ffmpeg.tar.xz').extractall('/tmp/build', filter='data')" \
    && cp /tmp/build/*/bin/ffmpeg /tmp/build/*/LICENSE.txt /ffmpeg/

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
# Debian's security fixes published since the base image was built.
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hirevion
COPY --from=build /app/.venv /app/.venv
COPY --from=ffmpeg /ffmpeg /app/ffmpeg
COPY backend/migrations /app/migrations
# The candidate portal's notices (PRD §83) are the policy documents (SP-07b).
COPY docs/policies /app/policies
ENV PATH="/app/.venv/bin:$PATH" \
    HV_MIGRATIONS_DIR=/app/migrations \
    HV_POLICIES_DIR=/app/policies \
    HV_FFMPEG_PATH=/app/ffmpeg/ffmpeg \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2)"]
CMD ["uvicorn", "hirevion_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
