"""PRD §96 coverage (SP-23 D7-4, ADR-0069): each signal the PRD asks to monitor has metrics that
the code emits, a panel on the provisioned Grafana dashboard, and alert rules that only read
known metrics.

Prometheus names are the OTLP translation otel-lgtm applies: dots become underscores, then the
unit (`ms` milliseconds, `s` seconds, `By` bytes) and `_total` for counters.
"""

import ast
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[3]
PRD = ROOT / "AI_Recruitment_Platform_Complete_PRD.md"
SOURCE = ROOT / "backend/core/src/hirevion_core/observability.py"
GRAFANA = ROOT / "infrastructure/local/grafana"
DASHBOARD = GRAFANA / "hirevion-signals.json"
ALERTS = GRAFANA / "provisioning/alerting/hirevion-alerts.json"
OPERATIONS = GRAFANA / "provisioning/alerting/hirevion-operations.json"
# Sent by `hv alert-test`, not by a service.
TESTED_BY_HAND = {"hv_alert_test"}
COMPOSE = ROOT / "infrastructure/local/compose.yaml"

SIGNALS: dict[str, tuple[str, ...]] = {
    "API latency": ("http_server_duration_milliseconds",),
    "AI latency": ("hv_ai_latency_milliseconds",),
    "STT latency": ("hv_voice_latency_seconds",),
    "TTS latency": ("hv_voice_latency_seconds",),
    "WebRTC health": ("hv_webrtc_events_total",),
    "Recording health": ("hv_recording_gaps_total",),
    "Upload failures": ("hv_upload_failures_total",),
    "Interview completion": ("hv_interviews_started_total", "hv_interviews_ended_total"),
    "Worker queues": (
        "hv_queue_length",
        "hv_queue_pending",
        "hv_queue_dead_letters",
        "hv_outbox_pending",
        "hv_outbox_oldest_age_seconds",
    ),
    "Database": ("hv_probe_up", "hv_probe_latency_seconds", "db_client_connections_usage"),
    "Redis": ("hv_probe_up", "hv_valkey_memory_bytes"),
    "Storage": ("hv_probe_up", "hv_probe_latency_seconds"),
    "Desktop crash rate": ("hv_interviews_resumed_total", "hv_interviews_started_total"),
    "Proctoring engine health": ("hv_proctoring_events_total", "hv_proctoring_errors_total"),
}
# Emitted by OpenTelemetry's own instrumentation (FastAPI, SQLAlchemy), not by our module.
INSTRUMENTATION = {"http_server_duration_milliseconds", "db_client_connections_usage"}
UNITS = {"ms": "_milliseconds", "s": "_seconds", "By": "_bytes"}


def prd_items() -> list[str]:
    section = PRD.read_text(encoding="utf-8").split("# 96. Observability", 1)[1]
    section = section.split("\n# ", 1)[0]
    return [line[2:].strip() for line in section.splitlines() if line.startswith("- ")]


def emitted() -> set[str]:
    """Prometheus names of the instruments `observability.py` creates."""
    names = set()
    for node in ast.walk(ast.parse(SOURCE.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        if isinstance(node.func, ast.Attribute) and node.func.attr.startswith("create_"):
            kind = node.func.attr
        elif isinstance(node.func, ast.Name) and node.func.id == "gauge":  # the sampler's alias
            kind = "create_observable_gauge"
        else:
            continue
        first = node.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            continue
        units = [k.value for k in node.keywords if k.arg == "unit"]
        unit = units[0].value if units and isinstance(units[0], ast.Constant) else None
        name = first.value.replace(".", "_") + UNITS.get(str(unit), "")
        names.add(name + ("_total" if kind == "create_counter" else ""))
    return names


def test_the_map_follows_the_prd_list() -> None:
    assert list(SIGNALS) == prd_items()


def test_every_metric_is_emitted() -> None:
    known = emitted() | INSTRUMENTATION
    missing = {m for metrics in SIGNALS.values() for m in metrics if m not in known}
    assert missing == set()


def test_every_signal_has_a_panel_that_reads_its_metrics() -> None:
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    for item, metrics in SIGNALS.items():
        panels = [
            p for p in dashboard["panels"] if p["description"].startswith(f"PRD §96: {item}.")
        ]
        assert len(panels) == 1, item
        text = " ".join(t["expr"] for t in panels[0]["targets"])
        assert any(metric in text for metric in metrics), item


def test_alert_rules_read_known_metrics_and_name_a_signal() -> None:
    known = emitted() | INSTRUMENTATION
    rules = json.loads(ALERTS.read_text(encoding="utf-8"))["groups"][0]["rules"]
    assert len({r["uid"] for r in rules}) == len(rules)
    for rule in rules:
        assert rule["labels"]["signal"] in SIGNALS, rule["uid"]
        expr = re.sub(r"{[^}]*}", "", rule["data"][0]["model"]["expr"])  # labels aside
        used = set(re.findall(r"\b(?:hv|http|db)_[a-z_]+", expr))
        bases = {re.sub(r"_(bucket|count|sum)$", "", name) for name in used}
        assert bases <= known, (rule["uid"], bases - known)


def test_the_operations_rules_read_known_metrics() -> None:
    known = emitted() | TESTED_BY_HAND
    groups = json.loads(OPERATIONS.read_text(encoding="utf-8"))["groups"]
    for rule in [r for group in groups for r in group["rules"]]:
        used = set(re.findall(r"\bhv_[a-z_]+", rule["data"][0]["model"]["expr"]))
        assert used <= known, (rule["uid"], used - known)


def test_every_signal_method_is_called_by_the_code() -> None:
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Signals")
    methods = {
        f.name for f in cls.body if isinstance(f, ast.FunctionDef) and not f.name.startswith("_")
    }
    called: set[str] = set()
    for path in (ROOT / "backend").glob("*/src/**/*.py"):
        if path == SOURCE:
            continue
        text = path.read_text(encoding="utf-8")
        called |= set(re.findall(r"signals\(\)\.(\w+)\b", text))  # calls and references
    assert methods - called == set()


def test_compose_mounts_the_dashboard_and_the_alerts() -> None:
    compose = COMPOSE.read_text(encoding="utf-8")
    for path in (DASHBOARD, ALERTS, GRAFANA / "provisioning/dashboards/hirevion.yaml"):
        assert f"./grafana/{path.relative_to(GRAFANA).as_posix()}:" in compose, path.name
