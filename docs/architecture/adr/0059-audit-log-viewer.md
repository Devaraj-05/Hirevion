# ADR-0059: The audit-log viewer

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** D5-4a (SP-22: administration and governance)
- **Request:** the product owner, 2026-11-26: "implement D5".

## Context

- **What master plan §6.18 asks for:** the audit-log viewer for the organisation and, for the super admin, the platform's audit.
- **What PRD §97 asks:** the listed actions are audited. Nothing in the product let anyone read the log.
- **What exists:**
  - Each organisation has its own hash-chained log in `audit_logs` (SP-01). Each entry's hash covers the previous one.
  - The table is append-only: a trigger refuses updates and deletes, and the app role may only select and insert.
  - `AuditService.verify_chain` recomputes a chain from its first entry.
  - Platform actions on an organisation are recorded in both chains, with `{"via": "platform"}` in the organisation's.

## Decision

- **Administration → Audit logs** (`/audit-logs`, `admin.audit.view`):
  - **The list:** the organisation's own chain (row-level security), newest first, 50 entries per page, keyset-paged on `seq`.
  - **Filters:** action (exact, or a prefix ending in "."), actor, resource type and id, and days. The days are the reader's: the end day is included.
  - **Who acted:** users are shown by name. A platform action shows as "Platform", because the organisation's tenant can't see the platform's users. Candidates and the system are shown as such.
  - **Each entry's details** open on demand.
  - **Reading isn't audited:** it would flood the log it reads.
- **The chain check** (`/audit-logs/verify`): recomputes every entry from the first and reports either "intact, N checked" or the first entry that doesn't match. After that entry, nothing in the chain can be trusted.
- **Export** (`/audit-logs/export`):
  - **What it takes:** a window of at most a year (both ends required), oldest first, at most 50,000 entries. A larger result is refused rather than cut short.
  - **Safety:** cells are defused against spreadsheet formulas. The helper is now shared with the analytics export (`hirevion_api.csv_export`).
  - **In the browser:** the page checks the window first (start before end, a year at most), then fetches the file. A refusal (over 50,000 entries) is shown as a message and never saved as the CSV.
  - **Audit:** `audit.exported`, with the filters and the count.
- **Platform → Audit** (`/platform/audit-logs`, `platform.audit.view`):
  - **Whose log:** the platform's own by default, or any organisation's (`?organization=`). An unknown organisation is a 404.
  - **Reading** another organisation's log is recorded in the platform's chain: every page as `platform.audit_viewed` (first or next, with the filters and the count), every chain check as `platform.audit_verified`. A page fetched with any cursor is recorded the same way, so there is no unrecorded read.
  - **The picker** searches organisations on the server, so every one can be reached.
  - **Exporting** another organisation's log is recorded in both chains (`audit.exported` with `via: platform`, and `platform.audit_exported`), so the organisation sees that the platform took a copy.
- **No new tables or grants.** Reading uses the existing `(organization_id, seq)` index.

## Consequences

- Administrators can answer "who changed this, and when" and show an auditor that the log hasn't been altered.
- **The chain check reads the whole chain.** That's fine at this scale. A very long chain would need checkpoints: signed hashes at intervals, so later checks start from the last checkpoint.
- **An export is built in memory** (at most 50,000 entries). Streaming it would need the transaction held open while the response is sent; that's worth doing if exports grow.
- **The action filter is free text**, not a catalogue of every action. A catalogue would need every action named in one place; the audit-coverage test planned for SP-23 is where that list belongs.
