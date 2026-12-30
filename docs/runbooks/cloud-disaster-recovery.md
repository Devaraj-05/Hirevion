# When something in the cloud is lost

Keep a copy of this page outside the cloud. It is written for the worst hour: find your case in the table, follow its steps.

**First, always:** write down the time. Say in the team who leads. If candidates are in interviews, tell the recruiters to stop inviting (they can cancel and book again; nobody is marked down for a broken interview).

| What is lost | What is gone for good | How long until it works | Go to |
|---|---|---|---|
| A pod, a machine | Nothing | Minutes, by itself | - |
| One of the three zones | Nothing. Interviews on its machines break off and can be rejoined once | Database 1 to 2 minutes, the rest up to 15, by itself | [A zone](#a-zone) |
| Data deleted or spoiled by a mistake | What changed since the moment you go back to; up to 5 minutes more | 1 to 3 hours | [The database, back in time](#the-database-back-in-time) |
| Files deleted | Nothing within 14 days | An hour | [Files](#files) |
| Redis | Places in queues; the work is taken up again from the database | Half an hour | [Redis](#redis) |
| The cluster | Interviews that were running | 2 hours | [The cluster](#the-cluster) |
| The key vault | Nothing within 90 days | Minutes | [The key vault](#the-key-vault) |
| The whole region | Up to an hour of the database; files of up to a day | A day | [The region](#the-region) |

The times are what Azure states and what the steps should take. **None has been measured by us**: the practice run below is how you find out. Until then promise customers no numbers.

What is copied, where, and for how long:

| | How | Kept | Another region |
|---|---|---|---|
| Database | Continuously, by the server | 35 days (staging 14, dev 7) | Production: yes |
| Database, second copy at once | Standby in another zone | - | No |
| Files | Every version and deletion for 14 days; a nightly copy in a separate vault | 30 days | Production: yes |
| Secrets | Deleted ones can be brought back | 90 days | By Azure |
| Everything else | It is code: this repository | - | Yes |

Keep apart from Azure, in the company's safe: the sealing keys (`mfa-key`, `sso-key`, `mail-key`, `protected-details-key`, `integrations-key`, `identity-photos-key`). Without them a restored database can't open what they sealed. Print them once from the vault, by two people, after the first release.

## A zone

Nothing to do but watch. `az postgres flexible-server show -g hirevion-production -n <server> --query highAvailability.state` says `Healthy` again when a new standby exists. If the database doesn't change over within five minutes: `az postgres flexible-server restart -g ... -n ... --failover Forced`.

## The database, back in time

For a wrong deletion or a migration that spoiled data. You make a **second** server from the past; the damaged one stays until you are sure.

1. Stop what writes: `kubectl -n hirevion scale deploy api worker interview-agent vision-agent --replicas 0`. Running interviews end.
2. Find the last good minute (audit log, release time), in UTC.
3. Make the server of that minute. Between 15 minutes and 2 hours, by size:

   ```bash
   az postgres flexible-server restore -g hirevion-production -n hirevion-production-back1 \
     --source-server hirevion-production-in01 --restore-time 2027-03-04T09:12:00Z \
     --vnet hirevion-production --subnet postgres --private-dns-zone <the zone's id>
   ```

4. Look at it before you use it: from a pod, count the jobs, candidates and interviews, and open one that was damaged.
5. **If only some rows are lost**, copy those from the restored server into the running one. Everybody else keeps what they did since. Prefer this.
6. **If all of it must go back**, let Terraform look after the new server: `tofu state rm` the old one, `tofu import` the new, apply. Then `release.sh deploy` with the version that fits the data; it takes the new address from Terraform. A standby has to be switched on again; `apply` does it.
7. Put back what people had erased in between. Candidates' erasure requests since that minute are in the audit log of the damaged server: carry each out again. This is the law, not a courtesy.
8. Start the services: `release.sh deploy`. Delete the old server only after a week.

## Files

- **Deleted or overwritten in the last 14 days:** `az storage blob undelete`, or copy an earlier version over the present one. For a whole folder: portal, *Data protection*, *Restore containers*.
- **The account itself deleted:** portal, *Storage accounts*, *Restore deleted accounts*, within 14 days.
- **Longer ago, or the account can't be trusted:** *Backup vaults*, `hirevion-production`, *Restore* into a new, empty account; then change the account's name in `storage.tf` and deploy again.

Files a candidate had erased come back too with a restore. Carry their requests out again (step 7 above).

## Redis

It holds nothing that isn't in the database. If it is broken: `tofu apply -replace=azapi_resource.redis_database`, put its new key into the vault as `valkey-password`, `kubectl -n hirevion rollout restart deploy`, reimage the code runners. The outbox sends again what nobody confirmed. Limits on sign-in attempts start from zero, and running interviews break off.

## The cluster

1. `tofu apply` makes a new one if it is gone. If it is there and broken, first try `release.sh deploy` with the running version; it puts everything in place again.
2. `edge_ready = false`, apply; `FIRST_RELEASE=1 release.sh deploy`; `edge_ready = true`, apply; approve the link ([cloud-deployment.md](cloud-deployment.md), step 7).
3. Stores, files and secrets were never in the cluster. Nothing has to be restored.

## The key vault

It can't be deleted for good for 90 days: `az keyvault recover --name <vault>`, or `az keyvault secret recover` for one secret. If a secret was overwritten, `az keyvault secret list-versions` has the earlier one.

**If somebody got in**, that is a different emergency: rotate what can be rotated ([cloud-deployment.md](cloud-deployment.md)), revoke the vendors' keys at the vendors, sign everybody out, and follow the breach procedure in [monitoring-and-incidents.md](../legal/eu-ai-act/monitoring-and-incidents.md). In India the Data Protection Board and the people concerned must be told.

## The region

Central India is gone and Microsoft gives no time. The owner decides, because this moves candidates' data to South India (still in the country) and loses up to an hour.

1. In `production.tfvars`: `location = "southindia"`, a new `name_suffix`. South India has no zones: `zones = []`, no `postgres_standby`, `storage_copies = "LRS"`. Check the machine sizes there: `az vm list-skus -l southindia`.
2. A new state: another `container_name` in the backend file. Don't touch the old one.
3. Database, before `tofu apply`: `az postgres flexible-server geo-restore --location southindia ...`, then `tofu import` it.
4. `tofu apply`; then the sealing keys **from the safe**, not the new ones Terraform made: `az keyvault secret set` for each. The vendors' keys as in the first deployment.
5. Files: *Backup vaults*, *Cross region restore*, into the new account.
6. Release, connect Front Door, change the name servers at the registrar.
7. Go through the list of step 9 in [cloud-deployment.md](cloud-deployment.md) before you invite anybody.

## A practice run

Before the first customer, and then every six months. In staging; it costs a few dollars.

- [ ] Restore the database to yesterday, 15:00, into a second server. Count rows, open a candidate. **Write down how long it took.** Delete the second server.
- [ ] Delete a test candidate's resume from the storage account and bring it back.
- [ ] `az postgres flexible-server restart --failover Forced` during a test interview (production's size, for the hour). Write down for how long the API answered with errors.
- [ ] Delete the staging cluster and build it again from this page.
- [ ] Read this page as if you had never seen it, and correct it.

| Date | Who | Database back after | Failover took | What we changed |
|---|---|---|---|---|
| | | | | |

The product's own encrypted backups ([backup-and-restore.md](backup-and-restore.md)) are a further copy that doesn't depend on Azure. In the cloud they aren't set up yet: they need a place outside this subscription, and the owner has to choose it.
