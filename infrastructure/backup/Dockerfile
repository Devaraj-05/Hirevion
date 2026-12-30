# syntax=docker/dockerfile:1
# The scheduled backups and their tested restores (ADR-0139). Build it from the repository root:
#   docker build -f infrastructure/backup/Dockerfile -t hirevion-backup .
# Its own image, so the API's never carries the database's tools or the admin password.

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
# Every workspace member's pyproject.toml is needed to check the lock; only core ships.
COPY pyproject.toml uv.lock ./
COPY tools/devcli/pyproject.toml tools/devcli/
COPY tools/voice_bench/pyproject.toml tools/voice_bench/
COPY tools/interview-simulator/pyproject.toml tools/interview-simulator/
COPY backend/api/pyproject.toml backend/api/
COPY backend/interview_agent/pyproject.toml backend/interview_agent/
COPY backend/vision_agent/pyproject.toml backend/vision_agent/
COPY backend/core backend/core
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable --package hirevion-core

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
# pg_dump must be at least the server's version (17), newer than Debian 12's. PostgreSQL's own
# packages, under the signing key that Debian's postgresql-common carries.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-common \
    && install -D -m 0644 /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
        /etc/apt/keyrings/pgdg.asc \
    && echo "deb [signed-by=/etc/apt/keyrings/pgdg.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hirevion \
    && install -d -o 10001 -g 10001 -m 0700 /backups
COPY --from=build /app/.venv /app/.venv
COPY backend/migrations /app/migrations
ENV PATH="/app/.venv/bin:/usr/lib/postgresql/17/bin:$PATH" \
    HV_MIGRATIONS_DIR=/app/migrations \
    PYTHONUNBUFFERED=1
USER 10001
# Unhealthy when the last good backup is over 26 hours old.
HEALTHCHECK --interval=15m --timeout=60s --start-period=30m --start-interval=2m --retries=2 \
    CMD ["python", "-m", "hirevion_core.backups", "check"]
CMD ["python", "-m", "hirevion_core.backups", "serve"]
