# Backup, restore and the recovery drill

Local backup and recovery for the development stack (SP-23, ADR-0068). Cloud backup and disaster recovery (managed Postgres point-in-time restore, storage redundancy) belong to the Cloud Migration Plan; the drill below is what that plan's runbook will repeat against the cloud services.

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

Run the drill after any migration that changes many tables, and at least monthly.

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
