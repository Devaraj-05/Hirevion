# Go for candidates' code (ADR-0141): the compiler, the linker and the standard library compiled
# beforehand, so a run needs neither a network nor a cache.
FROM golang:1.25-alpine@sha256:1ae0735f00daffa3aaf1363a5184c0d2dc55c78e3db4ec70241cdac97bf84b59 AS go
ENV CGO_ENABLED=0 GOTOOLCHAIN=local GOTELEMETRY=off
RUN GODEBUG=installgoroot=all go install std \
    && mkdir -p /keep/pkg/tool/linux_$(go env GOARCH) \
    && cp $(go env GOTOOLDIR)/compile $(go env GOTOOLDIR)/link /keep/pkg/tool/linux_$(go env GOARCH)/ \
    && cp -r /usr/local/go/pkg/linux_$(go env GOARCH) /keep/pkg/ \
    && rm -rf /keep/pkg/linux_*/cmd /keep/pkg/linux_*/vendor/golang.org/x/crypto \
    && cp /usr/local/go/VERSION /keep/ && go env GOARCH > /keep/arch

FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
COPY --from=go /keep /usr/local/go
COPY run.sh /runner/run.sh
ENV GOROOT=/usr/local/go GOARCH=amd64 GOTELEMETRY=off HOME=/tmp
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["sh", "/runner/run.sh"]
