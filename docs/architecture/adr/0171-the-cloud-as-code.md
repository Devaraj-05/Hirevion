# ADR-0171: The cloud as code

- **Status:** Accepted; never applied to a real account
- **Date:** 2026-12-23
- **Sub-project:** Audit completion (Q157)

## Context

- **What was decided before:** Azure, Central India, Front Door's firewall instead of a gateway product, and that LiveKit needs UDP, which Azure Container Apps can't give (master plan, decisions on cloud services).
- **What was there:** Docker Compose on one PC, a container file for the API, and secrets in a file.
- **What the product needs from a cloud:** interviews of up to 140 minutes that survive a release, code from strangers that is run, candidates' voices that stay in the country, and secrets that are in no file.

## Decision

- **Everything runs in one Kubernetes cluster (AKS).** The interview agents take hours to stop and the media servers need UDP and an address of their own. Container Apps offers neither, and two platforms would be twice the work.
- **OpenTofu for Azure, plain Kustomize for the cluster.** The code uses only what Terraform 1.11 has too. No Helm chart of our own.
- **The code runners stand outside the cluster,** on machines in a subnet that reaches Redis, the key vault, the registry and the internet's web ports for updates, but neither the database nor the cluster. They run answers under gVisor, in containers without any network. Whoever got out of one would find an empty machine and the key of Redis.
- **One way in:** Front Door, through a private link, to Caddy in the cluster. No address of the web, the API or the files is public. Caddy refuses requests that don't carry our Front Door's id. Files go the same way, because the storage account has no public address.
- **Media servers are the exception.** They have public addresses, on machines of their own. All connections share four UDP ports (7882 to 7885), so the firewall has four holes and not ten thousand. TURN on 443 is for networks that let nothing else out.
- **LiveKit is self-hosted unless `livekit_mode = "cloud"`.** The default keeps voice and pictures on machines in India. LiveKit Cloud makes LiveKit a processor, may take them abroad, and records nothing on the server, since our storage account has no key to give it. [infra/README.md](../../../infra/README.md) has the table.
- **No secret in a file, a plan or a state.** Terraform's ephemeral values and write-only arguments make them and put them straight into the key vault. Each service has its own identity and reads only its own. Two exceptions: the code runners share Redis' key, because Azure gives a database one pair; and the state holds an SSH key for their machines, whose port 22 is closed.
- **No key for the files.** The API signs links with a delegation key it asks for as itself. This took 160 lines and no new dependency (`hirevion_core/storage/identity.py`).
- **A release is a script, in a fixed order:** check, migrate as a job, services, code runners, ask the addresses. Agents finish their interviews first. Going back changes the services and never the database, so a migration must fit the version before it.
- **Email isn't in it.** Azure's mail service has to be confirmed by a person in the domain's records, and the product already speaks SMTP to any provider.

## What it changed in the product

- **The migrations run without a superuser.** A managed PostgreSQL has none, and three things failed:
  - handing functions to a role the administrator had just made (`createrole_self_grant`);
  - that role owning something in `public` (`let_owners_own`, only inside the migration's transaction);
  - naming role attributes that were already so (they are named only when they must change).
- **`python -m hirevion_core.run`** starts the worker, the migrations and a sign of life the cluster can ask for.
- **Redis over TLS** (`VALKEY_TLS`), and Chromium without its own sandbox in a container that has no rights to make one (`HV_PDF_CONTAINED`).

## Proved, and not

- **Proved here:** both migration runs, the isolation check and the app role on PostgreSQL 17 with an administrator that isn't a superuser; manifests against Kubernetes 1.34's schema; our own rules in `infra/tests`. `infra/scripts/validate.sh` runs these and the Terraform checks.
- **Not proved:** anything that only Azure can answer. [infra/README.md](../../../infra/README.md) lists what to look at first.

## Alternatives

- **Container Apps with LiveKit Cloud:** less to look after, but voices leave our control, and an agent gets ten minutes to stop.
- **Bicep:** it can't test against made-up providers, and holds only for Azure.
- **Code runners inside the cluster under gVisor:** cheaper by two machines. A mistake in one network rule would then stand between a stranger's code and the database.

## Consequences

- **Costs about 2,800 US dollars a month at the smallest production size,** before AI and speech ([cloud-deployment.md](../../runbooks/cloud-deployment.md)).
- **Kubernetes has to be understood** by whoever runs this.
- **Open:** a first real apply, a restore that somebody timed, the product's own encrypted backup outside Azure, and the heartbeat of ADR-0139 (availability tests from outside take its place).
