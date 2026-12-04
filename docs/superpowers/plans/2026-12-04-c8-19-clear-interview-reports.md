# C8-19 Clear interview reports: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The interview page opens with a one-glance summary (the AI score and its band, the integrity level), then five tabs: Overview, Questions & answers, Integrity, Transcript and Details, replacing one 12,600 px scroll. The AI's scores show at once, the integrity pictures can be filtered and enlarged, and the report page opens with the same summary.

**Architecture:**
- **Pure logic:** `interviews/report-model.ts` holds `scoreBand`, `integrityLevel`, `criteriaAverages`, `topEvents` and `pictureMatches`.
- **New components:** `InterviewSummary` (the header strip) and `Scorecard` (the Overview tab).
- **Changed:**
  - `InterviewAnalyticsPanel` gains `part: "performance" | "integrity"`;
  - `useEvaluationGate` reveals at once;
  - `EvidencePictures` gains a filter and an enlarging dialog.
- **The page:** the cards are put into `Tabs` (from `@hirevion/ui`).
- **Data:** existing endpoints only: interview, analytics, evaluation and evidence.

**Spec:** `docs/superpowers/specs/2026-12-04-c8-18-evidence-and-reports-design.md`, Part 2.

## Global Constraints

- **The score band, an "AI score band", never a hiring decision** (hiring recommendations stay the Hiring Manager's, PRD §6):
  - ≥ 8 → `strong`
  - ≥ 6 → `good`
  - ≥ 4 → `mixed`
  - otherwise `weak`
  - none → `null`
- **The integrity level** (dismissed events are already left out of the counts):
  - any CRITICAL → `serious`
  - otherwise any WARNING → `concerns`
  - otherwise `clean`
  - no integrity data → `null`
- **Pictures:** load when the Integrity tab is opened (Radix mounts a tab's content on first view). They stay the audited look of ADR-0048.
- **Look and accessibility:** WCAG 2.2 AA (status in words as well as colour, labelled tab panels), light and dark, no new dependencies.
- **Strings:** every string goes in `messages/en-US.json` and `en-IN.json`.
- **Commits:** as Devaraj-05, no attribution, never `--no-verify`.

## Tasks

1. **Model (`report-model.ts` + `report-model.test.ts`):**
   - the bands and levels above;
   - `criteriaAverages(questions)`: the average of each `DIMENSIONS` criterion over the questions that have it, in `DIMENSIONS` order, omitting criteria with no score;
   - `topEvents(events, 3)`: CRITICAL before WARNING, then the earliest; INFO and `PROCESS_INVENTORY` left out;
   - `pictureMatches(event, filter)`: the kind filter (`all` or an event name) and the severity filter (`all`, `CRITICAL` or `WARNING`).
2. **Gate:**
   - `useEvaluationGate().revealed` is true once the evaluation has loaded (owner, 2026-12-04);
   - the analytics test's "hidden" case changes to "shown at once";
   - the banner and "Show the scores without scoring" go.
3. **Page structure:**
   - `InterviewSummary` above the tabs: the status, the date and length, the AI overall score with its band, the integrity level with its dot, "Open the review workspace" and "Report and PDF";
   - `Tabs`:
     - **Overview:** `Scorecard`;
     - **Questions & answers:** `InterviewAnalyticsPanel part="performance"` and `EvaluationCard`;
     - **Integrity:** `InterviewAnalyticsPanel part="integrity"` and `MonitoringPanel`;
     - **Transcript:** `TranscriptCard`;
     - **Details:** the overview, policy, reviewers, emails, accommodations, prepared questions and history cards.
   - Before an evaluation exists (scheduled, invited, live), the tabs show what exists (Details first) and Overview says the evaluation isn't ready.
4. **`Scorecard`:**
   - KPI tiles: overall, communication, length, questions answered, typical wait;
   - "Score per skill" bars (the number beside each bar);
   - "Score per criterion" bars from `criteriaAverages`;
   - "Strengths" and "Concerns" lists (the evaluation's `strengths` and `knowledge_gaps`), five each;
   - "Integrity at a glance": the counts by severity and `topEvents` with their times, and "See the pictures" switches to the Integrity tab.
5. **Pictures:**
   - in `EvidencePictures`, a kind select (the event names present) and a severity select;
   - a click opens a `Dialog` with the full picture, its event, source and time, and Previous / Next;
   - "Open in a new tab" stays.
6. **The report page:** `/reports/interview/[id]` renders `InterviewSummary` and `Scorecard` above its sections.
7. **Records:**
   - before and after screenshots, light and dark;
   - ADR-0076;
   - STATUS, PENDING item 19;
   - the web suite, tsc and biome;
   - commit, push, fast-forward main.
