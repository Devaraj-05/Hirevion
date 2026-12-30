# Java for candidates' code (ADR-0141): the compiler and the base library, nothing else.
FROM eclipse-temurin:21-jdk-alpine@sha256:c07bb82e004a166b5d3d63b84ad70e2e822f228505e2e0c0b8dfdc2890d22f13 AS jdk
RUN apk add --no-cache binutils \
    && jlink --add-modules java.base,jdk.compiler,jdk.zipfs --strip-debug --no-man-pages \
       --no-header-files --compress zip-6 --output /jdk

FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
COPY --from=jdk /jdk /opt/jdk
COPY run.sh /runner/run.sh
ENV PATH=/opt/jdk/bin:/usr/bin:/bin HOME=/tmp LANG=C.UTF-8
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["sh", "/runner/run.sh"]
