"""Writes infra/k8s/base/secrets.yaml and the media component's: which secret of the key vault each
service gets, and under what name. Run it after changing the table; infra/tests/test_policies.py
fails when the files, this table and infra/terraform/identity.tf don't say the same.

    python infra/scripts/secret_classes.py
"""

from __future__ import annotations

from pathlib import Path

K8S = Path(__file__).resolve().parents[1] / "k8s"

# The secret's name in the vault -> the setting the program reads.
SETTINGS = {
    "postgres-admin-password": "POSTGRES_PASSWORD",
    "postgres-app-password": "POSTGRES_APP_PASSWORD",
    "postgres-relay-password": "POSTGRES_RELAY_PASSWORD",
    "valkey-password": "VALKEY_PASSWORD",
    "livekit-api-key": "LIVEKIT_API_KEY",
    "livekit-api-secret": "LIVEKIT_API_SECRET",
    "openai-api-key": "OPENAI_API_KEY",
    "deepgram-api-key": "DEEPGRAM_API_KEY",
    "elevenlabs-api-key": "ELEVENLABS_API_KEY",
    "candidate-token-key": "HV_CANDIDATE_TOKEN_KEY",
    "mfa-key": "HV_MFA_KEY",
    "sso-key": "HV_SSO_KEY",
    "mail-key": "HV_MAIL_KEY",
    "mail-events-secret": "HV_MAIL_EVENTS_SECRET",
    "smtp-password": "HV_SMTP_PASSWORD",
    "protected-details-key": "HV_PROTECTED_DETAILS_KEY",
    "integrations-key": "HV_INTEGRATIONS_KEY",
    "identity-photos-key": "HV_IDENTITY_PHOTOS_KEY",
}

AI = ["openai-api-key", "deepgram-api-key"]
APP = ["postgres-app-password", "valkey-password", "livekit-api-key", "livekit-api-secret"]
SEALS = ["sso-key", "mail-key", "protected-details-key", "integrations-key", "identity-photos-key"]

SERVICES = {
    "api": [*AI, *APP, *SEALS, "candidate-token-key", "mfa-key", "mail-events-secret"],
    "worker": [*AI, *APP, *SEALS, "postgres-relay-password", "smtp-password"],
    "migrate": ["postgres-admin-password", "postgres-app-password", "postgres-relay-password"],
    "interview-agent": [*AI, "elevenlabs-api-key", *APP],
    "vision-agent": APP,
}
MEDIA = {
    "livekit": ["valkey-password", "livekit-api-key", "livekit-api-secret"],
    "egress": ["valkey-password", "livekit-api-key", "livekit-api-secret"],
}

HEAD = """\
# Written by infra/scripts/secret_classes.py; change the table there.
# The driver fetches these from the key vault as the service's own identity when its pod starts,
# and hands them to the pod. Nothing else in the cluster, and no file here, holds a secret.
"""


def secret_class(service: str, namespace: str, secrets: list[str]) -> str:
    client = f"${{CLIENT_ID_{service.upper().replace('-', '_')}}}"
    lines = [
        "apiVersion: secrets-store.csi.x-k8s.io/v1",
        "kind: SecretProviderClass",
        "metadata:",
        f"  name: {service}",
        f"  namespace: {namespace}",
        "spec:",
        "  provider: azure",
        "  parameters:",
        "    keyvaultName: ${VAULT}",
        "    tenantId: ${TENANT_ID}",
        f"    clientID: {client}",
        "    objects: |",
        "      array:",
    ]
    for secret in secrets:
        lines += ["        - |", f"          objectName: {secret}", "          objectType: secret"]
    lines += ["  secretObjects:", f"    - secretName: {service}-secrets", "      type: Opaque"]
    lines.append("      data:")
    for secret in secrets:
        lines += [f"        - objectName: {secret}", f"          key: {SETTINGS[secret]}"]
    return "\n".join(lines) + "\n"


def written(services: dict[str, list[str]], namespace: str) -> str:
    return HEAD + "---\n".join(secret_class(s, namespace, names) for s, names in services.items())


FILES = {
    K8S / "base" / "secrets.yaml": written(SERVICES, "hirevion"),
    K8S / "components" / "self-hosted-media" / "secrets.yaml": written(MEDIA, "hirevion-media"),
}

if __name__ == "__main__":
    for path, text in FILES.items():
        path.write_text(text, encoding="utf-8", newline="\n")
        print(path)
