"""Rules every manifest keeps, whoever changes it: no root, no secret in a file, nothing without a
limit, an interview that isn't cut off by a release."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from scripts.render import render, values_from

from hirevion_core.interview_session.agent_load import DRAIN_SECONDS
from scripts import secret_classes

INFRA = Path(__file__).resolve().parents[1]
Manifest = dict[str, Any]
# LiveKit's two programs, which need more than ours (components/self-hosted-media/namespace.yaml).
MEDIA = "hirevion-media"
LONGEST_INTERVIEW_SECONDS = 90 * 60


def named(manifest: Manifest) -> str:
    return f"{manifest['kind']}/{manifest['metadata']['name']}"


def pods(manifests: list[Manifest]) -> Iterator[tuple[str, str, Manifest]]:
    """(name, namespace, the pod's spec) of everything that starts pods."""
    for manifest in manifests:
        spec = manifest.get("spec", {})
        if manifest["kind"] == "CronJob":
            template = spec["jobTemplate"]["spec"]["template"]
        elif manifest["kind"] in ("Deployment", "StatefulSet", "Job", "DaemonSet"):
            template = spec["template"]
        else:
            continue
        yield named(manifest), manifest["metadata"]["namespace"], template["spec"]


def test_nobody_is_root_and_nobody_can_become_it(manifests: list[Manifest]) -> None:
    for name, namespace, pod in pods(manifests):
        assert pod["securityContext"]["runAsNonRoot"] is True, name
        for container in pod["containers"]:
            context = container["securityContext"]
            if name == "Deployment/egress":
                assert context == {"capabilities": {"add": ["SYS_ADMIN"]}}, "Chromium's sandbox"
                continue
            assert context["allowPrivilegeEscalation"] is False, name
            assert context["readOnlyRootFilesystem"] is True, name
            assert context["capabilities"] == {"drop": ["ALL"]}, name
        if namespace != MEDIA:
            assert pod["securityContext"]["seccompProfile"] == {"type": "RuntimeDefault"}, name


def test_nothing_uses_the_machine_itself(manifests: list[Manifest]) -> None:
    for name, _, pod in pods(manifests):
        assert not pod.get("hostNetwork"), name
        assert not pod.get("hostPID"), name
        assert not [v for v in pod.get("volumes", []) if "hostPath" in v], name
        for container in pod["containers"]:
            open_ports = [p for p in container.get("ports", []) if "hostPort" in p]
            assert not open_ports or name == "Deployment/livekit", name


def test_every_image_is_a_known_one(manifests: list[Manifest]) -> None:
    for name, _, pod in pods(manifests):
        for container in pod["containers"]:
            image = container["image"]
            ours = re.fullmatch(r"hvprodin01images\.azurecr\.io/hirevion-[a-z-]+:1\.0\.0", image)
            pinned = re.fullmatch(r"[a-z./-]+@sha256:[0-9a-f]{64}", image)
            assert ours or pinned, f"{name}: {image}"


def test_everything_says_what_it_needs_and_when_it_is_well(manifests: list[Manifest]) -> None:
    for name, _, pod in pods(manifests):
        for container in pod["containers"]:
            resources = container["resources"]
            assert {"cpu", "memory"} <= resources["requests"].keys(), name
            assert "memory" in resources["limits"], name
            if not name.startswith("CronJob"):
                assert "livenessProbe" in container, name


def test_a_release_waits_for_running_interviews(manifests: list[Manifest]) -> None:
    """Kubernetes kills after the grace period, so it must outlast the agent's own wait, and that
    the longest interview."""
    assert DRAIN_SECONDS > LONGEST_INTERVIEW_SECONDS
    waiting = {"interview-agent", "vision-agent", "livekit", "egress"}
    seen = set()
    for name, _, pod in pods(manifests):
        _, short = name.split("/")
        if short in waiting:
            assert pod["terminationGracePeriodSeconds"] > DRAIN_SECONDS, name
            seen.add(short)
    assert seen == waiting
    for manifest in manifests:
        if manifest["kind"] == "Deployment":
            update = manifest["spec"].get("strategy", {}).get("rollingUpdate", {})
            if manifest["metadata"]["name"] != "collector":
                assert update["maxUnavailable"] == 0, named(manifest)


def test_machines_wait_as_long_as_the_programs_on_them() -> None:
    text = (INFRA / "terraform" / "kubernetes.tf").read_text(encoding="utf-8")
    found = re.search(r"drain_minutes = (\d+)", text)
    assert found
    assert int(found.group(1)) * 60 >= 9000 > DRAIN_SECONDS


def test_no_secret_is_in_a_manifest(manifests: list[Manifest]) -> None:
    assert not [named(m) for m in manifests if m["kind"] == "Secret"]
    secret = re.compile(r"PASSWORD|SECRET|_KEY$|TOKEN$")
    for manifest in manifests:
        if manifest["kind"] != "ConfigMap":
            continue
        for key, value in manifest["data"].items():
            if secret.search(key):
                assert value == "not-given-to-this-service", f"{named(manifest)}: {key}"
    for name, _, pod in pods(manifests):
        for container in pod["containers"]:
            for variable in container.get("env", []):
                if secret.search(variable["name"]):
                    assert "valueFrom" in variable, f"{name}: {variable['name']}"


def test_the_secret_files_are_the_tables() -> None:
    for path, text in secret_classes.FILES.items():
        assert path.read_text(encoding="utf-8") == text, (
            f"run infra/scripts/secret_classes.py: {path}"
        )


def _terraforms_services() -> dict[str, set[str]]:
    """The secrets identity.tf lets each service read."""
    text = (INFRA / "terraform" / "identity.tf").read_text(encoding="utf-8")
    lists = {
        name: re.findall(r'"([^"]+)"', items)
        for name, items in re.findall(r"^  (\w+)\s*= \[([^\]]*)\]", text, re.MULTILINE)
    }
    services: dict[str, set[str]] = {}
    block = text[text.index("services = {") : text.index("# The namespace of each")]
    for found in re.finditer(
        r"^    ([a-z-]+)\s*= \{(.*?)(?=^    [a-z-]+\s*= \{|^  \}|^    #)",
        block,
        re.DOTALL | re.MULTILINE,
    ):
        name, body = found.groups()
        named_lists = {s for item in re.findall(r"local\.(\w+)", body) for s in lists[item]}
        services[name] = named_lists | set(re.findall(r'"([^"]+)"', body))
    return services


def test_each_service_may_read_exactly_the_secrets_it_gets() -> None:
    asked = {**secret_classes.SERVICES, **secret_classes.MEDIA}
    allowed = _terraforms_services()
    for service, secrets in asked.items():
        assert allowed.pop(service) == set(secrets), service
    assert allowed == {
        "collector": set(),
        "cert-manager": set(),
        "code-runner": {"valkey-password"},
    }


def test_only_the_migrations_get_the_administrators_password() -> None:
    has = [s for s, names in secret_classes.SERVICES.items() if "postgres-admin-password" in names]
    assert has == ["migrate"]


def test_nothing_may_talk_unless_a_policy_says_so(manifests: list[Manifest]) -> None:
    policies = [m for m in manifests if m["kind"] == "NetworkPolicy"]
    nothing = next(p for p in policies if p["metadata"]["name"] == "nothing-by-default")
    assert nothing["spec"] == {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]}
    # The open internet never includes private addresses, nor the machine's identity service.
    for policy in policies:
        for rule in policy["spec"].get("egress", []):
            for to in rule.get("to", []):
                block = to.get("ipBlock")
                if block and block["cidr"] == "0.0.0.0/0":
                    assert {"10.0.0.0/8", "169.254.0.0/16"} <= set(block["except"])


def test_a_name_without_a_value_stops_the_release() -> None:
    with pytest.raises(SystemExit, match="POSTGRES_HOST"):
        render("host: ${POSTGRES_HOST}", {})
    assert render("a: ${env:METRICS_URL}", {}) == "a: ${env:METRICS_URL}"


def test_livekit_cloud_needs_its_address_and_records_nothing_through_it() -> None:
    release = {"ENVIRONMENT": "production", "LIVEKIT_MODE": "cloud", "DOMAIN": "hirevion.example"}
    with pytest.raises(SystemExit, match="LIVEKIT_CLOUD_HOST"):
        values_from(dict(release), "1")
    values = values_from({**release, "LIVEKIT_CLOUD_HOST": "example.livekit.cloud"}, "1")
    assert values["LIVEKIT_URL"] == "wss://example.livekit.cloud"
    assert values["EGRESS_OUTPUT"] == "off"


@pytest.mark.parametrize(
    ("file", "resource"),
    [
        ("secrets.tf", '"azurerm_key_vault" "main"'),
        ("secrets.tf", '"azurerm_key_vault_secret" "sealing"'),
        ("database.tf", '"azurerm_postgresql_flexible_server" "main"'),
        ("database.tf", '"azurerm_postgresql_flexible_server_database" "main"'),
        ("storage.tf", '"azurerm_storage_account" "main"'),
        ("storage.tf", '"azurerm_storage_container" "files"'),
    ],
)
def test_what_cannot_be_made_again_cannot_be_destroyed(file: str, resource: str) -> None:
    text = (INFRA / "terraform" / file).read_text(encoding="utf-8")
    body = text.split(f"resource {resource} {{", 1)[1].split("\n}", 1)[0]
    assert "prevent_destroy = true" in body


def test_the_camera_checkers_library_cannot_report_home(manifests: list[Manifest]) -> None:
    agents = [pod for name, _, pod in pods(manifests) if name == "Deployment/vision-agent"]
    assert agents
    for pod in agents:
        assert pod["hostAliases"] == [{"ip": "127.0.0.1", "hostnames": ["play.googleapis.com"]}]
