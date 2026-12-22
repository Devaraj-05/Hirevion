# Keycloak for the sign-in tests (`hv identity-e2e`), with a clock the tests can move: a provider
# whose clock is wrong is one of the cases to cover, and a container shares its host's clock
# (clock.c). It keeps its data in the container, so removing that forgets everything. Never
# deployed.
FROM python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df AS clock
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev
COPY clock.c /src/clock.c
RUN gcc -std=gnu17 -O2 -Wall -Wextra -Werror -shared -fPIC -o /clock.so /src/clock.c

FROM quay.io/keycloak/keycloak:26.8.2@sha256:7e66a96e4739239070aeaf72e4c5decf0f7f682cfc725b9f7ea2b336eaba38b3
# Built once, here, so the container starts in seconds.
RUN /opt/keycloak/bin/kc.sh build --db=dev-file --health-enabled=true
COPY --from=clock /clock.so /opt/clock.so
RUN printf '+0000000000\n' > /tmp/clock
ENV LD_PRELOAD=/opt/clock.so
ENTRYPOINT ["/opt/keycloak/bin/kc.sh", "start", "--optimized", "--http-enabled=true"]
