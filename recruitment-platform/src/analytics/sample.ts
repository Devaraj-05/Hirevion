import type { AnalyticsSummary } from "./api";

const KPI_KEYS = [
  ["time_jd_to_shortlist", "recruitment", "hours", 30],
  ["resume_screening_time", "recruitment", "seconds", 42],
  ["screening_quality", "recruitment", "rate", 0.6667],
  ["recruiter_time_saved", "recruitment", "hours", 1.2],
  ["shortlist_conversion", "recruitment", "rate", 0.5],
  ["interview_completion", "interview", "rate", 1],
  ["candidate_drop_off", "interview", "rate", 0],
  ["ai_response_latency", "interview", "ms", 950],
  ["interview_duration", "interview", "minutes", 40],
  ["skill_coverage", "interview", "rate", 0.5],
  ["detection_latency", "proctoring", "seconds", 4],
  ["false_positive_rate", "proctoring", "rate", 0.5],
  ["recording_availability", "proctoring", "rate", 1],
  ["third_eye_reliability", "proctoring", "rate", null],
  ["api_availability", "platform", "rate", null],
  ["desktop_crash_rate", "platform", "rate", null],
  ["upload_success", "platform", "rate", 0.6667],
  ["webrtc_reliability", "platform", "rate", 0],
  ["worker_success", "platform", "rate", 1],
  ["report_generation_time", "platform", "seconds", 1800],
] as const;

/** Synthetic figures for the tests and the dev gallery (its axe run checks every chart). */
export const SAMPLE_ANALYTICS: AnalyticsSummary = {
  window_from: "2026-11-01T00:00:00Z",
  window_to: "2026-11-03T00:00:00Z",
  counted_at: "2026-11-02T08:33:00Z",
  funnel: [
    { stage: "applications", count: 14 },
    { stage: "parsed", count: 1 },
    { stage: "screened", count: 12 },
    { stage: "shortlisted", count: 7 },
    { stage: "interview_invited", count: 1 },
    { stage: "interview_started", count: 1 },
    { stage: "interview_completed", count: 1 },
    { stage: "recruiter_review", count: 1 },
    { stage: "decided", count: 1 },
  ],
  outcomes: { selected: 1, rejected: 0, on_hold: 0 },
  rates: { screening_conversion: 0.8571, shortlist_rate: 0.5833, interview_completion: 1 },
  jobs: [{ job_id: "j1", number: 7, title: "Backend Engineer", applications: 13 }],
  duration: { interviews: 1, median_minutes: 40, mean_minutes: 40 },
  times: { time_to_shortlist: 2.5, time_to_interview: 30 },
  skills: [{ skill: "PostgreSQL", average: 8, interviews: 1 }],
  coding: { evaluated: 1, asked: 1, average: 7.5 },
  proctoring: {
    by_severity: { INFO: 3, WARNING: 2, CRITICAL: 1 },
    by_event: [{ event: "PHONE_DETECTED", count: 1 }],
    reviews: { confirmed: 1, false_positive: 1 },
  },
  recruiters: [
    {
      user_id: "u1",
      name: "Ravi Kumar",
      status_changes: 6,
      decisions: 1,
      interviews_scheduled: 1,
      reviews: 2,
    },
  ],
  daily: [
    { day: "2026-11-01", applications: 4, screened: 3, completed: 0 },
    { day: "2026-11-02", applications: 10, screened: 9, completed: 1 },
  ],
  drop_off: [],
  kpis: KPI_KEYS.map(([key, group, unit, value]) => ({
    key,
    group,
    unit,
    value,
    measured_in:
      key === "api_availability"
        ? "health-dashboards"
        : key === "desktop_crash_rate"
          ? "crash-reporting"
          : null,
    details: {},
  })),
  adverse_impact: [
    {
      dimension: "location",
      group: "Pune",
      screened: 5,
      shortlisted: 4,
      selection_rate: 0.8,
      impact_ratio: 1,
      flagged: false,
    },
    {
      dimension: "location",
      group: "Chennai",
      screened: 5,
      shortlisted: 2,
      selection_rate: 0.4,
      impact_ratio: 0.5,
      flagged: true,
    },
    {
      dimension: "location",
      group: "Delhi",
      screened: 2,
      shortlisted: 0,
      selection_rate: 0,
      impact_ratio: null,
      flagged: false,
    },
  ],
  definitions: KPI_KEYS.map(([key, group, unit]) => ({
    key,
    group,
    unit,
    definition: `How ${key} is counted.`,
  })),
  funnel_definitions: {},
  adverse_impact_definition: "The four-fifths rule, explained.",
  withheld: [],
};
