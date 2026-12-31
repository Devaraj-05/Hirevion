# Putting Hirevion into Azure

For the person who runs Hirevion. The first time takes about a day, half of it waiting; a release after that takes about half an hour. What everything is and why: [infra/README.md](../../infra/README.md).

Do it for **dev** first, then staging, then production. Nothing here has been run against a real account yet, so expect to correct something in dev, and correct it here too.

## Before you begin

You need:

- An Azure subscription (best one per environment), and in it the roles *Owner* on the subscription and *Application Administrator* or a group already made. Creating it, and the card behind it, is the owner's step.
- A domain whose name servers you can change.
- An Entra ID group for administrators, with you in it. Its object id is `admin_group_id`.
- Contracts and keys: OpenAI, Deepgram, ElevenLabs, and a mail service that sends for your domain ([candidate-email.md](candidate-email.md)).
- On your PC: `az`, `docker`, `kubectl`, `kubelogin`, `helm`, `tofu` (1.11 or later), `trivy`, Python 3.12 with `pyyaml`. Use Linux or WSL; the scripts are bash.
- An address of your own that doesn't change (`operator_ip_ranges`). The control plane, the vault and the registry answer nobody else.

Ask Azure for quota now, under *Quotas*: Dasv5 processors (production runs on 44 and grows to 106 by itself; ask for 130, since updates need room), Azure Database for PostgreSQL Ddsv5 with zone redundancy, all in Central India.

## The first time

**1. The place for Terraform's state.** Change `storage_account_name` in the three `infra/terraform/environments/*.backend.hcl` to a name of your own, then:

```bash
az login && az account set --subscription <id>
bash infra/scripts/bootstrap.sh
```

**2. Your answers.** Copy `infra/terraform/environments/people.example.tfvars` to `people.tfvars` beside it and fill it in. In `<environment>.tfvars` set `domain`, `name_suffix` and `monthly_budget`. In `infra/k8s/overlays/<environment>/answers.json` set the mail server and addresses.

**3. The infrastructure, first half.** About 40 minutes.

```bash
cd infra/terraform
tofu init -backend-config=environments/dev.backend.hcl
tofu plan  -var-file=environments/dev.tfvars -var-file=environments/people.tfvars -out=dev.tfplan
tofu apply dev.tfplan
```

Read the plan before you apply it. If the vault refuses to store secrets with *Forbidden*, Azure hasn't noticed your new role yet: wait five minutes, plan and apply again.

**4. The domain.** `tofu output name_servers` prints four names; enter them where the domain was bought. Certificates can only be issued once this has gone round, usually within an hour.

**5. The vendors' keys.** Each is typed once, and is in no file. `read` keeps it out of the shell's history:

```bash
for name in openai-api-key deepgram-api-key elevenlabs-api-key smtp-password; do
  read -rsp "$name: " value; echo
  az keyvault secret set --vault-name <vault> --name $name --value "$value" --output none
done
```

With `livekit_mode = "cloud"` also `livekit-api-key` and `livekit-api-secret`.

**6. The first release.**

```bash
bash infra/scripts/release.sh build  dev 1.0.0
FIRST_RELEASE=1 bash infra/scripts/release.sh deploy dev 1.0.0
```

**7. Let Front Door in.** The release made the edge's private link. Now connect Front Door to it: set `edge_ready = true` in `dev.tfvars`, plan and apply as in step 3, then say yes to its request:

```bash
link=$(az network private-link-service show -g hirevion-dev-nodes -n hirevion-edge --query id -o tsv)
az network private-endpoint-connection list --id "$link" -o table          # look at who asks
az network private-endpoint-connection approve --id <the pending one's id> --description "Front Door"
```

It takes up to half an hour until the addresses answer: `https://api.<domain>/api/v1/health/ready`.

**8. The first person.** Invite the platform's first administrator, with your own name and address. It prints a link that is good for 72 hours; open it yourself and set a password.

```bash
kubectl -n hirevion exec -i deploy/api -c api -- python - "you@example.com" "Your Name" <<'PY'
import asyncio, sys
from hirevion_core.db.session import create_database
from hirevion_core.identity.bootstrap import create_super_admin
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.settings import load_core_settings

async def main():
    db = create_database(load_core_settings(), "app")
    print(await create_super_admin(db, email=sys.argv[1], name=sys.argv[2], settings=load_identity_settings()))
    await db.dispose()

asyncio.run(main())
PY
```

There are no made-up users in the cloud, and the development passwords don't exist there.

**9. Try what no tool could.** In this order; stop at the first that fails.

- [ ] Sign in, make a job, upload a resume, see its score. (Files, virus scanner, AI)
- [ ] The candidate gets the email. (Mail service, SPF and DKIM)
- [ ] A whole interview with the desktop app and a phone as third eye. The recording plays afterwards. (LiveKit, recorder, shared folder)
- [ ] The same from a network that lets out only port 443: a phone's hotspot with UDP blocked in Windows' firewall. (TURN)
- [ ] An answer in the code editor is run. (Code runners)
- [ ] `kubectl -n hirevion delete pod -l app=interview-agent` during an interview: the interview goes on to its end.
- [ ] Stop the workers (`kubectl -n hirevion scale deploy/worker --replicas 0`) for ten minutes: the alert "Outbox stuck" reaches you by email. Start them again.
- [ ] Bring yesterday's database back into a second server: [cloud-disaster-recovery.md](cloud-disaster-recovery.md), *A practice run*.

Then point the desktop app's build at the environment (`HV_API_URL=https://api.<domain>`).

## A release

```bash
bash infra/scripts/release.sh build  staging 1.4.0
bash infra/scripts/release.sh deploy staging 1.4.0      # look at it; then
bash infra/scripts/release.sh build  production 1.4.0
bash infra/scripts/release.sh deploy production 1.4.0
```

What `deploy` does, and what a candidate notices:

1. **Checks** that every value and every secret is there. Nothing has changed yet.
2. **The database.** The migrations run as a job of their own, in one transaction. If they fail, nothing has changed, the running version goes on, and the script stops.
3. **The services**, new ones beside the old. The API finishes the requests it has in hand.
4. **Running interviews stay where they are.** An old agent takes no new interview and stops when its last one ends, up to 140 minutes later. So for two and a half hours two versions run side by side. The same holds for LiveKit's servers and the recorder. The signalling line may be cut once when the edge changes; clients connect again by themselves and the voice goes on.
5. **The code runners**, one after the other.
6. **Asks the four public addresses** whether they answer.

For this to be safe, **a migration must fit the version before it**: add first, use it in the next release, and take away only in the one after that. That is also what makes going back possible.

### Going back

```bash
bash infra/scripts/release.sh rollback production 1.3.2
```

It puts the earlier services back and leaves the database as it is. If a migration itself was wrong, write a new one that corrects it. Restoring the database loses everything since, and is the last resort ([cloud-disaster-recovery.md](cloud-disaster-recovery.md)).

## Changing the infrastructure

1. Change `infra/`, then `bash infra/scripts/validate.sh`.
2. `tofu plan` for staging, read it, apply it, look; then the same for production.
3. **Stop when a plan says "destroy" or "must be replaced"** next to the database, the storage account, the vault or the cluster. The first three are protected and the plan will fail; the cluster isn't, and replacing it ends every interview.

Node machines get their updates on Sundays between 00:30 and 06:30 (India). A machine with a running interview is left alone for up to 150 minutes.

## Rotating secrets

| Secret | How |
|---|---|
| The database's passwords, LiveKit's | `secrets_version = 2` in the tfvars, apply, then **at once** `release.sh deploy` with the running version. Between the two, new connections fail for some minutes: do it at night. With LiveKit self-hosted, running interviews break; choose a time without any. |
| Redis' key | `az redisenterprise database regenerate-key`, put the new one into the vault as `valkey-password`, deploy again, reimage the code runners. |
| A vendor's key | Make the new one at the vendor, `az keyvault secret set`, `kubectl -n hirevion rollout restart deploy`, then delete the old one there. |
| The sealing keys (`mfa-key`, `sso-key`, `mail-key`, `protected-details-key`, `integrations-key`, `identity-photos-key`) | **Don't.** What they sealed can't be read with another key. There is no program yet that seals everything anew. |

## Open ports, and customers in the EU

What a customer's network has to let out, when their IT asks:

| To | Port | For |
|---|---|---|
| `app.`, `candidate.`, `api.`, `eye.`, `livekit.`, `storage.<domain>` | 443, TCP | Everything but voice and pictures |
| The media machines | 7882 to 7885 and 3478, UDP | Voice and pictures, the best way |
| The media machines | 7881, TCP | The same, where UDP is blocked |
| `turn.<domain>` | 443, TCP (TLS) | The same, where only web pages are let out |

The media machines' addresses change when they grow or are renewed, so a customer who lists addresses should list `turn.<domain>`.

For customers in the EU set `log_retention_days = 183` or more, and the retention of proctoring events in the product to at least 183 days. The first adds a little to *Logs* below. Why: [logs.md](../legal/eu-ai-act/logs.md).

## Sizes

What each number is based on. Measured: one API process answers 30 requests a second, also with 50,000 candidates, where a candidate's page and the dashboard are a little over their budget ([load-testing.md](load-testing.md)). 50 interviews at once lose no answer and keep their pace in the conversation, the database and the queue. With sound, an interview takes about 0.4 cores in the agent, measured with two at once on a PC. Set, not measured on these machines: 10 interviews to an interview agent, 4 to a vision agent. Do a load test in staging (`hv load-interviews --interviews 10,25,50`) before a large customer.

| | small | medium | large |
|---|---|---|---|
| Interviews at the same time | 20 | 60 | 200 |
| Interviews a month (assumed) | 500 | 3,000 | 12,000 |
| Agent machines (D8as_v5) | 2 | 6 | 20 |
| General machines (D4as_v5) | 2 | 4 | 10 |
| Media machines (D4as_v5) | 2 | 3 | 8 |
| Code runners (D4as_v5) | 2 | 2 | 4 |
| PostgreSQL, with standby | D4ds_v5, 128 GB | D8ds_v5, 512 GB | D16ds_v5, 1 TB |
| Redis, with standby | Balanced B3 | Balanced B5 | Balanced B10 |

"small" is `production.tfvars` as it stands. For the others change the tfvars, and `maxReplicas` in `infra/k8s/overlays/production`.

## What it costs

US dollars a month, Azure's public list prices for Central India on **23 December 2026**, without tax:

| | small | medium | large |
|---|---:|---:|---:|
| Machines and cluster | 964 | 1,896 | 5,219 |
| Database, with standby | 764 | 1,594 | 3,188 |
| Redis | 99 | 237 | 479 |
| Front Door and firewall | 416 | 845 | 2,389 |
| Files, recordings kept 90 days | 48 | 198 | 738 |
| Network and registry | 184 | 214 | 322 |
| Logs | 290 | 966 | 2,415 |
| **Together** | **2,764** | **5,949** | **14,749** |
| For each interview | 5.53 | 1.98 | 1.23 |

`python infra/scripts/cost.py` asks for today's prices and shows how each number is made: 0.8 GB recorded per interview, half of that watched again, 3 to 25 GB of logs a day, machines running all the time at the least number. Promising Azure one or three years makes machines and database a good deal cheaper.

**Not in it**, and likely more than all of the above at the larger sizes: OpenAI, Deepgram and ElevenLabs, which are paid by the minute (the product shows each interview's cost); the mail service; Azure's support plan; tax; and the copies in the partner region.

The budget alarm (`monthly_budget`) writes to `alert_emails` at 50, 80 and 100%, and when the month is heading for 110%. It stops nothing.

## When a step fails

| What you see | What it is |
|---|---|
| `not in the vault ...` | Step 5 isn't done for that name. |
| Pods stay in `ContainerCreating`, "failed to mount secrets" | The service may not read a secret: `kubectl -n hirevion describe pod`. Usually a role that is minutes old; wait. |
| The migration fails with `permission denied for schema public` | The database belongs to someone else than its administrator. As `hirevion_admin`: `ALTER DATABASE hirevion OWNER TO hirevion_admin;` |
| `edge` doesn't become ready, no secret `edge-tls` | The certificate isn't issued: `kubectl -n hirevion describe certificate edge`. Nearly always the name servers (step 4). |
| 403 from every address | Another Front Door than ours, or `FRONT_DOOR_ID` is old: `release.sh deploy` again. |
| 403 now and then, with a page of Microsoft's | The firewall: *Front Door WAF* logs name the rule. Make an exception for that rule and field, never switch the set off. |
| A whole environment is slow | Open the `Hirevion` alerts first; then [observability.md](observability.md). |
