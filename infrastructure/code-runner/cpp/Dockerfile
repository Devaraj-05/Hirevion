# C++ for candidates' code (ADR-0141).
FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc
RUN apk add --no-cache g++ \
    && rm -f /usr/libexec/gcc/*/*/cc1 /usr/libexec/gcc/*/*/lto1 /usr/bin/lto-dump \
    && printf '#include <bits/stdc++.h>\nint main() { std::vector<int> v{1}; return v.size() - 1; }\n' > /t.cpp \
    && g++ -std=c++20 -O1 -o /t /t.cpp && /t && rm -f /t /t.cpp
COPY run.sh /runner/run.sh
ENV HOME=/tmp
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["sh", "/runner/run.sh"]
