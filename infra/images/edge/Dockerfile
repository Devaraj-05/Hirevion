# syntax=docker/dockerfile:1
# The front door inside the cloud: it decides which host may reach which routes (the same rules as
# the local Caddy) and serves the third eye's page. Build from the repository root:
#   docker build -f infra/images/edge/Dockerfile -t hirevion-edge .

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS third-eye
RUN npm install --global --no-fund --no-audit pnpm@12.6.0
ENV CI=true
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages packages
COPY third-eye third-eye
RUN --mount=type=cache,target=/pnpm-store \
    pnpm config set store-dir /pnpm-store \
    && pnpm install --frozen-lockfile --filter "@hirevion/third-eye..."
RUN pnpm --filter @hirevion/third-eye build

FROM caddy:2@sha256:0c994536bddb66445885237f1a5dcc1916bccea922661c76b4e9fc24061f9b52
# Alpine's fixes since the base image; and no right to open ports under 1024, which the program
# file carries and a pod without capabilities refuses to start.
RUN apk upgrade --no-cache && setcap -r /usr/bin/caddy \
    && adduser -D -H -u 10001 -s /sbin/nologin hirevion
COPY --from=third-eye /src/third-eye/dist /srv/third-eye
COPY infra/images/edge/Caddyfile /etc/caddy/Caddyfile
ENV XDG_CONFIG_HOME=/tmp/config XDG_DATA_HOME=/tmp/data
USER 10001
EXPOSE 8443 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
CMD ["caddy", "run", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile"]
