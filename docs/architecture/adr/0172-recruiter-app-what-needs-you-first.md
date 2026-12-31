# ADR-0172: The recruiter app says what needs you, and keeps your place

- **Status:** Accepted
- **Date:** 2026-12-31
- **Sub-project:** C9-12, the four recruiter-app fixes left from the UI/UX review of 2026-12-18 (W7 to W10)
- **Request:** the product owner, 2026-12-30: "yes, build the four recruiter app fixes"; 2026-12-31: "yes, move the scheduled interviews to the new recruiter too" (when a single job changes hands), then "yes, add the recruiter field to the job edit form", then "make the server accept recruiter changes from admins only".

## Context

The review named four faults that C8-44 (ADR-0105) left open:

- **W7:** the Proctoring tab opened on dozens of background processes. The events came last and their pictures were in a section of their own, on white.
- **W8:** there were no shortcuts for work done hundreds of times, and a list forgot its page as soon as somebody opened a row and came back.
- **W9:** the pipeline strip coloured every stage up to the furthest one reached, so a job with no resumes and two interviews looked as if it had resumes. It couldn't be clicked and didn't say what to do.
- **W10:** the admin's Recruiters page was in name order. It didn't say who had decisions waiting, and deactivating somebody left their jobs with a person who can't sign in.

## Decision

### The pipeline strip (W9)

- A stage is coloured only when somebody is in it. The stage "Scheduled" is called "Interviews", since it counts all of them.
- On a job's page each stage opens the tab its count comes from.
- Under the strip stands one next step, the work furthest along first: decide, then schedule, then rank, then upload. A closed job only has decisions left. A step the reader may not take is never offered, and when a count can't be loaded nothing is said.

### Lists keep their page (W8)

- The page and the page size are in the address (`page`, `size`), so going back, reloading and sharing a link return to the same rows. Changing a filter or the order starts at page one.
- **The cursor is not in the address.** An API cursor holds the last row's sort values (ADR-0010), and those can be a person's name. Opening page five directly reads the pages before it to find the cursor.
- In the search over all candidates the page stays after the `#` with the words, which never reach a server log.

### Shortcuts (W8)

- `J` and `K` move through rows and candidates, `X` ticks, `S` and `R` open the question for shortlisting or selecting and for rejecting, `?` lists them all, and `Ctrl K` also finds jobs and interviews.
- **A key presses a button that is on the screen** and names that key (`aria-keyshortcuts`). It can do nothing that button can't, and every decision still asks first.
- Single-key shortcuts can be switched off in the `?` list, as WCAG 2.1.4 asks: speech input types letters. They do nothing while a field has the focus.

### The Recruiters page (W10)

- The page's own order is active recruiters first, most decisions waiting first; then everybody else, also by decisions waiting, so what a deactivated recruiter left behind comes before an unused invitation. Three headings sort another way (name, awaiting decision, last active), each in its one useful direction. Choosing a heading again returns to the page's order.
- `awaiting_decision` counts the same interviews that the Interviews page lists under "Awaiting decision". It is tinted while it is above zero.
- **All of a recruiter's jobs can be given to one other person** (`POST /api/v1/recruiters/{id}/reassign-jobs`), from the row's menu, from the recruiter's page, or while deactivating them. It covers every job, closed ones too, since their candidates and records still need somebody. The interviews on those jobs, and the candidates that named the old recruiter, go along: an interview keeps a copy of its recruiter, who is told about it and can open it.
- The new owner must be active and allowed to manage jobs. The person asking needs `admin.users.manage` and `jobs.create`.
- **When only one job gets a new recruiter** (the Recruiter field under Edit details, or `PATCH /api/v1/jobs/{id}`), its interviews go along by the same rule: every interview on it that names the old recruiter, held ones included, as the job's figures move too. Interviews given to somebody else stay with them, and so do candidates assigned to the old recruiter by name, because that recruiter is still here. A job left without a recruiter keeps its interviews as they are.
- The Recruiter field is the admin's (`admin.users.manage`), since only they may read the list of recruiters. It offers the admin and the active recruiters, each with their open jobs, and can't leave a job without one. The server holds the same rule (owner, 2026-12-31): a change of a job's recruiter by anybody without that permission is refused as a whole (403 `recruiter-admin-only`), whether to somebody else, to nobody, or by creating a job in another person's name. Whoever creates a job is its recruiter, and a form that sends the recruiter back unchanged is accepted.
- Each job writes a version and an audit entry (`job.updated`, with `reassigned_from`), and the recruiter gets one entry (`recruiter.jobs_reassigned`).
- When both are asked for, the deactivation goes first, so a cancelled password check changes nothing. If the jobs then can't be moved, the page says so and they can be reassigned afterwards.

### The Proctoring tab (W7)

- The order is: the events, then the apps, then the check of our own app.
- Events are grouped by kind, the worst first. Each shows its pictures inside it, on the dark stage: the screen, the main camera and the side camera, with "Not captured" for a source that sent nothing. An event without any picture is one line.
- An app's repeated alerts within a minute share a row and one review, which is saved for each of them. Alerts that were judged differently stay apart.
- Pictures that no listed event explains come last, under "Other pictures".
- Blocked apps come first in their list. The background apps are one line ("35 background apps, none blocked") until somebody opens it; it is open from the start when one of them is blocked.
- **The page never reads as clean when it doesn't know.** Events that couldn't be loaded, or only in part, say so and offer to try again; before, a failure showed "No proctoring events were recorded." For an interview in a browser the events section says at once that some things couldn't be checked (ADR-0164).

## Consequences

- Opening a far page of a long list from a link costs one request for each page before it.
- All events are read before the first is shown, because a kind on the last page may be the worst. That is a few requests for a very long interview.
- Reassigning writes a version for each job, so a recruiter with hundreds of jobs takes a few seconds. It is one transaction: all of them or none.
- The endpoint moves all jobs or none. A single job changes hands under Edit details on its own page.

## Alternatives

- **The cursor in the address.** One request instead of several, but it would put names in the history and in server logs.
- **Shortcuts that act at once.** Faster, but a stray key would reject somebody.
- **Moving the jobs by themselves on deactivation.** Somebody has to choose who can take the work, and a person on leave may come back to it.
- **A tab for events and one for footage.** The reviewer needs both to judge one moment.
