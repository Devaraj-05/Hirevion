# ADR-0085: The admin's Recruiters page, one recruiter's page, and the end of `/admin/users`

- **Status:** Accepted (C8-28)
- **Date:** 2026-12-06
- **Sub-project:** C8-28, the last part of the web app redesign (C8-22 to C8-28; ADR-0079 to ADR-0084)
- **Request:** from the product owner on 2026-12-05: an admin-only Recruiters page showing every recruiter with their work, where the admin invites, deactivates and reactivates recruiters. Then `DESIGN.md` from the finished app.
- **Plan:** `docs/superpowers/plans/2026-12-06-c8-28-recruiters.md`.

## Context

- **What the admin had:** `/admin/users` (SP-02b) listed every user of the organisation with their roles, teams and scope, and edited them. It showed nothing of what anyone had done.
- **Where the admin saw a recruiter's work:** only the Jobs page's Recruiter column and filter (C8-24), one job at a time.
- **Recruiters see only their own jobs** (C8-23, the `own` access scope). A user invited with the Recruiter role and no explicit scope gets `own`.
- **The `/users` routes** (invite, disable, enable, resend the invitation) already sit behind step-up (a fresh password) and are audited.

## Decision

### Server

Two read-only routes need `admin.users.manage`, which only the organisation's admin holds:
- **`GET /api/v1/recruiters`**
  - **Rows:** every user holding the `recruiter` system role, ordered by name, with cursor pages.
  - **Filters:** `status` (active, invited, disabled) and `q` (name or email).
  - **Totals:** each page carries `totals`, covering every recruiter whatever the filters: the count by status and all their figures added up.
- **`GET /api/v1/recruiters/{user_id}`:** one recruiter. Anyone without the role is a 404, `recruiter-not-found`.

**A recruiter's figures** count the work on the jobs they own (`jobs.recruiter_id`): jobs, open jobs, resumes, ranked applications, interviews not cancelled, interviews held, selected and rejected. Core `access/recruiters.py` computes them in four grouped queries for the whole page (jobs, documents, applications, interviews), never one per row.

**Last active** is the latest `last_seen_at` of their web sessions; "never" when they have none.

**Invite, deactivate, reactivate and resend** reuse the `/users` routes unchanged, with step-up and audit. The invite sends the Recruiter role and the admin's language. The new user gets the `own` scope (C8-23).

### Web

- **`/recruiters`:** in the sidebar for `admin.users.manage`, in place of `/admin/users`. It shows:
  - **Figures:** recruiters, open jobs, resumes, interviews held and selected, for every recruiter.
  - **Toolbar:** search and status, kept in the URL.
  - **Table:** a grouped table with:
    - each recruiter (name and email, linking to their page), status in words, and jobs ("2 open of 5");
    - resumes and ranked (shown from 1280 px), interviews ("9 held of 24"), selected and rejected, and last active;
    - a row menu offering only what fits the status: resend the invitation, deactivate, or reactivate.
  - **Deactivate** asks first, since it signs them out everywhere. The other actions act at once.
- **Invite recruiter:** the header action opens a sheet (`?invite=1`) asking for a name and a work email. The role is always Recruiter. A refusal about a field (an address in use) appears under that field.
- **`/recruiters/[id]`** shows:
  - a back link, then the name, email, status and last active;
  - the same actions as buttons;
  - the pipeline strip summed over their jobs ("Where their jobs stand");
  - their jobs: the Jobs table fixed to them, without the Recruiter filter, each job opening its page.
- **`useCursorPage`** also returns the current page, so the list's totals can be read.

### Removed

- **`/admin/users`:** the page, its manifest entry, `UsersBody`, its section-index hint, and the `admin.users` messages (except the four the platform's organisations sheet still uses).
- **`src/admin/users/*`:** the users table, the user sheet and the invite dialog, with their test.
- **Admin modules nothing uses any more:**
  - `admin/fields.tsx` and `admin/role-name.ts`;
  - in `admin/api.ts`, the calls for the organisation profile, departments, teams, user listing and editing, role editing and the permission catalogue;
  - in `admin/queries.ts`, the query hooks and keys left without a caller.

  The platform console keeps `admin/ai`, `admin/proctoring`, `admin/audit`, `admin/api` (invite, disable, enable, resend, roles, organisations, candidate access) and `admin/queries`.
- **The end-to-end admin suite** (`e2e/auth/admin.spec.ts`, run only against the real API):
  - its invite and disable tests now go through `/recruiters`;
  - the custom-role and organisation-profile tests are removed, since their pages went in C8-22;
  - `acceptInvitation` now expects to land on Jobs (C8-22).

### `DESIGN.md`

`recruitment-platform/DESIGN.md` records the finished app's design system, derived from what shipped:
- the tokens in `globals.css`;
- the shared components as the app uses them;
- the `src/ui` building blocks and the page patterns.

It has the YAML token frontmatter and the eight canonical sections.

## Deviations from the plan

- **The routes are `/api/v1/recruiters`**, not `/api/v1/admin/recruiters` as the redesign plan wrote. They sit beside `/users` and `/roles`, the other admin-only routes, and no API route has an `/admin` prefix.
- **The figures take four grouped queries, not one.** One query joining jobs, documents, applications and interviews would multiply rows; four grouped queries over the same page of recruiters keep each count exact and the cost flat.
- **"Last active" is the latest session activity, not the last sign-in.** A session's `last_seen_at` moves while they work; the sign-in time alone would show someone who never signs out as inactive.

## Consequences

- **Only recruiters can be managed from the web app.**
  - **What's gone:** the admin can no longer, from the web app:
    - invite users with other roles (hiring managers, interviewers, another admin);
    - change anyone's roles, teams or scope;
    - cancel an invitation.
  - **What stays:** the `/users` and `/roles` APIs, so these changes can still be made through the API.
  - This follows the owner's choice to keep only the pages they listed (ADR-0079).
- **The admin sees recruiters only.** Hiring managers' jobs and the admin's own jobs are left out of the figures, as they belong to no recruiter.
- **Read-only, no new tables.** The new routes change nothing, so they write no audit entries and need no new RLS policy. The changes they lead to go through the audited `/users` routes.
- **The last part of the redesign (C8-22 to C8-28) has landed.** Its end-of-build gate (the full `ci-local.sh`, then the owner's own run) is next.
