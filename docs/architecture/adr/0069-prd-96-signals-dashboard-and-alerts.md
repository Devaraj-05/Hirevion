# ADR-0069: The PRD §96 signals, dashboard and alerts

- **Status:** Accepted (D7-4)
- **Date:** 2026-12-02
- **Sub-project:** D7-4 (SP-23: production hardening, observability)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **PRD §96** lists 14 things to monitor: API, AI, STT and TTS latency, WebRTC and recording health, upload failures, interview completion, worker queues, the database, Redis, storage, the desktop crash rate and the proctoring engine's health. Master plan §14 SP-23 asks for "the §96 dashboards and alerts".
- **What existed:**
  - OpenTelemetry in the API (ADR-0010) with FastAPI and SQLAlchemy instrumentation, exported to Grafana's otel-lgtm;
  - Platform → Health (ADR-0061), probed when a super admin opens it.
  
  Nothing was measured continuously beyond HTTP and database connections, the voice agent and workers sent no metrics, and there was no dashboard or alert.

## Decision

- **`hirevion_core/observability.py`:**
  - **`Signals`:** counters and histograms recorded where things happen, on the process's global meter (no-ops when telemetry is off):
    - every AI call's latency by purpose, provider and outcome (`ai/recorder.py`);
    - the voice stages (`stt` transcription lag, `eou`, `llm_ttft`, `tts_ttfb`) from LiveKit's metrics;
    - LiveKit webhook events by kind;
    - recording gaps by track;
    - uploads refused: documents whose file was refused (type, size, unreadable), and recording segments the server refused;
    - interviews started (first start only) and ended, only once committed (`after_commit`). An end counts only for an interview that ran (in progress or interrupted, to completed or abandoned), so re-sent expired invitations don't inflate it;
    - interviews a desktop rejoined (the conductor's resumed start): a crash, a closed app or a dropped network. This is an upper bound on the crash rate; the crash reports themselves go to GlitchTip (ADR-0019), and the recovery listing isn't counted because the desktop calls it on every run;
    - proctoring events by origin (client and server, after the commit), and the engine's failed steps.
  - **Buckets fit the thresholds:**
    - AI latency: 100 ms to 2 minutes, with edges at 2, 3, 4 and 5 s;
    - voice stages: 50 ms to 10 s, with edges at 0.3, 0.5, 1 and 2.5 s.
    
    The SDK's defaults start at 5 and stop at 10,000, which would put every voice stage in one bucket.
  - **A metric never fails the work it measures:** each recording method logs and swallows its own fault.
  - **`HealthSampler`:** runs in the workers every 30 seconds and feeds observable gauges, registered once per meter. A second sampler (a restarted worker loop) takes them over, because the SDK keeps a duplicate instrument's first callbacks only. Each figure is time-limited, and a failure only drops that figure:
    - database, Valkey and blob storage probes (up and round trip);
    - Valkey's memory;
    - each event stream's length and unacknowledged entries, and each dead-letter stream's length;
    - the outbox's backlog and oldest age (through the aggregate-only `platform_health()`).
  - **Attributes are fixed sets**, never a tenant, a person or free text.
- **The voice agent sets up telemetry once per process** (`warm.start_telemetry`, from `main()` and each job runner's prewarm) and flushes it when a job ends. Workers run inside the API process by default and use its providers.
- **Grafana, provisioned from the repository** and mounted read-only into otel-lgtm:
  - **The dashboard:** `infrastructure/local/grafana/hirevion-signals.json`, one panel per §96 line, each described as "PRD §96: <signal>".
  - **The alert rules:** `provisioning/alerting/hirevion-alerts.json`, 15 rules, each labelled with its §96 signal. The thresholds come from the PRD where it gives them: API p95 200 ms, AI 4 s, the outbox's minute from ADR-0061. Others are first values.
  - JSON is used for the rules so the coverage test reads them with the standard library.
- **Verified live (2026-12-02).** Every metric arrived in Prometheus under the expected name. Grafana loaded the dashboard and the 15 rules, all healthy. All 43 queries ran without error (33 returned data on the dev stack). "API p95 over 200 ms" went pending under a load test, as it should.
- **`test_observability_coverage.py`** ties the PRD to the code:
  - the §96 list is mapped to metrics;
  - each metric is emitted (or comes from OpenTelemetry's instrumentation);
  - each signal has exactly one panel reading its metrics;
  - each alert reads only known metrics and names a §96 signal;
  - each recording method is called somewhere.

## Consequences

- An operator can see each §96 signal and is told when one goes wrong, locally now and in the cloud with the same files (the Cloud Migration Plan adds contact points).
- Signals that need live traffic stay empty on an idle stack: voice stages, WebRTC, recordings and the desktop. The panels and rules are in place for them.
- The desktop crash rate on the dashboard is an upper bound: rejoined interviews include dropped networks. Exact crash counts per release are in GlitchTip, and crashes outside an interview reach the server only with the desktop log-bundle upload (support tooling, master plan §14 SP-23).
