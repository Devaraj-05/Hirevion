import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviews from "@/interviews/assigned-api";
import * as proctoring from "@/interviews/proctoring-api";
import * as jobs from "@/jobs/api";
import * as review from "@/review/api";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { type EvaluationAccess, EvaluationOverview } from "./evaluation-page";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  listInterviews: vi.fn(),
  getInterview: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  listJobs: vi.fn(),
  getJob: vi.fn(),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getApplications: vi.fn(),
}));
vi.mock("@/review/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/review/api")>()),
  getProctoringEvents: vi.fn(),
  getReviewMedia: vi.fn(),
}));
vi.mock("@/interviews/proctoring-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/proctoring-api")>()),
  getEvidence: vi.fn(),
}));
// The tabs' own parts have their own tests; here they only need to be in the right place.
vi.mock("@/interviews/interview-summary", () => ({
  InterviewSummary: () => <p>Summary at a glance</p>,
}));
vi.mock("@/interviews/evaluation-card", () => ({
  EvaluationCard: () => <p>Evaluation card</p>,
}));
vi.mock("@/review/scores-panel", () => ({
  ScoresPanel: ({ canModify }: { canModify: boolean }) => (
    <p>{`Scores panel${canModify ? "" : ", read only"}`}</p>
  ),
}));
vi.mock("@/review/player", () => ({
  MediaPlayer: ({ offset }: { offset: number }) => <p>{`Player at ${offset}`}</p>,
}));
vi.mock("./attention", () => ({
  WorthChecking: ({ canManage }: { canManage: boolean }) => (
    <p>{`Worth checking${canManage ? "" : ", read only"}`}</p>
  ),
}));
vi.mock("./consent", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./consent")>()),
  ConsentGiven: () => <p>What they agreed to</p>,
}));
vi.mock("./coding-review", () => ({ CodingReview: () => <p>Coding marks</p> }));
vi.mock("./candidate-feedback", () => ({ CandidateFeedback: () => <p>Feedback editor</p> }));
vi.mock("@/scoring/blind-form", () => ({ BlindForm: () => <p>Blind scoring form</p> }));
vi.mock("@/scoring/score-sheets", () => ({
  ScoreSheets: ({ canChoose }: { canChoose: boolean }) => (
    <p>{`Scored by people${canChoose ? "" : ", can't choose"}`}</p>
  ),
}));
vi.mock("@/scoring/waiting", () => ({ WaitingForMyScores: () => <p>Waiting for you</p> }));
vi.mock("@/review/panels", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/review/panels")>()),
  TranscriptPanel: () => <p>Transcript panel</p>,
  NotesPanel: () => <p>Notes panel</p>,
  CodePanel: () => <p>Code panel</p>,
}));

const ACCESS: EvaluationAccess = {
  pickJob: true,
  events: true,
  reviewEvents: true,
  modifyScores: true,
  rerun: false,
  manage: true,
  feedback: false,
  candidates: false,
  manageCandidates: false,
  release: false,
  costs: false,
};

const BACKEND = {
  id: "j-1",
  reference: "JOB-0001",
  title: "Backend Engineer",
  status: "open",
} as jobs.JobSummary;

const START = "2026-12-06T04:30:00Z";
const at = (seconds: number) => new Date(Date.parse(START) + seconds * 1000).toISOString();

function finished(
  overrides: Partial<interviews.InterviewSummary> = {},
): interviews.InterviewSummary {
  return {
    id: "iv-2",
    reference: "IV-0002",
    status: "evaluated",
    candidate: { id: "c-2", name: "Ravi Kumar" },
    candidate_email: "ravi@example.test",
    job_id: "j-1",
    job_title: "Backend Engineer",
    application_id: "a-2",
    template_id: "t-1",
    template_version: 1,
    starts_at: "2026-12-06T04:00:00Z",
    expires_at: "2026-12-07T04:00:00Z",
    timezone: "Asia/Kolkata",
    duration_minutes: 30,
    proctoring_level: "standard",
    third_eye: "optional",
    language: "en",
    language_choice: false,
    browser: false,
    created_at: "2026-12-05T00:00:00Z",
    updated_at: "2026-12-06T05:02:00Z",
    hiring_status: "interview_completed",
    result_choices: ["selected", "rejected", "on_hold", "additional_review"],
    overall_score: 7.4,
    score_hidden: false,
    questions_approval: "not_needed",
    started_at: START,
    ended_at: at(32 * 60),
    ...overrides,
  };
}

function detail(policy: Record<string, unknown> = {}): interviews.Interview {
  return {
    ...finished(),
    template_name: "Standard",
    policy,
    questions: [],
    reviewers: [],
    events: [],
    invitations: [],
    invited_at: "2026-12-05T00:00:00Z",
    completed_at: at(32 * 60),
    cancel_reason: null,
    reschedule_count: 0,
    reviewing_only: false,
  };
}

function show(access: Partial<EvaluationAccess> = {}) {
  renderAdmin(<EvaluationOverview access={{ ...ACCESS, ...access }} />);
}

beforeEach(() => {
  vi.mocked(interviews.listInterviews)
    .mockReset()
    .mockResolvedValue({ items: [finished()], next_cursor: null });
  vi.mocked(interviews.getInterview).mockReset().mockResolvedValue(detail());
  vi.mocked(jobs.listJobs)
    .mockReset()
    .mockResolvedValue({ items: [BACKEND], next_cursor: null });
  vi.mocked(jobs.getJob)
    .mockReset()
    .mockResolvedValue(BACKEND as unknown as jobs.Job);
});

describe("EvaluationOverview: choosing", () => {
  it("lists the finished interviews of every job until one is chosen", async () => {
    resetNavigation("/evaluation", "");
    show();
    await waitFor(() =>
      expect(interviews.listInterviews).toHaveBeenCalledWith({
        status_group: "finished",
        cursor: null,
        limit: 25,
      }),
    );
    expect(await screen.findByRole("link", { name: "Ravi Kumar" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Job: All jobs" }));
    const options = await screen.findByRole("group", { name: "Jobs" });
    await userEvent.click(within(options).getByRole("button", { name: /Backend Engineer/ }));
    expect(router.replace).toHaveBeenCalledWith("/evaluation?job=j-1", { scroll: false });
  });

  it("lists the job's finished interviews, each opening its evaluation", async () => {
    resetNavigation("/evaluation", "job=j-1");
    show();
    await waitFor(() =>
      expect(interviews.listInterviews).toHaveBeenCalledWith({
        job_id: "j-1",
        status_group: "finished",
        cursor: null,
        limit: 25,
      }),
    );
    const link = await screen.findByRole("link", { name: "Ravi Kumar" });
    expect(link).toHaveAttribute("href", "/evaluation?job=j-1&interview=iv-2");
    const row = link.closest("tr");
    expect(row).not.toBeNull();
    expect(row).toHaveTextContent("7.4");
    expect(row).toHaveTextContent("Good");
    expect(row).toHaveTextContent("6 Dec 2026");
  });

  it("finds a candidate by name and opens their evaluation", async () => {
    resetNavigation("/evaluation", "job=j-1");
    show();
    await userEvent.click(
      await screen.findByRole("button", { name: "Candidate: Choose a candidate" }),
    );
    await userEvent.type(await screen.findByRole("searchbox", { name: "Search candidates" }), "ra");
    await waitFor(() =>
      expect(interviews.listInterviews).toHaveBeenLastCalledWith({
        job_id: "j-1",
        status_group: "finished",
        q: "ra",
        limit: 20,
      }),
    );
    const options = await screen.findByRole("group", { name: "Candidates" });
    const ravi = within(options).getByRole("button", { name: /Ravi Kumar/ });
    expect(ravi).toHaveTextContent("7.4");
    await userEvent.click(ravi);
    expect(router.replace).toHaveBeenCalledWith("/evaluation?job=j-1&interview=iv-2", {
      scroll: false,
    });
  });
});

describe("EvaluationOverview: one interview", () => {
  it("shows the candidate, the job, when, how long, the score and the result, then the tabs", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2");
    show();
    const heading = await screen.findByRole("heading", { level: 2, name: "Ravi Kumar" });
    const header = heading.closest("section");
    expect(header).not.toBeNull();
    const text = header?.textContent ?? "";
    for (const part of ["ravi@example.test", "Backend Engineer", "6 Dec 2026", "32 min", "7.4"]) {
      expect(text).toContain(part);
    }
    expect(text).toContain("Good");
    expect(screen.getByRole("button", { name: "Result for Ravi Kumar: Pending" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Candidate: Ravi Kumar" })).toBeVisible();

    const tabs = screen.getByRole("navigation", { name: "Evaluation of Ravi Kumar" });
    const links = within(tabs).getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual([
      "Summary",
      "Conversation",
      "Proctoring",
    ]);
    expect(links[0]).toHaveAttribute("aria-current", "page");
    expect(links[1]).toHaveAttribute("href", "/evaluation?job=j-1&interview=iv-2&tab=conversation");
    expect(await screen.findByText("Summary at a glance")).toBeVisible();
    expect(screen.getByText("Evaluation card")).toBeVisible();
    expect(screen.getByText("Scores panel")).toBeVisible();
    expect(screen.getByText("Worth checking")).toBeVisible();
    expect(screen.getByText("Scored by people")).toBeVisible();
  });

  it("leaves every change to the job's own people when the reader only reviews it", async () => {
    vi.mocked(interviews.getInterview).mockResolvedValue({ ...detail(), reviewing_only: true });
    resetNavigation("/evaluation", "job=j-1&interview=iv-2");
    show();
    expect(await screen.findByText("Scored by people, can't choose")).toBeVisible();
    expect(screen.getByText("Scores panel, read only")).toBeVisible();
    expect(screen.getByText("Worth checking, read only")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Backend Engineer" })).not.toBeInTheDocument();
  });

  it("asks for the decision with S and R", async () => {
    const user = userEvent.setup();
    resetNavigation("/evaluation", "job=j-1&interview=iv-2");
    vi.mocked(interviews.getInterview).mockResolvedValue(detail());
    renderAdmin(
      <main id="main">
        <EvaluationOverview access={ACCESS} />
      </main>,
    );
    await screen.findByRole("heading", { name: "Ravi Kumar" });
    await user.keyboard("r");
    expect(await screen.findByRole("dialog", { name: /Reject Ravi Kumar/ })).toBeVisible();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.keyboard("s");
    expect(await screen.findByRole("dialog", { name: /Select Ravi Kumar/ })).toBeVisible();
  });

  it("says near the top why an interview ended early, and that there isn't enough to score", async () => {
    vi.mocked(interviews.getInterview).mockResolvedValue({
      ...detail(),
      overall_score: null,
      withheld_reason: "too_few_answers",
      ended_reason: "candidate_unwell",
    });
    resetNavigation("/evaluation", "job=j-1&interview=iv-2");
    show();
    expect(await screen.findByText("The candidate didn't feel well.")).toBeVisible();
    const heading = screen.getByRole("heading", { level: 2, name: "Ravi Kumar" });
    expect(heading.closest("section")).toHaveTextContent("Not enough to score");
  });

  it("shows only the scoring form to someone scoring the interview by themselves", async () => {
    vi.mocked(interviews.getInterview).mockResolvedValue({
      ...detail(),
      overall_score: null,
      score_hidden: true,
    });
    resetNavigation("/evaluation", "job=j-1&interview=iv-2");
    show();
    expect(await screen.findByText("Blind scoring form")).toBeVisible();
    expect(screen.getByText("Hidden until you've scored it")).toBeVisible();
    for (const hidden of ["Summary at a glance", "Evaluation card", "Scores panel"]) {
      expect(screen.queryByText(hidden)).toBeNull();
    }
    expect(screen.queryByRole("navigation", { name: "Evaluation of Ravi Kumar" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Result for Ravi Kumar/ })).toBeNull();
  });

  it("adds the Candidate feedback tab for a reader who may see it", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=feedback");
    show({ feedback: true, release: true });
    const tabs = await screen.findByRole("navigation", { name: "Evaluation of Ravi Kumar" });
    expect(within(tabs).getByRole("link", { name: "Candidate feedback" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(await screen.findByText("Feedback editor")).toBeVisible();
  });

  it("adds the Code tab only when the interview had a coding question", async () => {
    vi.mocked(interviews.getInterview).mockResolvedValue(detail({ coding: { enabled: true } }));
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=code");
    show();
    const tabs = await screen.findByRole("navigation", { name: "Evaluation of Ravi Kumar" });
    expect(within(tabs).getByRole("link", { name: "Code" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(await screen.findByText("Code panel")).toBeVisible();
    expect(screen.getByText("Coding marks")).toBeVisible();
  });

  it("leaves Proctoring out for a reader who may not see it", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show({ events: false, reviewEvents: false });
    const tabs = await screen.findByRole("navigation", { name: "Evaluation of Ravi Kumar" });
    expect(within(tabs).queryByRole("link", { name: "Proctoring" })).toBeNull();
    // The tab asked for isn't there, so the summary shows.
    expect(await screen.findByText("Summary at a glance")).toBeVisible();
    expect(api.getApplications).not.toHaveBeenCalled();
  });

  it("plays the conversation from the moment in the address", async () => {
    vi.mocked(review.getReviewMedia).mockResolvedValue({
      interview_id: "iv-2",
      anchor: START,
      expires_at: at(3600),
      tracks: [],
    });
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=conversation&t=65000");
    show();
    expect(await screen.findByText("Player at 65000")).toBeVisible();
    expect(screen.getByText("Transcript panel")).toBeVisible();
    expect(screen.getByText("Notes panel")).toBeVisible();
  });
});

describe("EvaluationOverview: proctoring", () => {
  beforeEach(() => {
    vi.mocked(api.getApplications)
      .mockReset()
      .mockResolvedValue({
        interview_id: "iv-2",
        monitored_from: START,
        monitored_to: at(32 * 60),
        processes_at_start: 212,
        applications: [
          {
            name: "excel.exe",
            publisher: "Microsoft Corporation",
            opened_at: null,
            already_running: true,
            closed_at: at(300),
            still_open: false,
            open_ms: 300_000,
            blocked: false,
            category: null,
            category_name: null,
            switches: 0,
            away_ms: 0,
            background: false,
          },
          {
            name: "chatgpt.exe",
            publisher: null,
            opened_at: at(600),
            already_running: false,
            closed_at: null,
            still_open: true,
            open_ms: 1_320_000,
            blocked: true,
            category: "ai_assistant",
            category_name: "AI assistants and overlays",
            switches: 2,
            away_ms: 13_000,
            background: false,
          },
          // Apps without a window (C8-29).
          {
            name: "Docker Desktop.exe",
            publisher: "Docker Inc",
            opened_at: null,
            already_running: true,
            closed_at: null,
            still_open: true,
            open_ms: 1_920_000,
            blocked: false,
            category: null,
            category_name: null,
            switches: 0,
            away_ms: 0,
            background: true,
          },
          {
            name: "OneDrive.exe",
            publisher: null,
            opened_at: at(120),
            already_running: false,
            closed_at: at(420),
            still_open: false,
            open_ms: 300_000,
            blocked: false,
            category: null,
            category_name: null,
            switches: 0,
            away_ms: 0,
            background: true,
          },
        ],
      });
    const event = (id: string, kind: string, seconds: number, extra = {}) =>
      ({
        id,
        seq: 1,
        event: kind,
        source: "camera",
        origin: "client",
        severity: "CRITICAL",
        started_at: at(seconds),
        duration_ms: null,
        ongoing: false,
        phase: null,
        confidence: null,
        details: {},
        review_status: "pending",
        policy_version: 1,
        evidence_count: 0,
        review: null,
        ...extra,
      }) as proctoring.ProctorEvent;
    vi.mocked(review.getProctoringEvents)
      .mockReset()
      .mockResolvedValue({
        interview_id: "iv-2",
        session: null,
        status: null,
        counts: { CRITICAL: 1, WARNING: 0, INFO: 1 },
        events: [
          event("e-1", "GAZE_DEVIATION", 330, {
            duration_ms: 8_000,
            details: { direction: "left" },
            evidence_count: 2,
          }),
          event("e-2", "APPLICATION_OPENED", 600, { severity: "INFO", source: "native" }),
        ],
        next_cursor: null,
      } as unknown as review.ProctoringEvents);
    const picture = (id: string, capture: string) =>
      ({
        id,
        event_id: "e-1",
        kind: "snapshot",
        origin: "client",
        url: `https://files.example.test/${id}.png`,
        content_type: "image/png",
        bytes: 100,
        sha256: null,
        window_start: null,
        window_end: null,
        ref: { capture },
        created_at: at(331),
      }) as proctoring.EvidenceItem;
    vi.mocked(proctoring.getEvidence)
      .mockReset()
      .mockResolvedValue({ items: [picture("p-2", "camera"), picture("p-1", "screen")] });
  });

  it("lists the apps the candidate had open: when each opened and closed, and which were blocked", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show();
    const table = await screen.findByRole("table", { name: "Apps with a window" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const [excel, chatgpt] = rows;
    expect(excel).toHaveTextContent("excel.exe");
    expect(excel).toHaveTextContent("Microsoft Corporation");
    expect(excel).toHaveTextContent("Already running");
    expect(excel).toHaveTextContent("5:00");
    expect(excel).toHaveTextContent("5 min");
    expect(chatgpt).toHaveTextContent("Blocked");
    expect(chatgpt).toHaveTextContent("AI assistants and overlays");
    expect(chatgpt).toHaveTextContent("10:00");
    expect(chatgpt).toHaveTextContent("Still open");
    expect(chatgpt).toHaveTextContent("22 min");
    expect(chatgpt).toHaveTextContent("2 times · 13 s");
    expect(screen.getByText(/212 processes were running at the start/)).toBeVisible();
    // The apps' opening and closing are in the list, not among the detections.
    expect(await screen.findByText("Looking away")).toBeVisible();
    expect(screen.queryByText("App opened")).toBeNull();
    expect(screen.queryByText("APPLICATION_OPENED")).toBeNull();
  });

  it("says whether the interview app was the one we released (ADR-0115)", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    const first = await review.getProctoringEvents("iv-2");
    vi.mocked(review.getProctoringEvents).mockResolvedValue({
      ...first,
      app_check: {
        outcome: "altered",
        reasons: ["debugger", "fingerprint_differs"],
        checks: 4,
        verified: 1,
        unanswered: 0,
        app_version: "1.4.0",
        signature: "none",
        clock_offset_seconds: -300,
        changed: true,
        last_at: at(1_200),
      },
    });
    show();
    const about = await screen.findByRole("region", { name: "Interview app" });
    expect(about).toHaveTextContent("Not our app");
    expect(about).toHaveTextContent("differs from version 1.4.0 as we released it");
    expect(about).toHaveTextContent("Asked 4 times");
    expect(about).toHaveTextContent("A debugger was attached to the app.");
    expect(about).toHaveTextContent("The program file wasn't the same in every answer.");
    expect(about).toHaveTextContent("5 minutes behind ours");
  });

  it("says what nobody could check in a browser, and shows none of it as clean (ADR-0164)", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    const first = await review.getProctoringEvents("iv-2");
    vi.mocked(review.getProctoringEvents).mockResolvedValue({
      ...first,
      browser: { not_checked: ["running_apps", "app_integrity", "whole_screen"] },
    });
    show();
    const about = await screen.findByRole("region", { name: "Taken in a browser" });
    const items = within(about).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    for (const item of items) expect(item).toHaveTextContent("Not checked in a browser");
    expect(items[0]).toHaveTextContent("Which programs were open");
    // Neither the app's check nor an empty list of programs, which would read as clean.
    expect(screen.queryByRole("region", { name: "Interview app" })).toBeNull();
    expect(screen.queryByRole("table", { name: "Background apps" })).toBeNull();
  });

  it("lists the apps that ran without a window apart: when each started and stopped (C8-29)", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show();
    const table = await screen.findByRole("table", { name: "Background apps" });
    const [docker, onedrive] = within(table).getAllByRole("row").slice(1);
    expect(docker).toHaveTextContent("Docker Desktop.exe");
    expect(docker).toHaveTextContent("Docker Inc");
    expect(docker).toHaveTextContent("Already running");
    expect(docker).toHaveTextContent("Still running");
    expect(docker).toHaveTextContent("32 min");
    expect(onedrive).toHaveTextContent("2:00");
    expect(onedrive).toHaveTextContent("7:00");
    expect(onedrive).toHaveTextContent("5 min");
    expect(
      within(table).getByRole("button", { name: "Play from 2:00: OneDrive.exe started" }),
    ).toBeVisible();
  });

  it("shows each look-away as one row: the screen, the main camera and the side camera", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show();
    const footage = await screen.findByRole("list", { name: "Footage" });
    const [row] = within(footage).getAllByRole("listitem");
    expect(row).toHaveTextContent("Looked left");
    expect(row).toHaveTextContent("8 s");
    const tiles = within(row as HTMLElement).getAllByRole("figure");
    expect(
      tiles.map((tile) => within(tile).getByText(/Screen|Main camera|Side camera/).textContent),
    ).toEqual(["Screen", "Main camera", "Side camera"]);
    expect(within(tiles[0] as HTMLElement).getByRole("img")).toHaveAttribute(
      "src",
      "https://files.example.test/p-1.png",
    );
    expect(tiles[2]).toHaveTextContent("Not captured");

    await userEvent.click(
      within(row as HTMLElement).getByRole("button", {
        name: "Enlarge the Main camera picture at 5:30",
      }),
    );
    const lightbox = await screen.findByRole("dialog", { name: "Looked left" });
    expect(within(lightbox).getByRole("img")).toHaveAttribute(
      "src",
      "https://files.example.test/p-2.png",
    );
    expect(lightbox).toHaveTextContent("Picture 2 of 2");
  });

  it("keeps a row for a look-away without pictures and folds one app's repeated alerts into one", async () => {
    const blocked = (id: string, name: string) =>
      ({
        id,
        seq: 1,
        event: "BLOCKED_PROCESS_DETECTED",
        source: "native",
        origin: "client",
        severity: "CRITICAL",
        started_at: at(20),
        duration_ms: null,
        ongoing: false,
        phase: null,
        confidence: null,
        details: { name },
        review_status: "pending",
        policy_version: 1,
        evidence_count: 2,
        review: null,
      }) as proctoring.ProctorEvent;
    const first = await review.getProctoringEvents("iv-2");
    vi.mocked(review.getProctoringEvents).mockResolvedValue({
      ...first,
      events: [
        ...first.events,
        blocked("e-4", "ChatGPT.exe"),
        blocked("e-5", "ChatGPT.exe"),
        blocked("e-6", "claude.exe"),
        {
          ...(first.events[0] as proctoring.ProctorEvent),
          id: "e-3",
          started_at: at(400),
          duration_ms: 12_000,
          details: { direction: "down" },
          evidence_count: 0,
        },
      ],
    });
    const { items } = await proctoring.getEvidence("iv-2");
    const shot = (id: string, event: string, capture: string) => ({
      ...(items[0] as proctoring.EvidenceItem),
      id,
      event_id: event,
      url: `https://files.example.test/${id}.png`,
      ref: { capture },
    });
    vi.mocked(proctoring.getEvidence).mockResolvedValue({
      items: [
        ...items,
        shot("p-4s", "e-4", "screen"),
        shot("p-4c", "e-4", "camera"),
        shot("p-5s", "e-5", "screen"),
        shot("p-5c", "e-5", "camera"),
        shot("p-6c", "e-6", "camera"),
      ],
    });
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show();
    const footage = await screen.findByRole("list", { name: "Footage" });
    const rows = within(footage).getAllByRole("listitem");
    expect(rows).toHaveLength(4);
    const [chatgpt, claude, left, down] = rows as HTMLElement[];
    expect(chatgpt).toHaveTextContent("ChatGPT.exe");
    expect(chatgpt).toHaveTextContent("2 alerts");
    expect(within(chatgpt as HTMLElement).getAllByRole("figure")).toHaveLength(3);
    expect(
      within(chatgpt as HTMLElement)
        .getAllByRole("img")
        .map((img) => img.getAttribute("src")),
    ).toEqual(["https://files.example.test/p-4s.png", "https://files.example.test/p-4c.png"]);
    expect(claude).toHaveTextContent("claude.exe");
    expect(claude).not.toHaveTextContent("alerts");
    expect(left).toHaveTextContent("Looked left");
    expect(down).toHaveTextContent("Looked down");
    expect(down).toHaveTextContent("12 s");
    expect(within(down as HTMLElement).getAllByText("Not captured")).toHaveLength(3);
  });

  it("opens the conversation at a look-away's moment", async () => {
    resetNavigation("/evaluation", "job=j-1&interview=iv-2&tab=proctoring");
    show();
    const footage = await screen.findByRole("list", { name: "Footage" });
    await userEvent.click(
      within(footage).getByRole("button", { name: "Play from 5:30: Looked left" }),
    );
    expect(router.push).toHaveBeenCalledWith(
      "/evaluation?job=j-1&interview=iv-2&tab=conversation&t=330000",
      { scroll: false },
    );
  });
});
