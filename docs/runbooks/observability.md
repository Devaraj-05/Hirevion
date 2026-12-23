# Observability: the PRD §96 signals, dashboard and alerts

Every backend service sends traces, metrics and logs over OTLP (ADR-0010). Locally they go to Grafana's otel-lgtm. ADR-0069 adds the §96 signals, a dashboard and alert rules, all provisioned from this repository.

## Seeing them

1. `uv run hv up --obs` starts otel-lgtm (and GlitchTip).
2. Start the API with telemetry on: `OTEL_SDK_DISABLED=false uv run hv api`. The workers run inside the API process by default, and their sampler sends the store and queue gauges.
3. The voice agent sends its stage latencies when started the same way: `OTEL_SDK_DISABLED=false`.
4. Grafana is at <http://127.0.0.1:3001> (admin / admin locally). The dashboard is **Dashboards → Hirevion → Hirevion signals (PRD §96)**. The alerts are under **Alerting → Alert rules → Hirevion**.

Metrics are exported every 60 seconds and the gauges sampled every 30, so a new panel fills within about a minute.

## The fourteen signals

| PRD §96 | Metric (Prometheus name) | Where it comes from |
|---|---|---|
| API latency | `http_server_duration_milliseconds` | FastAPI's OpenTelemetry instrumentation |
| AI latency | `hv_ai_latency_milliseconds{purpose, provider, outcome}` | every AI call (`ai/recorder.py`) |
| STT latency | `hv_voice_latency_seconds{stage="stt"}` (also `eou`) | the voice agent's end-of-utterance metrics. The other steps of a reply have a stage each: `first_sound`, `analysis`, `follow_up`, `saving`, `thinking`; their budgets are in `engine/pace.py` (ADR-0113) |
| Speech vendors | `hv_speech_vendor_total{kind, vendor, state}` | the voice agent: a vendor of the interviewer's voice or hearing failed (`failed`) or answers again (`back`) |
| TTS latency | `hv_voice_latency_seconds{stage="tts_ttfb"}` (also `llm_ttft`) | the voice agent's TTS and LLM metrics |
| WebRTC health | `hv_webrtc_events_total{kind}` | LiveKit's webhook: joins, leaves, tracks, room finished |
| Recording health | `hv_recording_gaps_total{track}` | the recording continuity monitor |
| Upload failures | `hv_upload_failures_total{kind, reason}` | uploaded files refused (type, size, unreadable) and recording segments refused |
| Interview completion | `hv_interviews_started_total`, `hv_interviews_ended_total{outcome}` | the interview lifecycle, counted once committed; an end only of an interview that ran (completed or abandoned) |
| Worker queues | `hv_queue_length`, `hv_queue_pending`, `hv_queue_dead_letters` (per stream), `hv_outbox_pending`, `hv_outbox_oldest_age_seconds` | the workers' sampler |
| Database | `hv_probe_up` and `hv_probe_latency_seconds` (`target="database"`), `db_client_connections_usage` | the sampler; SQLAlchemy's instrumentation |
| Redis | `hv_probe_up{target="valkey"}`, `hv_valkey_memory_bytes` | the sampler |
| Storage | `hv_probe_up` and `hv_probe_latency_seconds` (`target="storage"`) | the sampler |
| Desktop crash rate | `hv_interviews_resumed_total` ÷ `hv_interviews_started_total` | interviews a desktop had to rejoin (a crash, a closed app or a dropped network): an upper bound. The crash reports themselves are in GlitchTip (ADR-0019). |
| Proctoring engine health | `hv_proctoring_events_total{source}` (client and server, once committed), `hv_proctoring_errors_total{step}` | the proctoring engine |

Attributes are fixed sets (purpose, provider, stage, kind, outcome, target, stream): never a tenant, a person or free text. Latency buckets are set where the alerts look: AI from 100 ms to 2 minutes (edges at 2, 3, 4 and 5 s), voice stages from 50 ms to 10 s (edges at 0.3, 0.5, 1 and 2.5 s). Recording a metric never raises: a fault is logged and the work goes on.

## Alerts

| Alert | Fires when | First look |
|---|---|---|
| A store is down | a probe failed for 2 minutes | `uv run hv ps`, then the store's logs (`uv run hv logs postgres`, `valkey`, `azurite`) |
| API p95 over 200 ms | for 10 minutes | the slowest routes in Tempo; `uv run hv load` against a test instance (docs/runbooks/load-testing.md) |
| API 5xx answers | more than 5 in 5 minutes | GlitchTip, and the API log's `Unhandled error` lines |
| AI p95 over 4 s | for 10 minutes | the provider's status page; `ai_invocations` errors by purpose |
| Speech to text slow / Text to speech slow | p95 over 1 s for 10 minutes | the agent's log ("the backup is used" says which vendor failed and why); Deepgram's and ElevenLabs' status pages; the agent's latency file (`HV_METRICS_FILE`) |
| Candidates dropping from calls | more than 5 leaves in 15 minutes | LiveKit's logs; the interviews' timelines (interrupted, reconnected) |
| Recording gaps | more than 3 stalled tracks in 15 minutes | the desktops' upload logs; storage health |
| Upload failures | more than 5 in 15 minutes | the failed documents' `error_code` |
| Many interviews abandoned | over 20% of the last day's ended interviews | WebRTC and desktop crash panels; candidate support requests |
| Outbox stuck | an event has waited over a minute, for 5 minutes. Resumes take turns and may wait longer: for `documents` and `screening`, none has gone out for over a minute (ADR-0132) | Valkey up? the relay's log lines; for resumes, also the workers and the AI vendor |
| Events gave up | a dead-letter stream grew in 15 minutes | Platform → Health lists the dead letters and their topics |
| Valkey memory high | over 512 MB for 10 minutes | stream lengths; a consumer that stopped acknowledging |
| Desktops rejoining over 5% of interviews | over the last day | GlitchTip's crash reports for the release in use; the WebRTC panel (dropped networks) |
| Proctoring engine errors | any failed step in 15 minutes | the API log's proctoring exceptions |

The thresholds are first values; tune them in `infrastructure/local/grafana` from what production shows. No contact point is set locally, so alerts appear in Grafana only. Production routes them to the on-call channel (Cloud Migration Plan).

## Changing them

- The dashboard is `infrastructure/local/grafana/hirevion-signals.json`, and the alert rules are `infrastructure/local/grafana/provisioning/alerting/hirevion-alerts.json`. Both are mounted read-only into otel-lgtm.
- After an edit, `uv run hv up --obs` recreates the container if needed. Grafana re-reads the dashboard folder on its own.
- `backend/core/tests/test_observability_coverage.py` checks four things:
  - every §96 line has metrics the code emits;
  - every signal has one panel reading them;
  - every alert reads only known metrics and names a §96 signal;
  - every recording method is called.
