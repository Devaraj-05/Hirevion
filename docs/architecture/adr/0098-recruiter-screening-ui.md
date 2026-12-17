# ADR-0098: The recruiter screening UI

- **Status:** Accepted (C8-40)
- **Date:** 2026-12-17
- **Part of:** the screening redesign (owner request of 2026-12-10), part 6 of 7, after [ADR-0097](0097-scoring-ranking-shortlist.md).
- **Supersedes:** the Ranking tab's evidence sheet (C8-25, C8-33). Its v1 factor view stays for results scored before C8-39.
- **Plan:** `docs/superpowers/plans/2026-12-17-c8-40-recruiter-screening-ui.md`.

## Context

C8-35 to C8-39 give each job its matching criteria and scoring settings, and each application its eligibility, a matching record with checked evidence, and a v2 score ranked in buckets. The Ranking tab still showed v1 factors and a single list, and the criteria and scoring had no screen.

The owner asked for an evidence-first recruiter view in the existing design system (DESIGN.md: grouped-inset lists, segmented controls, sheets from the right, status colour always with words, view state in the URL, both locales). The decision stays the recruiter's.

## Decision

### Ranking tab (`src/screening/ranking-tab.tsx`)

- **Figures:** resumes, ranked, eligible, needs review, not eligible and shortlisted. Six in one row, or two rows of three on a narrow screen (`src/ui/figures.tsx`). Under them, the match categories with their counts.
- **The chooser to rank (C8-33)** stays as it was.
- **The ranked list:**
  - A segmented control: All, Eligible, Needs review, Not eligible, each with its count. They are buttons with `aria-pressed` in a fieldset.
  - A "Suggested shortlist only" switch.
  - A "Sort by" menu with these orders:
    - best match (the ranking);
    - score;
    - must-have skills;
    - relevant experience;
    - responsibilities;
    - must-haves shown.
  - **The view lives in the URL:** `bucket`, `order`, `suggested=1` and `candidate`. A change replaces the history entry, and a link opens the same view.
  - **Rows show:**
    - rank;
    - name and headline, with Suggested and flag badges;
    - the score with its category;
    - eligibility;
    - relevant and total years;
    - must-haves shown and gaps;
    - the interview.

    A v1 row keeps its "x of y" skills and knock-out flag until the job is ranked again.
  - **An empty filtered list** says nobody falls in it. It doesn't say nothing is ranked.
- **Status colours always come with words:**
  - categories: strong success, good accent, partial and limited neutral, review info;
  - eligibility: met success, review warning, not eligible danger.

### Evaluation sheet (`src/screening/evaluation-sheet.tsx`)

The sheet opens from a row or from `?candidate=`, titled "Why {name} ranks #{rank}". For a v2 result, each section is a region named by its heading:

- **A. Overall:**
  - the score, the category and the eligibility;
  - the suggested-shortlist note, and the unread-resume warning;
  - evidence coverage;
  - **"How the score is made":** each category's points out of what it could earn (100 × its weight ÷ the weights that apply), with a bar. A category with nothing to judge says so, and a note says its points went to the others.
- **B. Skills:** each skill shows:
  - its importance and gate, and whether it is shown, partly shown, not shown, or can't tell;
  - where it was used (at work, internship, project, only listed), or what was accepted instead, or the related skill;
  - how long, and when last used;
  - the quotes;
  - "judged from the resume's words" when the AI judged it.
- **C. Experience:**
  - relevant months out of total, in years and months;
  - the last relevant work;
  - seniority against the job's, and what it was judged from.

  Title similarity is a cosine, so it isn't shown as a percentage.
- **D. Projects:** the projects verdict, with its reasoning and quotes.
- **E. Education and requirements:** each requirement and gate skill shows its kind, status, policy, reason and quote, and any verification.
  - A reader with `candidates.manage` marks it met or not met, with a reason. Only the choice that would change something is offered.
  - They can also undo a verification.
  - Either way the job is re-ranked, without AI (the C8-37 API).
- **F. AI evidence:**
  - the responsibility, domain and seniority judgements, each with status, reasoning, quotes and flags (contradiction, unsupported, inferred, not judged, nothing to judge it from);
  - the model, the prompt and the scoring version.
- **G. Decide and notes:**
  - **Decide:** shortlist, mark for review, or reject with a reason, through the existing actions API. A decision against the ranking asks for its reason when the API answers `reason-required`.
  - **Notes:** the candidate's notes, and adding one.
  - **History:** as before.
  - **Schedule interview:** in the footer.

A v1 result shows its factors as before, with no decisions there.

### Job Description tab

- **Matching criteria (`src/jobs/criteria-panel.tsx`):**
  - **The view:**
    - skills, with importance, gate, least evidence, years, weight and alternatives;
    - requirements, with kind, gate and policies;
    - seniority, industry and other titles.
  - **Edit criteria (`jobs.create`)** opens a sheet:
    - **Skills:** each one's importance, gate, weight (1 to 5) and least evidence.
    - **Requirements:** added, edited (kind, statement, gate, if not met, if the resume doesn't say) or removed. A new kind clears the kind-specific rule.
    - **Seniority, industry and titles.**
  - **Save** sends it all (`PUT /jobs/{id}/criteria`), which versions the job.
- **Scoring (`src/jobs/scoring-panel.tsx`):**
  - **The view:** whose settings these are (the job's, the organisation's, the built-in), the weights, thresholds and coverage, the gate-skill policy, and blind screening.
  - **Edit scoring:**
    - weights that must add up to 100, with a live total;
    - thresholds, and coverage as a percentage;
    - the gate-skill policy;
    - the nine credits.
  - **"Use the organisation's default"** is offered when the job has its own settings.
  - **Blind screening** is shown, not edited: it is the organisation's decision.

### Shared

- **Query keys** are in `src/screening/keys.ts`. A change invalidates the application, the list and the summary.
- **Copy** is in both catalogues; en-US uses US spelling (organization, judgment).

## Verification

- **Component tests (vitest):**
  - the evaluation sheet: 9;
  - the criteria and scoring panels: 5;
  - the Ranking tab: 24, 8 of them new;
  - the Description tab, which shows both panels;
  - the locales.
- **Rendered against synthetic fixtures:** light, dark and 390 px wide. axe (WCAG 2.2 AA) found no violations on the Ranking tab, the sheet, the Description tab or either edit sheet.

## Consequences

- A recruiter reads eligibility, how the score is made and the evidence in one place. The decision stays theirs.
- v1 results read as before until the job is ranked again.
- **A gap that was already there:** the job page is 17 px wider than a 390 px phone on every tab, because of the job header and the pipeline strip. It is left for a layout follow-up.
- **C8-41** calibrates thresholds and credits; the screens read whatever the configuration holds.
