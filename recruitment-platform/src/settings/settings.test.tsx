import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviewsApi from "@/interviews/api";
import * as evaluationApi from "@/interviews/evaluation-api";
import { DIMENSIONS } from "@/interviews/evaluation-model";
import * as reportsApi from "@/reports/api";
import * as scoringApi from "@/scoring/api";
import { renderAdmin } from "@/test/render";
import { CandidateFeedbackSettings } from "./candidate-feedback-settings";
import { InterviewSettings } from "./interview-settings";
import { ScoringAgreement } from "./scoring-agreement";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/interviews/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/api")>()),
  getInterviewDefaults: vi.fn(),
  saveInterviewDefaults: vi.fn(),
}));
vi.mock("@/reports/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/reports/api")>()),
  getFeedbackSettings: vi.fn(),
  saveFeedbackSettings: vi.fn(),
}));
vi.mock("@/interviews/evaluation-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/evaluation-api")>()),
  getCalibration: vi.fn(),
}));
vi.mock("@/scoring/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/scoring/api")>()),
  getAgreement: vi.fn(),
}));

const DEFAULTS: interviewsApi.InterviewDefaults = {
  duration_minutes: 45,
  question_count: 10,
  difficulty: { easy: 20, medium: 50, hard: 30 },
  question_types: ["technical", "conceptual"],
  use_resume: true,
  use_jd: true,
  adaptive_follow_ups: true,
  coding: { enabled: false, languages: ["python"], minutes: 20, weight: 0 },
  proctoring_level: "standard",
  third_eye: "optional",
  language: "en",
  language_choice: false,
  browser_interviews: false,
  recording: { screen: true, camera: true, audio: true },
  rubric: DIMENSIONS.map((dimension, index) => ({ dimension, weight: index < 4 ? 13 : 12 })),
  allowed_coding_languages: [
    "python",
    "javascript",
    "typescript",
    "java",
    "csharp",
    "cpp",
    "go",
    "sql",
  ],
  plan_approval: false,
  proctoring_presets: { off: [], standard: ["face", "gaze"], strict: ["face"], basic: ["face"] },
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(interviewsApi.getInterviewDefaults).mockResolvedValue(DEFAULTS);
  vi.mocked(interviewsApi.saveInterviewDefaults).mockImplementation(async (changes) => ({
    ...DEFAULTS,
    ...(changes as Partial<interviewsApi.InterviewDefaults>),
  }));
});

describe("Interview settings", () => {
  it("saves only what was changed: the languages, coding's share and the approval", async () => {
    renderAdmin(<InterviewSettings />);
    const allowed = await screen.findByRole("group", {
      name: "Languages recruiters may choose from",
    });
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    expect(within(allowed).getAllByRole("checkbox")).toHaveLength(8);
    await userEvent.click(within(allowed).getByLabelText("SQL"));
    await userEvent.click(within(allowed).getByLabelText("Go"));
    const weight = screen.getByLabelText("Coding's share of the overall score (%)");
    await userEvent.clear(weight);
    await userEvent.type(weight, "25");
    expect(weight).toHaveAccessibleDescription(/25% of the overall score.*75%/);
    await userEvent.click(
      screen.getByRole("switch", {
        name: "A recruiter approves the questions before the candidate is invited",
      }),
    );
    expect(screen.getByText("You have changes that aren't saved.")).toBeInTheDocument();
    await userEvent.click(save);
    await waitFor(() =>
      expect(interviewsApi.saveInterviewDefaults).toHaveBeenCalledWith({
        allowed_coding_languages: ["python", "javascript", "typescript", "java", "csharp", "cpp"],
        coding: { enabled: false, languages: ["python"], minutes: 20, weight: 25 },
        plan_approval: true,
      }),
    );
    await waitFor(() => expect(save).toBeDisabled());
  });

  it("sets what new interviews are held in, and whether candidates may change it", async () => {
    renderAdmin(<InterviewSettings />);
    await userEvent.selectOptions(await screen.findByLabelText("New interviews are held in"), "hi");
    await userEvent.click(screen.getByLabelText("Candidates may change the language"));
    await userEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() =>
      expect(vi.mocked(interviewsApi.saveInterviewDefaults).mock.calls.at(-1)?.[0]).toEqual({
        language: "hi",
        language_choice: true,
      }),
    );
  });

  it("takes a language that is no longer allowed off the ones ticked at first", async () => {
    renderAdmin(<InterviewSettings />);
    const allowed = await screen.findByRole("group", {
      name: "Languages recruiters may choose from",
    });
    await userEvent.click(within(allowed).getByLabelText("Python"));
    const ticked = screen.getByRole("group", { name: "Languages ticked at first" });
    expect(within(ticked).queryByLabelText("Python")).toBeNull();
    expect(ticked).toHaveAccessibleDescription("Tick at least one of the allowed languages.");
    await userEvent.click(within(ticked).getByLabelText("Java"));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(interviewsApi.saveInterviewDefaults).toHaveBeenCalledWith(
        expect.objectContaining({ coding: expect.objectContaining({ languages: ["java"] }) }),
      ),
    );
  });

  it("says what is wrong at its field and saves nothing", async () => {
    renderAdmin(<InterviewSettings />);
    const length = await screen.findByLabelText("Length in minutes");
    await userEvent.clear(length);
    await userEvent.type(length, "10");
    const easy = screen.getByLabelText("Easy");
    await userEvent.clear(easy);
    await userEvent.type(easy, "30");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(length).toBeInvalid();
    expect(length).toHaveAccessibleDescription("Use 15 to 180 minutes.");
    expect(
      screen.getByRole("group", { name: "Mix of difficulty (%)" }),
    ).toHaveAccessibleDescription("The mix must add up to 100. It's 110 now.");
    expect(screen.getByRole("status")).toHaveTextContent(
      "Some settings need another look before they can be saved.",
    );
    expect(interviewsApi.saveInterviewDefaults).not.toHaveBeenCalled();
  });

  it("offers another try when the settings can't be loaded", async () => {
    vi.mocked(interviewsApi.getInterviewDefaults).mockRejectedValueOnce(new Error("down"));
    renderAdmin(<InterviewSettings />);
    await userEvent.click(await screen.findByRole("button", { name: /try again/i }));
    expect(await screen.findByLabelText("Length in minutes")).toHaveValue(45);
  });
});

describe("Candidate feedback settings", () => {
  it("lets the organisation switch a part on", async () => {
    vi.mocked(reportsApi.getFeedbackSettings).mockResolvedValue({
      completion: true,
      general_feedback: false,
      technical_feedback: false,
      coding_feedback: false,
      next_step: true,
    });
    vi.mocked(reportsApi.saveFeedbackSettings).mockImplementation(async (items) => items);
    renderAdmin(<CandidateFeedbackSettings />);
    const general = await screen.findByRole("switch", { name: "General feedback" });
    expect(general).not.toBeChecked();
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    await userEvent.click(general);
    await userEvent.click(save);
    await waitFor(() =>
      expect(reportsApi.saveFeedbackSettings).toHaveBeenCalledWith(
        expect.objectContaining({ general_feedback: true, coding_feedback: false }),
      ),
    );
  });
});

function comparison(overrides: Partial<scoringApi.AgreementComparison> = {}) {
  return {
    interviews: 12,
    answers: 80,
    enough: true,
    weighted_kappa: 0.71,
    spearman: 0.8,
    mean_difference: null,
    mean_abs_diff: 0.62,
    within_one: 0.84,
    meets_target: true,
    by_dimension: {},
    ...overrides,
  } satisfies scoringApi.AgreementComparison;
}

const REPORT: scoringApi.AgreementReport = {
  minimum: { interviews: 10, answers: 50 },
  target_kappa: 0.6,
  interviews: 14,
  scored_by_two: 12,
  reviewers: 3,
  open_sheets: 1,
  human_human: comparison({
    by_dimension: {
      correctness: {
        answers: 80,
        weighted_kappa: 0.75,
        spearman: null,
        mean_difference: null,
        mean_abs_diff: null,
        within_one: null,
      },
    },
  }),
  human_ai: comparison({ weighted_kappa: 0.52, meets_target: false, mean_difference: 0.4 }),
  ai_as_close_as_people: false,
};

describe("Scoring checks", () => {
  beforeEach(() => {
    vi.mocked(evaluationApi.getCalibration).mockResolvedValue({
      pairs: 40,
      questions: 6,
      reviewers: 3,
      overall: {
        n: 40,
        spearman: 0.81,
        weighted_kappa: 0.72,
        mean_abs_diff: 0.9,
        within_one: 0.75,
      },
      by_dimension: {},
      bias: 0.35,
    });
  });

  it("keeps the scores given with the AI's in view apart, and says they tell less", async () => {
    vi.mocked(scoringApi.getAgreement).mockResolvedValue(REPORT);
    renderAdmin(<ScoringAgreement />);
    expect(await screen.findByText("Moderate agreement")).toBeInTheDocument();
    expect(screen.getByText("+0.35")).toBeInTheDocument();
    expect(screen.getByText(/40 scores from 3 reviewers on 6 questions/)).toBeInTheDocument();
    expect(screen.getByText(/They may have seen the AI's scores/)).toBeInTheDocument();
  });

  it("compares people with each other and with the AI", async () => {
    vi.mocked(scoringApi.getAgreement).mockResolvedValue(REPORT);
    renderAdmin(<ScoringAgreement />);
    const table = await screen.findByRole("table", { name: "How closely the scores agree" });
    const row = within(table).getByRole("row", { name: /^Agreement/ });
    expect(within(row).getByText("0.71 (good)")).toBeInTheDocument();
    expect(within(row).getByText("0.52 (below the target)")).toBeInTheDocument();
    expect(within(table).getByRole("row", { name: /minus the person/ })).toHaveTextContent("+0.40");
    expect(screen.getByText(/less closely than they agree with each other/)).toBeInTheDocument();
    const parts = screen.getByRole("table", { name: "Agreement on each part of the score" });
    expect(within(parts).getByRole("row", { name: /^Correctness/ })).toHaveTextContent("0.75");
  });

  it("gives only the counts while there are too few to say anything", async () => {
    const few = comparison({
      interviews: 2,
      answers: 9,
      enough: false,
      weighted_kappa: null,
      meets_target: null,
      within_one: null,
      mean_abs_diff: null,
    });
    vi.mocked(scoringApi.getAgreement).mockResolvedValue({
      ...REPORT,
      human_human: few,
      human_ai: few,
      ai_as_close_as_people: null,
    });
    renderAdmin(<ScoringAgreement />);
    expect(
      (await screen.findAllByText(/2 of 10 interviews and 9 of 50 answers so far/)).length,
    ).toBe(2);
    expect(screen.queryByRole("table")).toBeNull();
  });
});
