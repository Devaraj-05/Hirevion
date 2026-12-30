# ADR-0144: Past candidates for a new job

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 102
- **Request:** the product owner, 2026-12-22: finish the audit's open items.
- **Adds to:** [ADR-0128](0128-consent-per-purpose.md) (consent for each purpose), [ADR-0134](0134-vectors-and-their-models.md) (vectors and their models), [ADR-0121](0121-emails-to-candidates-and-what-became-of-them.md) (emails to candidates).

## Context

- An organisation already has the resumes of people it met before. A recruiter could find one by name, but nothing compared them with a new job.
- Somebody who applied for one job didn't agree to be looked at for all later ones. India's DPDP Act and the GDPR both ask for a purpose.

## Decision

- **A consent purpose of its own, `future_jobs`.** The candidate gives it on its own, in the portal or on the careers page, and never as a condition of applying. The words name the company, what is kept and the day it ends. It is taken back in one step.
- **One place says who may be found** (`future_jobs.eligible`): agreed, not taken back, before the day they were told, and within the organisation's retention for this purpose (365 days unless set). A shorter retention counts at once, also for people who agreed earlier. Nobody else is shown, and the page says nothing about how many others there are.
- **The search covers the whole organisation,** because that is what they agreed to. A recruiter still sees only those earlier applications that their own role lets them see.
- **How they are found:** the database takes those with most of the job's skills, then the closest by the stored vectors of the job's own model. The best of them are compared with the job by the screening's own rules: evidence, must-haves, weights and thresholds. So a score means the same as in the ranking.
- **No AI is called for it.** What only the AI reads (whether a responsibility is shown) is left out, and the page says so. Somebody added to the job is screened in full, like anybody else.
- **An old decision counts for nothing.** It is shown as a fact, with the job and the date, and isn't part of the score or of the order.
- **Nobody is written to by themselves.** The recruiter reads the email and sends it.
  - "Invite to apply" asks. The candidate says yes or no in the portal, and only a yes makes an application.
  - "Add to this job" writes to them in the same step and adds them. It is refused when they can't get the email, so nobody is added without being told.
  - The application's source is `past_candidates`. Somebody who said no isn't asked about that job again.
- **Each search is in the audit log,** with the job and how many were shown.

## Consequences

- The list is empty until people have agreed. Nobody who applied before today was asked, so nobody is assumed to have agreed.
- Someone whose resume was never read, or was read by an old version without evidence, isn't in the list.
- Measured on 2026-12-30 with 50,000 people who agreed: 1.9 to 4.0 seconds for one search, on a development PC busy with other tests, where none of the resumes had its skills kept from before. It was 12 to 17 seconds. The skills are now counted in one step, the stored vectors aren't read, and the taxonomy is asked once for all people instead of once for each (`resume_intelligences`).
- Taking somebody into a job copies the entry of their resume, not the file. An erasure deletes both entries and the file.
- **Rejected:** asking everybody by email whether they agree (that is contact nobody asked for); an AI that writes and sends the invitations; a lower score for those rejected before.
