# ADR-0143: Protected details, kept apart and shown only as group figures

- **Status:** Accepted
- **Date:** 2026-12-23
- **Sub-project:** C9 (audit completion), question 95
- **Request:** the product owner, 2026-12-22: finish the audit's open items.
- **Adds to:** [ADR-0009](0009-tenancy-and-data-foundations.md) (tenancy), [ADR-0055](0055-analytics-and-kpis.md) (adverse impact by source and location), [ADR-0145](0145-the-eu-ai-act-file.md) (`hv bias-check` on a file).

## Context

- Whether hiring treats groups alike can't be seen without knowing who belongs to which group. Hirevion collected none of that, so the adverse-impact table could only compare sources and places.
- The same details are the ones a recruiter must never have before them. A field on the candidate would be read, exported, searched and sent to the AI sooner or later.
- What may be asked differs by country. Caste category matters in India. The race and ethnicity groups of the EEO-1 report are those New York City's rules use.
- New York City asks for a yearly bias audit of automated hiring tools by an independent auditor. The rules say what it calculates: selection or scoring rates and impact ratios by sex, by race and ethnicity and by both together, and how many people's category is unknown (6 RCNY §§ 5-300 and 5-301).
- The four-fifths rule is a rule of thumb of the US Uniform Guidelines (29 CFR § 1607.4 D). They say themselves that small numbers can mislead.

## Decision

- **Off until an admin says that legal advice was taken.** The confirmation has a name, a date and a note, needs a recent password, and is asked again when the country changes.
- **A page of its own in the portal.** It isn't part of applying or of an interview. Nothing is chosen in advance, every question can stay empty or be answered "I'd rather not say", and nothing is saved without the consent box. The candidate can change or delete the answers there at any time.
- **Nobody can read a person's answers, except that person.**
  - They are in a schema of their own, `protected_details`, that belongs to a role which can't sign in. The role the services use has no right to read the table. It may call five functions: save, read one's own, forget, read all of them still sealed, and delete the expired ones.
  - The row has no candidate id and no foreign key. The person is a keyed hash (HMAC-SHA-256) under `HV_PROTECTED_DETAILS_KEY`, which the database never holds.
  - The answers are sealed with AES-256-GCM, bound to that hash, and always equally long.
  - No API returns them to anybody else. The audit log says that the figures were read, and never that somebody answered. A recruiter's export of a candidate leaves them out, without a hint. The candidate's own export has them.
- **Only figures about groups, for organisation admins, for the whole organisation and a calendar year.** They can't be narrowed to a job, a team or a recruiter.
- **Small numbers are hidden so that they can't be worked out.** The least group is 10 unless set (5 to 100).
  - A smaller group is hidden, and so is the next one when the total would give the first away.
  - When fewer than 10 of a group went on, or fewer than 10 didn't, the page says "at most" or "at least".
  - The figures move once a month, and only when at least 10 more people answered, applied or went on. Reading them before and after one decision tells nothing.
- **What is calculated:** the selection rate at each step (shortlist, interview, selected), the share scored above the middle, the impact ratio against the highest rate, Fisher's exact test beside it, 95% ranges, and gaps in the average scores with Welch's range. Under 0.8 the page says "look into it". It never says that anything was unfair.
- **The audit file** is a CSV in the shape of 6 RCNY § 5-301: each category with applicants, selection or scoring rate and impact ratio, sex and race together, and the number unknown. A group under 2% of the data is marked, because § 5-301(d) lets an auditor leave it out.
- **Deletion:** by the candidate, by the day they were told (730 days unless set), and with an erasure request. A legal hold doesn't keep them, because they are no evidence about the hiring.

## Consequences

- **The file is not the audit.** An independent auditor has to do that and may want data this file hides. The law of the place decides what an organisation has to publish.
- Few will answer at first, so for months most figures will be hidden. That is the price of the rule.
- **Losing `HV_PROTECTED_DETAILS_KEY` loses the answers.** Nobody can read them again. Changing the key does the same, so there is no rotation yet.
- Whoever has the key and the database could work out the answers of a candidate they know. The key belongs in the secret store of the server and nowhere else.
- Somebody who withdraws leaves the figures at the next monthly step, and the rows are gone at once.
- The answers are what people say of themselves. Nothing is guessed from a name, a photo or a voice, and it never will be.
- **Rejected:** columns on the candidate with a permission (one careless query away); a separate database (another thing to run, for the same promise); differential privacy (small organisations would get noise, and an auditor couldn't check the figures); figures for each job (nearly always about too few people).

## Sources

- [New York City, 6 RCNY §§ 5-300 to 5-304](https://rules.cityofnewyork.us/wp-content/uploads/2023/04/DCWP-NOA-for-Use-of-Automated-Employment-Decisionmaking-Tools-2.pdf) (notice of adoption, April 2023), read 2026-12-23.
- US Uniform Guidelines on Employee Selection Procedures, 29 CFR § 1607.4 D.
