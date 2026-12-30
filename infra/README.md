# Cloud infrastructure

Hirevion on Azure, in Central India, written as code. No cloud account was used to write it: it is checked by tools and against made-up providers, and has **never been applied for real**. What that leaves unproved is listed at the end.

| | |
|---|---|
| [terraform/](terraform/main.tf) | Everything Azure provides: network, database, Redis, files, key vault, cluster, Front Door with its firewall, alerts, budget. `main.tf` says what is in which file. |
| [terraform/environments/](terraform/environments/production.tfvars) | What differs between dev, staging and production: sizes, and nothing else. |
| [k8s/](k8s/base/kustomization.yaml) | What runs in the cluster, with one overlay per environment. |
| [images/edge/](images/edge/Caddyfile) | The front door inside the cluster. The other container files are beside the code they pack. |
| [scripts/](scripts/release.sh) | `bootstrap.sh` (once), `release.sh` (build, deploy, rollback), `validate.sh` (the checks), `cost.py` (today's prices). |
| [tests/](tests/test_policies.py) | Rules of our own that every manifest keeps. |

To put it into an account: [docs/runbooks/cloud-deployment.md](../docs/runbooks/cloud-deployment.md). When something is lost: [docs/runbooks/cloud-disaster-recovery.md](../docs/runbooks/cloud-disaster-recovery.md). Why it is built this way: [ADR-0171](../docs/architecture/adr/0171-the-cloud-as-code.md).

## The way through it

```
browser, desktop ──TLS──► Front Door (certificates, firewall, limits)
                              │ private link
                              ▼
                     edge (Caddy) ──► web, API ──► PostgreSQL, Redis, files, key vault
                              │                    (private addresses only)
                              ▼
candidate's voice, camera ──► LiveKit ◄── interview agent, vision agent ──► AI and speech vendors
   (UDP, or TURN on 443)       (machines of its own)
code answers: worker ──► Redis ──► code runners (machines of their own, away from the database)
```

- **No secret is in a file, in Terraform's state or in a plan.** Terraform makes the internal ones and writes them straight into the key vault; a person puts in the vendors' keys. (The state does hold the SSH key that Azure asks for on the code runners' machines. It opens nothing: port 22 is closed from everywhere.) Each service signs in as itself and can read only its own ([identity.tf](terraform/identity.tf)).
- **The object storage has no key at all.** The API signs links with a key it asks for as itself ([identity.py](../backend/core/src/hirevion_core/storage/identity.py)).
- **Technical logs are kept for 90 days** (`log_retention_days`), and need 183 or more for customers in the EU ([logs](../docs/legal/eu-ai-act/logs.md)).

## Voice and pictures: whose servers

`livekit_mode` decides, and it decides where candidates' voices go:

| | `self_hosted` (the default) | `cloud` |
|---|---|---|
| Who runs the media servers | We do, on machines in Central India | LiveKit |
| Where voice and pictures travel | From the candidate to our machines and back; nowhere else | Through LiveKit's network. Which region depends on the plan bought there; without a written promise of it, count it as leaving India |
| On paper | Nothing to add | LiveKit becomes a processor: contract, privacy notice and the DPDP register must name it first |
| Server-side recording (LiveKit's recorder) | Yes | No: it writes only to an account with a key, and ours has none. The desktop's own recording is unaffected |
| Work | Machines, versions and ports are ours to look after | None |

In both modes the speech vendor (Deepgram, ElevenLabs) and the AI vendor (OpenAI) hear and read the interview; that is decided in their contracts, not here.

## Checking it

```bash
bash infra/scripts/validate.sh        # everything; no account, nothing is made
bash infra/scripts/validate.sh policies
bash infra/scripts/validate.sh images # builds each container once; slow, so only when asked
```

It needs OpenTofu (or Terraform 1.11 and later), tflint, Trivy, kubectl and kubeconform. Written with OpenTofu 1.13.13, tflint 0.66.0 with its azurerm rules 0.33.0, Trivy 0.77.0, kubeconform 0.8.0. Set `TOOLS` to their folder if they aren't on the PATH.

| Check | What it proves |
|---|---|
| `tofu fmt`, `validate`, tflint | It is well formed, and every name and value exists in the provider |
| `tofu test` ([plan.tftest.hcl](terraform/tests/plan.tftest.hcl)) | Production plans as a whole; stores are private, backups and standby are on, only media machines are public; both LiveKit modes work; all 17 of the product's alerts are there |
| kustomize, kubeconform | Every manifest is valid for Kubernetes 1.34, and so are cert-manager's and the vault driver's kinds |
| [tests/](tests/test_policies.py) | No root, no secret, images pinned, limits set; a release waits for running interviews; each service reads exactly its secrets; the edge has the local Caddy's routes |
| [tests/test_edge_running.py](tests/test_edge_running.py), with `EDGE_IMAGE` set to the built image | The edge starts without root or a writable disk; only our Front Door gets in, on every host |
| Trivy | No known misconfiguration, except the accepted ones in [.trivyignore.yaml](.trivyignore.yaml), each with its reason |

## Not proved until it runs

A plan against made-up providers doesn't know what Azure refuses. Look at these first, in dev:

1. **Quotas and offers.** A new subscription may not have the machine sizes, or zone-redundant PostgreSQL, in Central India. Ask for them early; it can take days.
2. **The cluster and the media machines' own addresses.** The cluster sends its traffic through a NAT gateway; the media subnet deliberately has none, because LiveKit must see its machine's own address. Azure may insist on one for every subnet.
3. **TURN on port 443**, for candidates whose network blocks everything else. Try it from such a network (runbook, step 9).
4. **Redis.** The product was tested with Valkey; Azure's Redis has the commands it uses, but nobody has run the tests against it.
5. **Metrics and alerts.** The names of the metrics must arrive as Grafana sees them locally. Compare one before trusting silence.
6. **The interview agent's image** hasn't been built since its last correction ([ADR-0171](../docs/architecture/adr/0171-the-cloud-as-code.md)). `validate.sh images` builds them all.
7. **The firewall's rules** may refuse an odd resume or answer. Watch its log in staging for a week.
