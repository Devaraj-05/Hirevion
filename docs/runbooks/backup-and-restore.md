# Backup, restore and the recovery drill

There are two kinds. **The scheduled backups** (below, ADR-0139) are taken every day, locked, kept outside the database and restored to test them. **`hv backup`** (further down, ADR-0068) makes one plain folder now, for example before risky work.

Local backup and recovery for the development stack (SP-23, ADR-0068). Cloud backup and disaster recovery (managed Postgres point-in-time restore, storage redundancy) belong to the Cloud Migration Plan; the drill below is what that plan's runbook will repeat against the cloud services.

## The scheduled backups

```bash
uv run hv env-sync          # writes HV_BACKUP_KEY into .env, once
uv run hv backups start     # starts the container; the first backup begins at once
uv run hv backups list      # the backups there are
uv run hv backups check     # when the last good one was; exit 1 when it is over 26 hours old
uv run hv backups run       # one now, with its test restore
uv run hv backups test      # restores the newest one again
uv run hv logs backups      # what it did, and why something failed
```

**First, keep a copy of `HV_BACKUP_KEY` in a password manager**, with the rest of `.env`. Without it no backup can be read, by anybody.

| Setting | Meaning | Default |
|---|---|---|
| `HV_BACKUP_HOST_FOLDER` | the folder they go to. Put it on another disk or machine than the database | `infrastructure/local/data/backups/scheduled` |
| `HV_BACKUP_AZURE_ACCOUNT`, `_KEY`, `_ENDPOINT` | a storage account of its own instead of the folder | none |
| `HV_BACKUP_AT` | when the daily backup starts, UTC | 20:30 (2:00 in India) |
| `HV_BACKUP_KEEP_DAILY`, `_WEEKLY`, `_MONTHLY` | how many are kept | 7, 4 and 3 |
| `HV_BACKUP_TEST_EVERY_DAYS` | how often the newest is restored and checked | 1 |
| `HV_BACKUP_TEST_POSTGRES_HOST` | another server for the test restore | the database's own |

On Linux the folder must be writable by user 10001, which the container runs as.

**Every day** it copies the database and the files that are new since the last backup, locks them (AES-256-GCM), and removes what is no longer kept. Then it restores the newest backup into a scratch database, `hirevion_restore_test`, and checks the counts, the migrations, row-level security, the audit chains and 25 files picked at random. The live database is only read. The scratch copy is dropped afterwards.

**Each result is in the table `backup_runs`** with its duration. Platform → Health shows the age of the last good backup and of the last good test. Alerts go out when a test fails, when there was no good backup for 26 hours, or no good test for 3 days (docs/runbooks/observability.md). They need Grafana and the workers running.

### Measured

On 2026-12-23 with containers of their own on the development PC, which was busy with other work. Synthetic data: 61,852 rows in 153 tables, 130 files (124 MB), migration 0068.

| Step | First backup | Second, with one new file |
|---|---|---|
| Backup | 271 s (dump 10 s, files 247 s) | 262 s |
| Recovery: fetch, unlock and restore the database | 105 s | 101 s |
| The whole test, checks included | 248 s | 221 s |

- **The backup was 273 s old when it was tested**, so that much work would have been lost.
- The second backup copied only the new file. Its time went into listing the folder through Docker's Windows mount. The listing was made lighter afterwards and not measured again.
- Recovery here leaves out copying the files back into the storage, which the test doesn't do.
- One changed byte in the locked database: the test failed after 4 s and was recorded as failed.

| Objective | Value | How it's met |
|---|---|---|
| Recovery point (RPO) | up to 24 hours, plus the backup's own length | one backup a day. `HV_BACKUP_AT` moves it; more often needs the cloud plan's continuous recovery |
| Recovery time (RTO) | the test's fetch and restore, plus copying the files back | in each test's result: `details->'recovery_seconds'` in `backup_runs` |

### Restoring one of them

1. Stop the API, the workers and the agents.
2. If the old database can still be read, list what was erased since the backup, because the backup still holds those people:

   ```sql
   SELECT occurred_at, organization_id, resource_id FROM audit_logs
    WHERE action = 'candidate.erased' AND occurred_at > '<the backup''s time>';
   ```

3. Unlock the backup into a folder, on this PC, where nobody else can read it:

   ```bash
   uv run hv backups fetch newest --to infrastructure/local/data/backups/restored
   ```

4. Restore that folder as described under "Restoring for real" below. If the backup's database had another name, add `--other-database`.
5. Erase the people of step 2 again (the candidate's page → Privacy). Without that list, ask each organisation for its erasure requests since the backup's date. This is a legal duty, not a nicety.
6. Delete the unlocked folder.

On a new machine: install the platform, put the saved `.env` back, copy the backup folder there, then do steps 3 to 6.

### In the cloud (a plan, not built)

A managed Postgres recovers to any minute of the last weeks by itself, and the storage account keeps deleted files for a time and a copy in a second region (the Cloud Migration Plan). The scheduled backups stay useful there as a copy that the cloud account's owner can't delete by mistake: run the same image as a daily job, with its target in another account. The drill to repeat there is this page's.

## What a backup holds

`uv run hv backup` writes a folder under `infrastructure/local/data/backups/<UTC time>/` (git-ignored), or the folder given with `--to`. It never writes into an existing folder.

| File | What it is |
|---|---|
| `database.dump` | `pg_dump --format=custom` of the application database (`POSTGRES_DB`), taken inside the Postgres container with its own tools |
| `blobs/` | every blob of the storage container: resumes, JDs, recordings, logos, report files. Each file is named by the SHA-256 of its blob name, so names Windows can't hold (two names differing only in case, `CON`, a trailing dot) back up safely. |
| `manifest.json` | the migration, the RLS policy count and each table's rows; the dump's SHA-256; each blob's real name, size, SHA-256 and content type |

**The counts are the dump's own.** They are taken just before and just after the dump and must agree. If writes land in between, the backup is tried again; after three tries it refuses and asks you to stop the API and workers.

**Not in the backup:**

- **Valkey.** It holds rate limits, sessions in flight, live interview state and event streams. All of these are rebuilt, or replayed from the Postgres outbox.
- **`.env`.** It holds every secret, including the keys that seal stored integration credentials and sign tokens. Keep a copy in a password manager. A restored database is of little use without the `.env` it was written with: sealed credentials can't be opened, and every signed-in session ends.
- **Other databases** in the cluster: the test databases and GlitchTip's.

## The recovery drill

```bash
uv run hv dr-drill
```

1. It takes a new backup.
2. It restores the dump into a scratch database (`hirevion_drill`) and the blobs into a scratch container (`hirevion-drill-<time>`, new each run). The live data is never written.
3. It checks the restored copy:
   - the same migration and the same number of RLS policies;
   - every table's row count equal to the manifest's;
   - every organisation's audit hash chain recomputed and intact;
   - every blob downloaded again, with its SHA-256 equal to the manifest's.
4. It deletes the scratch database and container, even when a check fails.

It prints each step's time and exits 1 on any mismatch. After a clean drill its backup is removed (`--keep` keeps it); after a failed one the backup is kept for a look.

**Last drill (2026-12-02, development PC):** 111 tables, 13,693 rows, 103 RLS policies, 2,926 blobs (447 MB), migration 0032. Backup 58 s, restore 62 s, checks 56 s. Everything matched.

| Objective | Local value | How it's met |
|---|---|---|
| Recovery point (RPO) | the last `hv backup` | Take one before risky work (migrations, bulk imports). The cloud plan sets continuous point-in-time recovery. |
| Recovery time (RTO) | about 2 minutes for the data above | The drill's restore and check time; it grows with the blobs (recordings). |

Run the drill after any migration that changes many tables. The daily test restore does the same for the scheduled backups.

## Restoring for real

```bash
uv run hv restore infrastructure/local/data/backups/<UTC time> --yes
```

1. **Stop the API, the workers and the agents first.** Without `--yes` the command only explains what it will do, and with `HV_ENVIRONMENT=production` it refuses.
2. **It checks the backup before touching anything:**
   - the backup's database is `POSTGRES_DB` (`--other-database` allows another);
   - its migration isn't newer than the code;
   - the dump's and every blob file's SHA-256 match the manifest.
3. **It restores into a database of its own**, `<POSTGRES_DB>_restoring`, and checks it there: the migration, policies, row counts and audit chains. If anything differs, that copy is dropped and the live database is untouched.
4. **It swaps the restored copy in by renaming.** The live database becomes `<POSTGRES_DB>_previous`, and its remaining connections are ended.
5. **It uploads every backed-up blob over the live container**, then downloads each again to check its hash.
   - Blobs added after the backup are left in place and listed in the backup folder's `extra-blobs.txt`. Remove them by hand if they shouldn't stay: they may hold personal data with no record pointing at it.
   - If the blob check passes, `<POSTGRES_DB>_previous` is dropped. Otherwise it is kept, and the command says so.
6. **If the backup is at an older migration**, run `uv run hv migrate`. Then start the services again. Users sign in again if their sessions were made after the backup.

Postgres and Valkey listen on 15432 and 16379 on this PC, so prefix the commands with `POSTGRES_PORT=15432 VALKEY_PORT=16379`, as for the other database commands.
