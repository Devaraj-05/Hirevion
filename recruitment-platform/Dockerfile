# syntax=docker/dockerfile:1
# The web app: recruiters, candidates and the careers pages. Build from the repository root:
#   docker build -f recruitment-platform/Dockerfile -t hirevion-web .
# It holds no address: HV_API_INTERNAL_URL and the origins are read when it starts.

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS build
RUN npm install --global --no-fund --no-audit pnpm@12.6.0
ENV CI=true NEXT_TELEMETRY_DISABLED=1
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages packages
COPY recruitment-platform recruitment-platform
# The interview in a browser (ADR-0164) is built from the desktop app's own screens.
COPY ai-interviewer-desktop ai-interviewer-desktop
RUN --mount=type=cache,target=/pnpm-store \
    pnpm config set store-dir /pnpm-store \
    && pnpm install --frozen-lockfile --filter "@hirevion/recruitment-platform..." \
        --filter "@hirevion/ai-interviewer-desktop..."
RUN pnpm --filter @hirevion/ai-interviewer-desktop build:browser
RUN HV_STANDALONE=true HV_ENVIRONMENT=production \
    pnpm --filter @hirevion/recruitment-platform build

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
    # The server needs Node only; npm and its packages would just be more to keep patched.
    && rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx \
        /usr/local/bin/corepack /opt/yarn* /usr/local/bin/yarn*
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin hirevion
WORKDIR /app
COPY --from=build /src/recruitment-platform/.next/standalone ./
COPY --from=build /src/recruitment-platform/.next/static ./recruitment-platform/.next/static
COPY --from=build /src/recruitment-platform/public ./recruitment-platform/public
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
USER 10001
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["node", "-e", "fetch('http://127.0.0.1:3000/robots.txt').then(r => process.exit(r.ok ? 0 : 1), () => process.exit(1))"]
CMD ["node", "recruitment-platform/server.js"]
