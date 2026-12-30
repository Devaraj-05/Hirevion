# ADR-0139: Backups tested by restoring them, and alerts that reach a person

- **Status:** Accepted; adds to ADR-0068 and ADR-0069
- **Date:** 2026-12-23
- **Sub-project:** SP-23 (C9 audit, Q156 and Q158)

## Context

`hv backup` (ADR-0068) made a good backup when somebody remembered to run it. It lay unencrypted beside the database, and was checked only when somebody ran the drill. The alert rules (ADR-0069) had no contact point: an alert was visible only to a person already looking at Grafana. Neither could say that it had stopped working. PRD §96 and §103 ask for both.

## Decision

### Backups

**A container of its own takes one every day and restores it.** `hirevion_core.backups` runs in the `backups` service, started by `hv backups start`. It has its own image: the API's never holds the database's tools or the administrator's password.

- **What is in one:** a `pg_dump` and the counts of its tables, rows, policies and protected tables, both from the same exported snapshot, so writes in between don't matter. And every file of the object storage, listed after the database, so that no file the database knows of is missing.
- **Locked** with AES-256-GCM, in chunks that can't be reordered or cut short, with a key of its own for each file, derived from `HV_BACKUP_KEY`. The hash of every locked file is in the backup's summary.
- **Files are kept once.** They go into a pool under a name derived from their content and the key, so a daily backup copies only what is new and the names say nothing.
- **Kept:** 7 daily, 4 weekly and 3 monthly ones, and always the newest two. A file leaves the pool when no kept backup names it.
- **Where:** a folder, which should be on another disk or machine, or a storage account of its own.

**A backup counts as good once it was restored.** Every day the newest one is restored into a scratch database, and all of this must hold:

1. each locked file is what was written, and opens;
2. the migration, tables, rows, policies and protected tables are those of the backup;
3. today's migrations run on it;
4. row-level security works: the application's role sees nothing without an organisation, and the isolation check finds no way past it;
5. every audit chain is unbroken;
6. 25 stored files, picked at random, are the same byte for byte.

**Each result is written to `backup_runs`** with its duration. A failure is tried again: a backup after 30 minutes, a test after 6 hours. Platform → Health shows the age of both, and three alerts watch them: no good backup for 26 hours, a failed test, no good test for 3 days. The absence of a result is what raises the first and last, so a container that never ran is noticed too.

### Alerts

**Grafana sends every alert to one contact point, set by the environment**: email, a webhook or both. Addresses, tokens and the mail server come from `HV_ALERT_*`; no file of the repository holds one.

- One fault is one message. A critical one is repeated every hour, a warning every four.
- Every rule has a severity and a link to its line in the runbook.
- Grafana keeps its own connection to the mail server, so alerts arrive when the platform's mail queue doesn't work.

**Silence is noticed in both directions.** One rule always fires and is posted to the platform's API; when it stops, the workers tell the same people directly. When the workers stop, Grafana says so. A rule whose data can't be read keeps its last state instead of raising a false alert, and the heartbeat stops in that case, so a broken data source is still noticed.

**`hv alert-test`** fires a test along the whole real way and waits for its own number in the mailbox and at a webhook.

## Consequences

- **Without `HV_BACKUP_KEY` no backup can be read.** A copy belongs in a password manager, apart from the backups, with the rest of `.env`.
- At most a day of work is lost (24 hours, plus the length of the backup). Continuous recovery to any minute needs a managed Postgres or WAL archiving, and stays in the cloud plan.
- A backup keeps what was erased later. After a restore, the erasures made since that backup must be run again (the runbook says how), and a backup is gone after three months at the latest.
- The daily test needs free space for a second copy of the database. It runs on the same server unless `HV_BACKUP_TEST_POSTGRES_HOST` names another.
- If the platform and Grafana stop together, only something outside notices: `HV_ALERT_HEARTBEAT_URL` can name such a service.
- A real mail server or chat webhook needs the owner's account. Only the local mailbox and a local webhook have been tried.

## Alternatives

- **pgBackRest or WAL-G:** both give recovery to any minute, and neither covers the object storage or our own checks. Worth it with a self-run production database; a managed one has it built in.
- **An outside alerting service** (PagerDuty, Opsgenie): needs an account and a subscription. The webhook reaches either later.
