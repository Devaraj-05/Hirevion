# ADR-0126: The admin's settings, the candidates' requests and the figures return to the web app

- **Status:** Accepted (C9, audit item Q39); supersedes the parts of ADR-0079 that deleted these pages
- **Date:** 2026-12-23
- **Sub-project:** C9 (completing the product audit of 2026-12-22)
- **Request:** the product audit of 2026-12-22, which the owner asked to have completed: "Do the admin pages exist for branding, retention, integrations, API keys, AI usage, proctoring policy, interview defaults and analytics?" They had been removed on 2026-12-05 (ADR-0079), with their server APIs kept.

## Context

- An organisation's admin could change none of these without calling the API by hand: its name and support address, its logo, who needs two-step sign-in, single sign-on, how long recordings are kept, when a proctoring signal becomes a warning, what the interviewer may answer.
- A candidate's request from the portal (another time, an adjustment, their data) was acknowledged by email and then reached nobody: the page that listed them was gone too.
- ADR-0079 removed the pages for a good reason. Eleven administration pages stood in the sidebar beside the daily work. That reason still holds.

## Decision

1. **One entry in the sidebar, "Settings", for the admin.** Its pages are in four parts: Organisation, Hiring, Data and Connections. The list stands beside every page. In a narrow window it is one menu above the page. A new page needs an entry in the manifest (`src/auth/manifest.ts`) with its part, and nothing else.
2. **Two pages for daily work are entries of their own:** Candidate requests, which opens on what nobody has answered yet, and Analytics. A role sees them only if it holds the permission.
3. **Every page works the same way.** A form knows whether something changed; Save is off until then; leaving with unsaved changes asks first, by a link, the menu or closing the tab. (Going back in the browser's history can't be caught.) Something wrong is said beside the field.
4. **Only what is read is offered.** The organisation's website and country are stored but nothing uses them, so they have no field.
5. **What can't be undone, or is felt by others, asks first and says what will happen:**
   - a shorter retention time lists what will be deleted;
   - removing single sign-on says who is locked out when it is the only way in;
   - replacing or stopping a directory's token, revoking a key, removing a rule, a domain or an integration.
6. **Nobody has to know an id.** A legal hold is placed on a person or an interview found by name, and the list says whom each hold is about.
7. **Secrets go in and never come out.** A provider's secret or an ATS key is never shown again; left empty, the stored one stays. A key or token of ours is shown once.
8. **Changes to sign-in, keys, integrations and holds need a recent confirmation** (ADR-0014), as the API always demanded.

## Consequences

- The dashboard, the question library, the reports section, teams, departments and custom roles stay removed. Reports are on the Evaluation page (ADR-0084).
- `HV_INTEGRATIONS_KEY` was missing from `.env.example`, so no integration could be saved on a new set-up. `hv env-sync` now makes it. Without it the page says what is missing.
- SAML can only be changed by pasting the provider's metadata again: the API doesn't give the certificates back, and pasting it is also how a renewed certificate gets in.
- Transcripts, scores, profiles and resumes have no automatic deletion. The retention page says so. Whether they should is the owner's decision.
