# ADR-0055: Analytics and KPIs counted on read, defined in one catalogue

- **Status:** Accepted
- **Date:** 2026-12-01
- **Sub-project:** A6 (SP-21: analytics and KPIs)
- **Request:** the product owner, 2026-11-26: "implement A6".

## Context

- **What SP-21 must cover:**
  - PRD §73's twelve recruitment analytics;
  - §74's nine-stage candidate funnel;
  - §106's twenty product KPIs;
  - master plan §6.17's bias/adverse-impact view, accessible charts with table equivalents, and CSV export.
- **Exit criteria:**
  - every metric definition is documented and unit-tested against seed data;
  - every chart passes axe.
- **What exists:**
  - the dashboard (D1) already counts PRD §10's figures under seven filters within the reader's scope (`hirevion_core.dashboard`);
  - `/reports/analytics` was a placeholder.
- **Data the database doesn't hold:** desktop crashes go to GlitchTip, and API availability is a property of uptime probes, not of rows.

## Decision

- **One catalogue of definitions** (`hirevion_core.analytics.catalogue`) for the twelve analytics, nine stages and twenty KPIs, each with its unit and the exact words of its definition.
  - The API returns the definitions beside the figures, and the page prints each KPI with its definition.
  - `docs/analytics/metrics.md` is generated from the catalogue. `test_analytics_definitions.py` fails when the two drift apart.
- **Counted on read, within the dashboard's scope and filters** (`hirevion_core.analytics.figures`).
  - Applications and interviews are exactly those the dashboard counts: `dashboard.applications_in` and `interviews_in` are now public.
  - Each figure is a SQL aggregate. Times are medians (`percentile_cont`), so one interview left open over a weekend doesn't move them.
  - **Daily roll-ups:** applications, screened and completed interviews per day over the window. The window is the last 30 days unless dates are set.
  - No roll-up table yet: on read is exact and fast at this scale. A materialised daily table belongs with the cloud-scale work if reads ever get slow.
- **Read limits, as on the dashboard:**
  - Someone who only reviews interviews sees only theirs.
  - Without `candidates.view` the application figures, and without `reports.proctoring.view` the proctoring ones, are withheld: left empty and named in `withheld`, and the page says so.
  - The CSV links show only with `reports.export`.
- **The period:**
  - A range longer than 366 days is refused (`window-too-long`): one daily row per day would make an endless chart.
  - With only an end date, every figure covers the 30 days before it, not just the daily chart.
  - The end is exclusive, so a range to midnight doesn't end on an empty day.
- **Funnel stages are "reached":**
  - shortlisted means shortlisted at some point, or further on (an interview, a selection);
  - recruiter review and decided count finished interviews now with the hiring team;
  - stages are mostly reached in order, but a candidate sent straight to an interview skips screening. A later stage can then hold more than the one before, and the page shows no share for it.
  - The shortlist rate counts screened applications only, so it never passes 100%.
- **KPIs the database can't measure** (API availability, desktop crash rate) have no number. They carry `measured_in` (`health-dashboards`, `crash-reporting`), and the page says where they are measured rather than showing a made-up value.
- **Screening quality** is how often recruiters' shortlist and reject actions agree with the AI's ranking. It is the share that weren't overrides, as `application_history.override` already records them (SP-05), shown with the override rate and the shortlisted candidates' mean interview score.
- **Recruiter time saved** is resumes screened × a baseline of minutes per resume. The baseline is 6 by default, and the request's `baselineMinutes` (1–60) changes it until administration (D5) stores an organisation default.
- **Adverse impact:**
  - **Rule:** the four-fifths rule on selection rates (reached the shortlist ÷ screened) per group. A ratio under 0.8 is flagged for a person to look into.
  - **Small groups:** groups under 5 screened are shown but not compared.
  - **Groups:** Hirevion collects no protected characteristics, so the groups are the application's source and the candidate's stated location.
- **API:**
  - `GET /api/v1/analytics` takes `reports.analytics.view` and the dashboard's filters.
  - `GET /api/v1/analytics/export?table=…` returns CSV and also needs `reports.export`, checked inside the route because route guards accept any one permission.
  - Every export is audited as `analytics.exported` (PRD §97 "report exported").
  - Cells a spreadsheet would run as a formula are prefixed with an apostrophe.
- **The page:**
  - The dashboard's filters, headline tiles, the funnel and the §73 cards as labelled bars whose words and numbers are the chart.
  - The daily chart has a summary label and a "Show as a table" table.
  - Tables are captioned, and each card has a CSV link.
  - The dev gallery shows the page with synthetic figures, so the end-to-end axe run (`e2e/pages.spec.ts`, `/dev/ui`) checks every chart in both themes. Checked here with axe on WCAG 2.2 AA tags: no violations, after fixing a definition list axe flagged.

## Consequences

- **Done:** every number on the analytics page has a definition the recruiter can read and the tests check against a hand-worked seed (`test_analytics_api.py`: funnel, rates, skills, coding, KPIs, adverse impact, filters, export, audit, formula cells).
- **Open:**
  - The baseline minutes and an organisation's own KPI targets belong in administration (D5).
  - API availability and the desktop crash rate come from the SP-23 dashboards and GlitchTip.
  - Interview events and the candidate's desktop steps cover system check, consent, start and finish. The phone and close-apps steps aren't recorded server-side, so drop-off between them isn't counted yet.
