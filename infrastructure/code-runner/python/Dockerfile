# Python and SQL (SQLite in memory) for candidates' code (ADR-0141). Nothing is installed: the
# standard library is all a coding question needs.
FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc
RUN rm -rf /usr/local/lib/python3.12/site-packages/* /usr/local/lib/python3.12/ensurepip \
    /usr/local/bin/pip* /root/.cache
COPY harness.py /runner/harness.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=0 HOME=/tmp
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["python", "-B", "-S", "/runner/harness.py"]
