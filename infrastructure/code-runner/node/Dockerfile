# JavaScript and TypeScript for candidates' code (ADR-0141): the node program alone, without npm.
FROM node:24-alpine@sha256:deb5d6677935319519001805859a80efb24b45a7e9e291f574809f3b938eba6f AS node

FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
COPY --from=node /usr/lib/libstdc++.so.6 /usr/lib/libgcc_s.so.1 /usr/lib/
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY harness.mjs /runner/harness.mjs
ENV HOME=/tmp NODE_NO_WARNINGS=1
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["node", "--max-old-space-size=256", "/runner/harness.mjs"]
