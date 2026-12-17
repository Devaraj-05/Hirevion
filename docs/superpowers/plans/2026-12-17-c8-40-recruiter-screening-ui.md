# C8-40: the recruiter screening UI

The sixth of seven parts of the screening redesign. The master plan is `C:\Users\devar\.claude\plans\review-the-complete-prd-async-pnueli.md`, and the ADR is ADR-0098.

**Goal:** the recruiter reads the v2 screening (C8-37 to C8-39) and acts on it. That means:

- the Ranking tab in buckets, with categories, filters and sorts;
- an evaluation sheet that explains each score from its evidence;
- the job's matching criteria and scoring settings on the Job Description tab.

These use the existing APIs only. The design system and both locales are kept.

## Steps (TDD: each test written failing first)

1. **Clients:**
   - **`src/screening/api.ts`:**
     - types for eligibility, buckets, categories, sorts, actions, configuration and notes;
     - `listScreeningResults` with bucket, category, suggested and sort;
     - `verifyRequirement`, `clearRequirement`, `actOnApplications`, `listCandidateNotes`, `addCandidateNote`, `getScreeningConfig`, `saveScreeningConfig` and `resetScreeningConfig`.
   - **`src/jobs/api.ts`:** `getCriteria` and `saveCriteria`.
   - **`src/screening/keys.ts`:** the query keys.
2. **Copy:** `screening.ranking`, `screening.sheet`, `jobs.criteria` and `jobs.scoring` in en-IN and en-US, with US spelling in en-US.
3. **Ranking tab (`ranking-tab.test.tsx`, 8 tests):**
   - six figures, and the match categories;
   - the bucket control with counts;
   - the sort menu and the suggested switch, read from and written to the URL (`bucket`, `order`, `suggested`, `candidate`);
   - v2 rows (category, eligibility, years, skills shown, gaps, Suggested);
   - the empty filtered list;
   - opening the candidate the URL names.
4. **Evaluation sheet (`evaluation-sheet.test.tsx`, 9 tests):**
   - **What it shows:** sections A to G as regions; how the score is made, as points of the points available; skills with evidence; experience; the AI's judgements with flags.
   - **Verify:** a requirement is verified with a reason, and a verification can be undone.
   - **Decide:** shortlist, or reject with a reason.
   - **Notes:** a note is added.
   - **Read only:** no actions for a reader who may only look.
   - **Unread:** the unread-resume message.
5. **Criteria and scoring panels (`criteria-panel.test.tsx`, 5 tests):**
   - **The views.**
   - **The criteria sheet:** gates, weights, policies, a new requirement, and one save.
   - **The scoring sheet:** weights that must total 100, and the reset to the organisation's default.
   - **Read only:** no editing without `jobs.create`.

   Both panels are added to the Job Description tab, which shows them (`description-tab.test.tsx`).
6. **Rendered check:**
   - **How:** the job page against synthetic fixtures, with a local session stand-in for the server-side check.
   - **Views:** the Ranking tab, the sheet, the Description tab and both edit sheets, in light and dark, and at 390 px.
   - **Accessibility:** axe, WCAG 2.2 AA.
   - **Fixed after looking:**
     - six figures in one row, or 3 + 3;
     - "yr" or "yrs" by number;
     - skills shown on two lines;
     - no repeated "Projects" label;
     - only the verification choice that changes something;
     - the scoring sheet's fields top-aligned.
7. **Docs:** ADR-0098, the runbook note, STATUS, and PENDING item 40.

## Verification

- `pnpm exec vitest run src/screening/ src/jobs/ src/ui/ src/i18n/locales.test.ts src/interviews/interviews-page.test.tsx src/recruiters/`: 106 passed.
- `pnpm typecheck` and `biome check` on the changed files: clean.
- The rendered check: no console errors, and no axe violations.
