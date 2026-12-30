"""Every metric the analytics page shows, with its definition (SP-21; PRD §73, §74, §106; master
plan §6.17). `docs/analytics/metrics.md` says the same in prose, and a test keeps the two in step,
so a number on the page is never one nobody can explain.

Each definition names exactly what is counted. Rates are a share (0 to 1); times are medians,
because one interview left open over a weekend shouldn't move a mean. A KPI the database can't
measure says where it is measured instead, and shows no number.
"""

from __future__ import annotations

from dataclasses import dataclass

# PRD §74's nine stages (an application "reaches" a stage).
# Stages are mostly reached in order; a candidate added straight to an interview skips
# screening, so a later stage can now and then hold more than the one before.
FUNNEL: tuple[tuple[str, str], ...] = (
    ("applications", "Every application in scope under the filters."),
    ("parsed", "Applications whose resume was read (its document is `parsed`)."),
    ("screened", "Applications with a screening result."),
    (
        "shortlisted",
        "Applications that reached the shortlist: shortlisted at some point, or further on "
        "(an interview, a decision to select).",
    ),
    ("interview_invited", "Applications with an interview that was sent to the candidate."),
    ("interview_started", "Applications with an interview the candidate started."),
    ("interview_completed", "Applications with a finished interview."),
    (
        "recruiter_review",
        "Applications with a finished interview now with the hiring team: waiting for a "
        "decision, under additional review, or decided.",
    ),
    ("decided", "Applications with a finished interview that were selected, rejected or held."),
)


@dataclass(frozen=True, slots=True)
class Metric:
    key: str
    group: str
    unit: str
    """`count`, `rate` (0 to 1), `hours`, `minutes`, `seconds`, `ms`, `score` (0 to 10)."""
    definition: str


ANALYTICS: tuple[Metric, ...] = (
    Metric(
        "applications_per_job",
        "analytics",
        "count",
        "Applications per job in scope, most first (the twenty busiest jobs).",
    ),
    Metric(
        "screening_conversion",
        "analytics",
        "rate",
        "Screened applications over all applications.",
    ),
    Metric(
        "shortlist_rate",
        "analytics",
        "rate",
        "Screened applications that reached the shortlist over screened applications.",
    ),
    Metric(
        "interview_completion",
        "analytics",
        "rate",
        "Finished interviews over interviews the candidate started.",
    ),
    Metric(
        "interview_duration",
        "analytics",
        "minutes",
        "Median minutes from start to end of finished interviews (the mean is shown beside it).",
    ),
    Metric(
        "average_skill_scores",
        "analytics",
        "score",
        "Per skill, the mean score in each finished interview's latest ready evaluation.",
    ),
    Metric(
        "coding_performance",
        "analytics",
        "score",
        "The mean coding score of evaluated interviews that asked a coding question, from 0 to "
        "10 and as points out of 100, and how many asked one. Coding cut short by a failure or "
        "the interview's end isn't scored.",
    ),
    Metric(
        "proctoring_events",
        "analytics",
        "count",
        "Proctoring events of the interviews in scope by severity and by kind, with how "
        "reviewers judged them. Signals, never proof.",
    ),
    Metric(
        "recruiter_activity",
        "analytics",
        "count",
        "Per person: hiring-status changes and decisions they made, interviews they scheduled "
        "and proctoring events they reviewed.",
    ),
    Metric(
        "time_to_shortlist",
        "analytics",
        "hours",
        "Median hours from an application arriving to its first move onto the shortlist.",
    ),
    Metric(
        "time_to_interview",
        "analytics",
        "hours",
        "Median hours from an application arriving to the candidate starting its interview.",
    ),
    Metric(
        "candidate_funnel",
        "analytics",
        "count",
        "PRD §74's nine stages (see the funnel definitions).",
    ),
)

KPIS: tuple[Metric, ...] = (
    # Recruitment.
    Metric(
        "time_jd_to_shortlist",
        "recruitment",
        "hours",
        "Median hours from a job being created to its first candidate reaching the shortlist.",
    ),
    Metric(
        "resume_screening_time",
        "recruitment",
        "seconds",
        "Median seconds from an application arriving to its screening result.",
    ),
    Metric(
        "screening_quality",
        "recruitment",
        "rate",
        "Agreement between the AI's ranking and recruiters' shortlist and reject actions: the "
        "share of those actions that weren't overrides (shortlisting from the bottom half, "
        "rejecting from the top quarter). The override rate and the shortlisted candidates' "
        "mean interview score are shown beside it; interviews with too little assessed to have "
        "a score are counted apart.",
    ),
    Metric(
        "recruiter_time_saved",
        "recruitment",
        "hours",
        "Resumes screened by the AI times the organisation's baseline minutes a person would "
        "spend on one (6 unless set), in hours.",
    ),
    Metric(
        "shortlist_conversion",
        "recruitment",
        "rate",
        "Applications that reached the shortlist over all applications.",
    ),
    # Interview.
    Metric(
        "interview_completion",
        "interview",
        "rate",
        "Finished interviews over interviews the candidate started.",
    ),
    Metric(
        "candidate_drop_off",
        "interview",
        "rate",
        "Invited candidates who never started, over invited candidates; the desktop's steps "
        "(system check, consent, start, finish) are shown beside it.",
    ),
    Metric(
        "ai_response_latency",
        "interview",
        "ms",
        "The 95th percentile of the interviewer's live AI calls (answer analysis and follow-ups), "
        "in milliseconds.",
    ),
    Metric(
        "interview_duration",
        "interview",
        "minutes",
        "Median minutes from start to end of finished interviews.",
    ),
    Metric(
        "skill_coverage",
        "interview",
        "rate",
        "Per finished interview, the share of the job's required skills that got a question; "
        "the mean over the 500 most recently finished interviews.",
    ),
    # Proctoring.
    Metric(
        "detection_latency",
        "proctoring",
        "seconds",
        "Median seconds from a critical event's start to the server recording it (it includes "
        "the time the condition must last before it counts).",
    ),
    Metric(
        "false_positive_rate",
        "proctoring",
        "rate",
        "Reviewed events marked a false positive over all reviewed events.",
    ),
    Metric(
        "recording_availability",
        "proctoring",
        "rate",
        "Finished interviews with recordings whose every recording is assembled and playable.",
    ),
    Metric(
        "third_eye_reliability",
        "proctoring",
        "rate",
        "Interviews whose phone camera connected and then stayed up (no warning-level "
        "disconnection), over interviews whose phone camera connected.",
    ),
    # Platform.
    Metric(
        "api_availability",
        "platform",
        "rate",
        "Measured by the uptime probes and the health dashboards (SP-23), not the database.",
    ),
    Metric(
        "desktop_crash_rate",
        "platform",
        "rate",
        "Measured in crash reporting (GlitchTip), where the desktop sends its crashes; the "
        "database holds none.",
    ),
    Metric(
        "upload_success",
        "platform",
        "rate",
        "Recording segments the server acknowledged over segments the desktop asked to upload.",
    ),
    Metric(
        "webrtc_reliability",
        "platform",
        "rate",
        "Started interviews whose connection was never interrupted.",
    ),
    Metric(
        "worker_success",
        "platform",
        "rate",
        "Background jobs that finished over those that finished or failed: resumes and job "
        "descriptions read, and interviews evaluated.",
    ),
    Metric(
        "report_generation_time",
        "platform",
        "seconds",
        "Median seconds from an interview ending to its evaluation (the report's content) "
        "being ready.",
    ),
)

ELSEWHERE = {
    "api_availability": "health-dashboards",
    "desktop_crash_rate": "crash-reporting",
}

# The comparison of resume scores with what happened later (`validity.py`, ADR-0133).
SCORE_RESULTS: tuple[tuple[str, str], ...] = (
    (
        "interview",
        "The overall score of the person's latest interview (0 to 10), from its first evaluation.",
    ),
    (
        "people",
        "What the people who met them recommended: each one's latest word, averaged. It counts as "
        "a yes from halfway between hold and hire.",
    ),
    (
        "decision",
        "Selected (yes) or rejected (no) after an interview was held. Somebody turned away "
        "without one is left out: that decision follows the score, so it can't confirm it.",
    ),
    (
        "work",
        "How the job went, as a recruiter recorded it for somebody selected. As expected or "
        "above counts as a yes; below expectations or gone within the first months as a no. "
        "Somebody who never started isn't counted.",
    ),
)
SCORE_VALIDITY = (
    "Applications with a match category and a later result, compared inside each job (jobs with "
    "fewer than five such people are left out): Spearman's rank correlation with its 95% range. "
    "Nothing is concluded from fewer than 30 people, or from fewer than 10 with a yes or 10 with "
    "a no. The range above zero means that higher scores did better; the range holding zero means "
    "that no link was found, not that there is none."
)

ADVERSE_IMPACT = (
    "Selection rate per group: applications that reached the shortlist over screened "
    "applications. Impact ratio: a group's rate over the highest group's. A ratio under 0.8 "
    "(the four-fifths rule) is flagged for a person to look into; groups under 5 screened "
    "applications aren't compared. The groups here are the application's source and the "
    "candidate's stated location. Details the law protects are never used here: where an "
    "organisation asks for them, their figures are apart, for organisation admins (ADR-0143)."
)
