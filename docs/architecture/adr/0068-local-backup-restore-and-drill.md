# ADR-0068: Local backup, restore and the recovery drill

- **Status:** Accepted (D7-3)
- **Date:** 2026-12-02
- **Sub-project:** D7-3 (SP-23: production hardening, recovery)
- **Request:** the product owner, 2026-12-01: "continue with D6-2 then D6-3 and D7".

## Context

- **Master plan §14 SP-23** asks for "backup/restore and DR drills (local)". PRD §103 Phase 11 lists disaster recovery, and §104's MVP list includes "Backup/DR". Cloud backup and DR are in the Cloud Migration Plan.
- **The local state:**
  - **Postgres** holds everything of record: tenants, audit chains, the outbox.
  - **Azurite** holds the blobs: resumes, recordings, logos.
  - **Valkey** holds rate limits, live state and streams.
  - **`.env`** holds the secrets.
- **No new dependencies or tools.** Postgres's own `pg_dump`/`pg_restore` run inside its container, and the CLI already depends on the Azure blob SDK.

## Decision

- **`uv run hv backup`** writes a dated folder (git-ignored) with the custom-format dump, the blobs and a manifest. It never writes into an existing folder.
  - **The manifest** records the migration, the RLS policy count and each table's rows. These are counted before and after the dump and must agree, so they describe the dump itself (three tries, then a refusal asking to stop the API). It also records the dump's SHA-256, and each blob's name, size, SHA-256 and content type.
  - **Blob copies** are files named by the SHA-256 of the blob name. Any blob name backs up safely on Windows, including case-only differences, reserved names and path characters.
- **Database commands** run as `docker compose exec -T postgres sh -c "…"` with the container's own superuser variable. Database names are checked against a plain-identifier pattern before they reach the shell line. psql reads its SQL from stdin and stops at the first error. Dumps stream to and from files.
- **Valkey and `.env` are not backed up.** Valkey's contents are rebuilt or replayed from Postgres. `.env` holds the secrets and sealing keys and is kept apart; the runbook says so, and the backup command prints it.
- **Every restore is checked before it counts.** The dump is restored into a database of its own. Its migration, RLS policy count and row counts are compared with the manifest, and every organisation's audit hash chain is recomputed (`AuditService.verify_chain`).
- **`uv run hv dr-drill`:**
  - restores into `hirevion_drill` and a scratch blob container named per run (a deleted container's name stays taken for a while on Azure);
  - checks every blob's hash, then deletes the scratch copies, even on failure;
  - times each step;
  - removes its backup after a clean run unless `--keep`, and keeps it after a failed one.
- **`uv run hv restore <folder> --yes`** replaces the live data only after the checks:
  1. **It refuses:**
     - without `--yes`, or with `HV_ENVIRONMENT=production`;
     - a backup of another database (unless `--other-database`);
     - a backup from a newer migration than the code;
     - a dump or blob copy whose hash differs from the manifest.
  2. **It restores** into `<db>_restoring` and checks it. A mismatch drops that copy and leaves the live database untouched.
  3. **It swaps the copy in by renaming.** The live database becomes `<db>_previous`, and its connections are ended. A failed `pg_restore` can never leave the live database empty.
  4. **It uploads the blobs, then downloads each again to check it.** Blobs added after the backup are listed in the backup folder's `extra-blobs.txt`, not deleted. `<db>_previous` is dropped only when the blob check passes.
- **The drill on the development PC (2026-12-02):** 111 tables, 13,693 rows, 103 policies, 2,926 blobs (447 MB). Backup 58 s, restore 62 s, checks 56 s; everything matched, and nothing scratch was left behind.

## Consequences

- A backup's restorability is checked, not assumed: the drill compares rows, policies, chains and bytes.
- `hv restore` runs the drill's restore-and-check path against a database of its own before any rename. Its refusals, the swap and the "differs, so nothing is swapped" path are unit-tested. It was not run against the live dev database, because it replaces it by design.
- RPO is the time since the last backup. Continuous backup is the cloud plan's.
