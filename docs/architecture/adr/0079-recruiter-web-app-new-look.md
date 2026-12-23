# ADR-0079: The recruiter web app's new look, and the pages it no longer has

- **Status:** Accepted (C8-22); supersedes the C8-13 look of the recruiter web app. ADR-0126 brings the settings, candidate requests and analytics pages back.
- **Date:** 2026-12-05
- **Sub-project:** C8-22 (the owner's request of 2026-12-05; the first of C8-22 to C8-28)
- **Request:** the product owner: "Redesign the Ui and funcationalities of the Admin and Recruiter side … implement all this with professional ui/ux and apple design. the current ui design is very basic i dont require that. only implement whatever i mentioned above and remove the all existing UI which is not required."
- **The owner's choices:**
  - old pages: "Delete the code" (the server stays);
  - a recruiter sees only their own jobs (C8-23);
  - interview settings go in the Schedule dialog (C8-25).
- **Design:** `docs/superpowers/specs/2026-12-05-c8-22-web-redesign-design.md`.

## Context

The owner wants the recruiter web app rebuilt around one workflow:
1. upload a job;
2. upload resumes into it;
3. rank some of them;
4. schedule interviews;
5. decide;
6. evaluate.

The admin also gets a Recruiters page. Every other page is to go.

C8-13 restyled the existing pages, but the app still carried two dozen pages the owner does not want, including the dashboard, Candidates, Candidate 360, data requests, the question library, reports, notifications and eleven administration pages. It also kept a command menu with `g` shortcuts and a collapsible sidebar.

## Decision

1. **One visual world for the web app** (`recruitment-platform/src/app/globals.css`). It overrides the shared tokens, so the desktop, portal and Third-Eye apps are unchanged.
   - **Ground and surfaces:** a cool grey ground (`#f5f5f7`, dark `#111113`), white grouped cards (radius 14 px) with hairline borders, and a solid sidebar (`#ececf0`).
   - **Accent:** one blue.
     - Light mode uses `#0066cc`, Apple's link blue. The brighter `#0071e3` gives only 4.32:1 for link text on the grey ground, below AA.
     - Dark mode uses `#3d9bff` with dark text on it. White on `#0a84ff` fails AA.
   - **Status colours:** green, orange, red and indigo appear only for statuses, always with words.
   - **Type:** the system font stack (SF on a Mac, Segoe UI Variable on Windows), so the Inter web font is dropped. Large titles are semibold with negative tracking, and every number uses tabular figures.
   - **Tabs:** segmented controls.
2. **A Mac-style shell** (`src/shell/`).
   - **The sidebar** has the organisation's mark, the pages, and the account button at the foot. Each page shows an accent icon and a soft selection.
   - **The account menu** opens upwards and holds the theme, the language, Account and Sign out.
   - **On a phone:** a translucent header with a sheet holding the same sidebar.
   - **Gone:** the collapse button and its cookie, the command menu, the `g` shortcuts and the notification bell.
3. **The pages that remain.**
   - **The navigation:** Jobs, Interviews, Users (the admin only) and Platform (the platform operator only).
   - **Also kept:** Account, Forbidden, the auth pages and the candidate portal.
   - **Kept until their parts replace them:**
     - the job page until C8-24;
     - interview templates until C8-25;
     - the interviews list and page until C8-26;
     - the review workspace until C8-27;
     - Users until C8-28 (it becomes Recruiters).
4. **Deleted from the web app:**
   - **Pages:** the dashboard; Candidates (the list, Candidate 360, data requests); the question library; reports (all of them, analytics and the pending queue included); notifications; and every administration page except Users.
   - **With them went:**
     - their modules and unit tests;
     - their `messages/*.json` keys (both locales);
     - their manifest entries, and so their e2e rows;
     - the links into them (the report links in the review workspace, the candidate links in the job's tables).
5. **Signing in lands on Jobs** (`HOME_PATH = "/jobs"`, and `/` redirects there). A role without Jobs (an interviewer, or a custom role) asking for `/jobs` itself is sent to the first page it may open.
   - **A job's own page is refused like any other** (403), not redirected. Routes match by prefix, so the redirect is decided on the exact landing path.

## Consequences

- **The server keeps every API** behind the deleted pages: Candidate 360, data requests (DPDP), the question library, reports and exports, analytics, notifications, the administration settings and the platform's ATS integrations.
  - Nothing was removed from the backend, the OpenAPI client or the database.
  - Any of these pages can come back later on the same API.
- **The admin can no longer change those settings from the web app:** retention, roles, branding, API keys, integrations, the proctoring policy and the organisation's structure. The server's defaults and stored values apply.
  - The PRD requirements for those screens are covered by their APIs only. Traceability keeps the server tests.
- **The e2e suite covers fewer pages** (the routes and pages specs follow the manifest). The landing redirect has its own row in the routes spec.
- **The look is set once in `globals.css`.** The later parts (C8-24 to C8-28) build on these tokens, and `DESIGN.md` is written from the finished app at the end of C8-28.
