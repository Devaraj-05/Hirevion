# The router and the upload target of the slow-network test (tools/netcheck/README.md).
FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 \
    && rm -rf /var/lib/apt/lists/*
COPY hv_netcheck/gateway.py /gateway.py
# It shapes the network with `tc`, which only root may do; it never runs outside the test.
# nosemgrep: dockerfile.security.missing-user-entrypoint.missing-user-entrypoint
ENTRYPOINT ["python", "/gateway.py"]
