# C# for candidates' code (ADR-0141): the runtime, the compiler and the reference libraries out of
# the SDK, without the build system or a package manager.
FROM mcr.microsoft.com/dotnet/sdk:10.0-alpine@sha256:044eb0d119adb0b9f8a2a9ad039742d61aa70ff17a8e9d67648464250da0193e AS sdk
RUN set -eu; root=/usr/share/dotnet; [ -d "$root" ] || root=/usr/lib/dotnet; \
    mkdir -p /keep/dotnet/shared /keep/opt; \
    cp -r $root/dotnet $root/host /keep/dotnet/; \
    cp -r $root/shared/Microsoft.NETCore.App /keep/dotnet/shared/; \
    cp -r $root/sdk/*/Roslyn/bincore /keep/opt/roslyn; \
    cp -r $root/packs/Microsoft.NETCore.App.Ref/*/ref/net* /keep/opt/ref; \
    rm -rf /keep/opt/roslyn/*/ /keep/opt/roslyn/*VisualBasic* /keep/opt/ref/*.xml; \
    for f in /keep/opt/ref/*.dll; do echo "-r:/opt/ref/$(basename $f)"; done > /keep/opt/refs.rsp; \
    version=$(ls $root/shared/Microsoft.NETCore.App | head -1); \
    printf '{"runtimeOptions":{"tfm":"net10.0","framework":{"name":"Microsoft.NETCore.App","version":"%s"},"configProperties":{"System.GC.Server":false,"System.Globalization.Invariant":true}}}' "$version" > /keep/opt/app.runtimeconfig.json

FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
RUN apk add --no-cache libstdc++ libgcc
COPY --from=sdk /keep/dotnet /usr/share/dotnet
COPY --from=sdk /keep/opt /opt
COPY run.sh /runner/run.sh
ENV PATH=/usr/share/dotnet:/usr/bin:/bin DOTNET_ROOT=/usr/share/dotnet HOME=/tmp \
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_EnableDiagnostics=0 \
    DOTNET_TieredPGO=0
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["sh", "/runner/run.sh"]
