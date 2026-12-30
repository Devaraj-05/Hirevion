# Analytics and KPI definitions

Every figure on the analytics page (`/reports/analytics`, A6 SP-21; PRD §73, §74, §106; master plan §6.17), defined exactly as `hirevion_core.analytics.figures` counts it. The catalogue (`hirevion_core/analytics/catalogue.py`) holds the same text, the API returns it beside each figure, and `test_analytics_definitions.py` keeps this page in step with it.

## Scope, filters and window

- **Scope:** applications are those the dashboard counts (the reader's jobs, including ones they are hiring manager of), interviews those the Interviews page shows the reader.
- **Filters:** the dashboard's seven (date, recruiter, team, job, department, candidate status, interview status). The date filter is when an application arrived or an interview's window opens.
- **Window:** the AI-call and background-job KPIs and the daily roll-ups cover the organisation in the date range, or the last 30 days with no dates set; with only an end date, every figure covers the 30 days before it. A range longer than 366 days is refused (`422 window-too-long`).
- **Read limits, as on the dashboard:** someone who only reviews interviews sees only theirs; without `candidates.view` the application figures, and without `reports.proctoring.view` the proctoring ones, are withheld (empty, and named in `withheld`).
- **Medians, not means:** times are medians, so one interview left open over a weekend doesn't move them.
- **Rates** are shares from 0 to 1; scores are 0 to 10.

## The candidate funnel (PRD §74)

An application "reaches" each stage. Stages are mostly reached in order; a candidate added straight to an interview skips screening, so a later stage can now and then hold more than the one before (the page then shows no share for it).

- `applications`: Every application in scope under the filters.
- `parsed`: Applications whose resume was read (its document is `parsed`).
- `screened`: Applications with a screening result.
- `shortlisted`: Applications that reached the shortlist: shortlisted at some point, or further on (an interview, a decision to select).
- `interview_invited`: Applications with an interview that was sent to the candidate.
- `interview_started`: Applications with an interview the candidate started.
- `interview_completed`: Applications with a finished interview.
- `recruiter_review`: Applications with a finished interview now with the hiring team: waiting for a decision, under additional review, or decided.
- `decided`: Applications with a finished interview that were selected, rejected or held.

## Recruitment analytics (PRD §73)

- `applications_per_job` (count): Applications per job in scope, most first (the twenty busiest jobs).
- `screening_conversion` (rate): Screened applications over all applications.
- `shortlist_rate` (rate): Screened applications that reached the shortlist over screened applications.
- `interview_completion` (rate): Finished interviews over interviews the candidate started.
- `interview_duration` (minutes): Median minutes from start to end of finished interviews (the mean is shown beside it).
- `average_skill_scores` (score): Per skill, the mean score in each finished interview's latest ready evaluation.
- `coding_performance` (score): The mean coding score of evaluated interviews that asked a coding question, from 0 to 10 and as points out of 100, and how many asked one. Coding cut short by a failure or the interview's end isn't scored.
- `proctoring_events` (count): Proctoring events of the interviews in scope by severity and by kind, with how reviewers judged them. Signals, never proof.
- `recruiter_activity` (count): Per person: hiring-status changes and decisions they made, interviews they scheduled and proctoring events they reviewed.
- `time_to_shortlist` (hours): Median hours from an application arriving to its first move onto the shortlist.
- `time_to_interview` (hours): Median hours from an application arriving to the candidate starting its interview.
- `candidate_funnel` (count): PRD §74's nine stages (see the funnel definitions).

## Product KPIs (PRD §106)

### Recruitment

- `time_jd_to_shortlist` (hours): Median hours from a job being created to its first candidate reaching the shortlist.
- `resume_screening_time` (seconds): Median seconds from an application arriving to its screening result.
- `screening_quality` (rate): Agreement between the AI's ranking and recruiters' shortlist and reject actions: the share of those actions that weren't overrides (shortlisting from the bottom half, rejecting from the top quarter). The override rate and the shortlisted candidates' mean interview score are shown beside it; interviews with too little assessed to have a score are counted apart.
- `recruiter_time_saved` (hours): Resumes screened by the AI times the organisation's baseline minutes a person would spend on one (6 unless set), in hours.
- `shortlist_conversion` (rate): Applications that reached the shortlist over all applications.

### Interview

- `interview_completion` (rate): Finished interviews over interviews the candidate started.
- `candidate_drop_off` (rate): Invited candidates who never started, over invited candidates; the desktop's steps (system check, consent, start, finish) are shown beside it.
- `ai_response_latency` (ms): The 95th percentile of the interviewer's live AI calls (answer analysis and follow-ups), in milliseconds.
- `interview_duration` (minutes): Median minutes from start to end of finished interviews.
- `skill_coverage` (rate): Per finished interview, the share of the job's required skills that got a question; the mean over the 500 most recently finished interviews.

### Proctoring

- `detection_latency` (seconds): Median seconds from a critical event's start to the server recording it (it includes the time the condition must last before it counts).
- `false_positive_rate` (rate): Reviewed events marked a false positive over all reviewed events.
- `recording_availability` (rate): Finished interviews with recordings whose every recording is assembled and playable.
- `third_eye_reliability` (rate): Interviews whose phone camera connected and then stayed up (no warning-level disconnection), over interviews whose phone camera connected.

### Platform

- `api_availability` (rate): Measured by the uptime probes and the health dashboards (SP-23), not the database. Shown as "measured in health-dashboards", with no number.
- `desktop_crash_rate` (rate): Measured in crash reporting (GlitchTip), where the desktop sends its crashes; the database holds none. Shown as "measured in crash-reporting", with no number.
- `upload_success` (rate): Recording segments the server acknowledged over segments the desktop asked to upload.
- `webrtc_reliability` (rate): Started interviews whose connection was never interrupted.
- `worker_success` (rate): Background jobs that finished over those that finished or failed: resumes and job descriptions read, and interviews evaluated.
- `report_generation_time` (seconds): Median seconds from an interview ending to its evaluation (the report's content) being ready.

## Adverse impact

Selection rate per group: applications that reached the shortlist over screened applications. Impact ratio: a group's rate over the highest group's. A ratio under 0.8 (the four-fifths rule) is flagged for a person to look into; groups under 5 screened applications aren't compared. The groups here are the application's source and the candidate's stated location. Details the law protects are never used here: where an organisation asks for them, their figures are apart, for organisation admins (ADR-0143).

## Do the resume scores match what happened later? (ADR-0133)

`GET /api/v1/analytics/score-validity`, and `uv run hv score-results` in a terminal. It never changes a weight or a threshold; a person reads it and decides.

Applications with a match category and a later result, compared inside each job (jobs with fewer than five such people are left out): Spearman's rank correlation with its 95% range. Nothing is concluded from fewer than 30 people, or from fewer than 10 with a yes or 10 with a no. The range above zero means that higher scores did better; the range holding zero means that no link was found, not that there is none.

- `interview`: The overall score of the person's latest interview (0 to 10), from its first evaluation.
- `people`: What the people who met them recommended: each one's latest word, averaged. It counts as a yes from halfway between hold and hire.
- `decision`: Selected (yes) or rejected (no) after an interview was held. Somebody turned away without one is left out: that decision follows the score, so it can't confirm it.
- `work`: How the job went, as a recruiter recorded it for somebody selected. As expected or above counts as a yes; below expectations or gone within the first months as a no. Somebody who never started isn't counted.

What bends the figures is said beside each one:

- `who_is_known`: fewer than nine in ten of the ranked people have this result, and they had higher scores to begin with. Inside such a group a real link looks weaker than it is.
- `saw_the_score`: those who recommended or decided could see the score, which makes the two agree more.
- `both_by_ai`: both scores come from an AI, so they may share a mistake.
- `several_versions`: the scores were made with different settings, prompts or models.

## Export

Each table downloads as CSV under the same filters (`GET /api/v1/analytics/export?table=…`; it needs `reports.export` as well). Every export is audited as `analytics.exported`, and a cell that a spreadsheet would run as a formula is prefixed with an apostrophe.
