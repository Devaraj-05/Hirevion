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
| Backups | `hv_backup_age_seconds`, `hv_restore_test_age_seconds`, `hv_restore_test_failed` | the workers' sampler, from `operations_health()` (ADR-0139) |
| AI prices | `hv_ai_unpriced_total` | AI calls with a model that has no price (ADR-0138) |
| Database | `hv_probe_up` and `hv_probe_latency_seconds` (`target="database"`), `db_client_connections_usage` | the sampler; SQLAlchemy's instrumentation |
| Redis | `hv_probe_up{target="valkey"}`, `hv_valkey_memory_bytes` | the sampler |
| Storage | `hv_probe_up` and `hv_probe_latency_seconds` (`target="storage"`) | the sampler |
| Desktop crash rate | `hv_interviews_resumed_total` ÷ `hv_interviews_started_total` | interviews a desktop had to rejoin (a crash, a closed app or a dropped network): an upper bound. The crash reports themselves are in GlitchTip (ADR-0019). |
| Proctoring engine health | `hv_proctoring_events_total{source}` (client and server, once committed), `hv_proctoring_errors_total{step}` | the proctoring engine |

Attributes are fixed sets (purpose, provider, stage, kind, outcome, target, stream): never a tenant, a person or free text. Latency buckets are set where the alerts look: AI from 100 ms to 2 minutes (edges at 2, 3, 4 and 5 s), voice stages from 50 ms to 10 s (edges at 0.3, 0.5, 1 and 2.5 s). Recording a metric never raises: a fault is logged and the work goes on.

## Alerts

| Alert | Fires when | First look |
|---|---|---|
| <a id="hv-store-down"></a>A store is down | a probe failed for 2 minutes | `uv run hv ps`, then the store's logs (`uv run hv logs postgres`, `valkey`, `azurite`) |
| <a id="hv-api-latency"></a>API p95 over 200 ms | for 10 minutes | the slowest routes in Tempo; `uv run hv load` against a test instance (docs/runbooks/load-testing.md) |
| <a id="hv-api-errors"></a>API 5xx answers | more than 5 in 5 minutes | GlitchTip, and the API log's `Unhandled error` lines |
| <a id="hv-ai-latency"></a>AI p95 over 4 s | for 10 minutes | the provider's status page; `ai_invocations` errors by purpose |
| <a id="hv-stt-latency"></a><a id="hv-tts-latency"></a>Speech to text slow / Text to speech slow | p95 over 1 s for 10 minutes | the agent's log ("the backup is used" says which vendor failed and why); Deepgram's and ElevenLabs' status pages; the agent's latency file (`HV_METRICS_FILE`) |
| <a id="hv-webrtc-drops"></a>Candidates dropping from calls | more than 5 leaves in 15 minutes | LiveKit's logs; the interviews' timelines (interrupted, reconnected) |
| <a id="hv-recording-gaps"></a>Recording gaps | more than 3 stalled tracks in 15 minutes | the desktops' upload logs; storage health |
| <a id="hv-upload-failures"></a>Upload failures | more than 5 in 15 minutes | the failed documents' `error_code` |
| <a id="hv-interviews-abandoned"></a>Many interviews abandoned | over 20% of the last day's ended interviews | WebRTC and desktop crash panels; candidate support requests |
| <a id="hv-outbox-stuck"></a>Outbox stuck | an event has waited over a minute, for 5 minutes. Resumes take turns and may wait longer: for `documents` and `screening`, none has gone out for over a minute (ADR-0132) | Valkey up? the relay's log lines; for resumes, also the workers and the AI vendor |
| <a id="hv-dead-letters"></a>Events gave up | a dead-letter stream grew in 15 minutes | Platform → Health lists the dead letters and their topics |
| <a id="hv-valkey-memory"></a>Valkey memory high | over 512 MB for 10 minutes | stream lengths; a consumer that stopped acknowledging |
| <a id="hv-desktop-crashes"></a>Desktops rejoining over 5% of interviews | over the last day | GlitchTip's crash reports for the release in use; the WebRTC panel (dropped networks) |
| <a id="hv-proctoring-errors"></a>Proctoring engine errors | any failed step in 15 minutes | the API log's proctoring exceptions |
| <a id="hv-workers-silent"></a>The workers have stopped | no figures have come from the workers for about 10 minutes | is `hv api` (or `hv worker`) running, with `OTEL_SDK_DISABLED=false`? Then its last log lines. Emails, resumes, evaluations and reminders wait meanwhile, and go on by themselves afterwards |
| <a id="hv-backup-late"></a>The last good backup is too old | none for more than 26 hours, or none ever | `uv run hv backups check`, then the container's log (`uv run hv logs backups`): it says why the last try failed. `uv run hv backups run` takes one now (docs/runbooks/backup-and-restore.md) |
| <a id="hv-restore-test-failed"></a>A test restore failed | the newest test restore failed or didn't match | the backup may be useless: `uv run hv logs backups` names what differed. Keep the older backups, take a new one (`uv run hv backups run`), and look for the cause before the next evening |
| <a id="hv-restore-test-old"></a>No restore was tested lately | none was good for more than 3 days | as above; when `HV_BACKUP_TEST_EVERY_DAYS` is more than 2, raise this rule's limit too |
| <a id="hv-ai-unpriced"></a>AI calls without a price | such calls were made in the last hour | Platform → Health names the models. Give them a price in `HV_AI_PRICES` or in `ai/prices.yaml` (docs/architecture/adr/0138-the-cost-of-every-ai-call-and-interview.md) |
| <a id="hv-heartbeat"></a>The alerting is alive | always: it is the heartbeat, never sent to people | see "Who hears about an alert" below |
| <a id="hv-alert-test"></a>A test alert | `uv run hv alert-test` was run | nothing: it is a test |

The thresholds are first values; tune them in `infrastructure/local/grafana` from what production shows. Every alert has a severity (critical, warning) and a link to its line here.

## Who hears about an alert

Grafana sends every alert to one contact point, set by the environment (ADR-0139). Nothing about it is in a file of the repository.

| Setting in `.env` | What it does | Without it |
|---|---|---|
| `HV_ALERT_ROUTE` | `email`, `webhook` or `both` | `email` |
| `HV_ALERT_EMAIL_TO` | the addresses, separated by commas | `operator@hirevion.localhost` |
| `HV_ALERT_SMTP_HOST`, `_USER`, `_PASSWORD`, `_FROM`, `_STARTTLS` | the mail server, as `host:port`; `MandatoryStartTLS` insists on TLS | the local Mailpit |
| `HV_ALERT_WEBHOOK_URL`, `HV_ALERT_WEBHOOK_TOKEN` | where a JSON message is posted, with the token as `Authorization: Bearer` | none; the route `webhook` or `both` needs the address, or Grafana won't start |
| `HV_ALERT_HEARTBEAT_TOKEN` | the shared token of the heartbeat (generated by `hv env-sync`) | nobody notices when the alerting itself stops |
| `HV_ALERT_HEARTBEAT_URL` | where the heartbeat goes | this platform's API |

After a change, `uv run hv up --obs` starts Grafana again with it.

- **Grouping.** One fault is one message, however many of its parts fail. A critical alert goes out after 10 seconds and is repeated every hour while it lasts; a warning after 30 seconds, and every 4 hours. When it is over, a "solved" message follows.
- **Its own server.** Alerts don't use the platform's mail queue, so they arrive when the platform is down.

<a id="alert-test"></a>
### Testing it

```bash
uv run hv alert-test                 # fires a test and waits for it in Mailpit
uv run hv alert-test --listen 9099   # also waits as a webhook receiver on this PC
uv run hv alert-test --no-mail       # a real address: look for the test's number there
```

For `--listen`, set `HV_ALERT_ROUTE=both` and `HV_ALERT_WEBHOOK_URL=http://host.docker.internal:9099/`. The test goes the whole real way: collector, rule, routing, contact point, server. Run it after each change of the settings above, and once a month.

If it doesn't arrive: is Grafana up (`uv run hv ps`)? Does **Alerting → Alert rules → A test alert** fire? Then the address, server or token is wrong; Grafana's log says so (`ENABLE_LOGS_GRAFANA=true` on the container).

<a id="alerting-silent"></a>
### When the alerting itself stops

One rule always fires. Grafana posts it to the API about every minute or two (`POST /api/v1/alerts/heartbeat`). When none has come for 15 minutes, the workers tell the same people directly, by email through `HV_SMTP_*` and at the webhook, and again every 4 hours while it lasts. The other way round, "The workers have stopped" is Grafana's alert about them. Each watches the other.

What to do on "The alerting itself has stopped": is Grafana's container up and healthy? Does Prometheus answer in it (the heartbeat also stops when its data source fails)? Is `HV_ALERT_HEARTBEAT_TOKEN` the same for both?

Both stopping at once, such as the whole machine, is noticed only from outside: set `HV_ALERT_HEARTBEAT_URL` to a "dead-man's switch" service that tells you when the calls stop. That needs an account with one.

## Changing them

- The dashboard is `infrastructure/local/grafana/hirevion-signals.json`, and the alert rules are `infrastructure/local/grafana/provisioning/alerting/hirevion-alerts.json`. Both are mounted read-only into otel-lgtm.
- After an edit, `uv run hv up --obs` recreates the container if needed. Grafana re-reads the dashboard folder on its own.
- `backend/core/tests/test_observability_coverage.py` checks four things:
  - every §96 line has metrics the code emits;
  - every signal has one panel reading them;
  - every alert reads only known metrics and names a §96 signal;
  - every recording method is called.
- `backend/core/tests/test_alerting.py` checks that every alert has a severity and a line in this runbook, and that no address is in a file. The rules about the operations are in `hirevion-operations.json`, the routing in `hirevion-routing.yaml`, the contact points in `infrastructure/local/grafana/contacts`.
