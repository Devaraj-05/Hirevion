import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as evaluationApi from "@/interviews/evaluation-api";
import * as sessionApi from "@/interviews/session-api";
import * as reportsApi from "@/reports/api";
import { EvidenceJumpContext } from "@/review/jump-context";
import { renderAdmin } from "@/test/render";
import { WorthChecking } from "./attention";
import { CandidateFeedback } from "./candidate-feedback";
import { CodingReview } from "./coding-review";
import { EndedNotice } from "./ended";
import { OverallScore } from "./score";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/interviews/evaluation-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/evaluation-api")>()),
  getEvaluation: vi.fn(),
}));
vi.mock("@/interviews/session-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/session-api")>()),
  getTranscript: vi.fn(),
  handleCandidateQuestion: vi.fn(),
}));
vi.mock("@/reports/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/reports/api")>()),
  getCandidateReport: vi.fn(),
  saveCandidateReport: vi.fn(),
  approveCandidateReport: vi.fn(),
  withdrawCandidateReport: vi.fn(),
}));

const evaluated = (body: Partial<evaluationApi.EvaluationBody>) =>
  ({ state: "ready", evaluation: body }) as unknown as Awaited<
    ReturnType<typeof evaluationApi.getEvaluation>
  >;

const said = (question: string, start: number, confidence: number | null) => ({
  id: `s-${start}`,
  speaker: "candidate",
  text: "words",
  question_id: question,
  start_ms: start,
  end_ms: start + 1000,
  confidence,
});

const ASKED = {
  id: "cq-1",
  text: "How big is the team?",
  asked_at: "2026-12-06T04:40:00Z",
  status: "open",
  answer: null,
  handled_by_name: null,
  handled_at: null,
} as sessionApi.CandidateQuestion;

const answer = (integrity: unknown) => ({
  text: "words",
  created_at: "2026-12-06T04:35:00Z",
  integrity,
});

const TRANSCRIPT = {
  segments: [said("q-1", 65_000, 0.95), said("q-1", 80_000, 0.41), said("q-2", 120_000, 0.9)],
  questions: [
    { id: "q-1", text: "What is an index?", answers: [answer(null)] },
    {
      id: "q-2",
      text: "Explain transactions.",
      answers: [
        answer({
          level: "review",
          reasons: [
            { signal: "reading", detail: "Read at an even pace without pauses" },
            { signal: "written", detail: "Worded like a written page" },
          ],
        }),
      ],
    },
    {
      id: "q-3",
      text: "What is a deadlock?",
      answers: [answer({ level: "note", reasons: [{ signal: "delay", detail: "A long pause" }] })],
    },
  ],
  candidate_questions: [ASKED],
} as unknown as sessionApi.Transcript;

beforeEach(() => {
  vi.clearAllMocks();
});

describe("OverallScore", () => {
  it("says there isn't enough to score, with the reason, instead of a number", () => {
    renderAdmin(
      <OverallScore
        of={{ overall_score: null, withheld_reason: "low_coverage", score_hidden: false }}
      />,
    );
    expect(screen.getByText("Not enough to score")).toBeVisible();
    expect(screen.getByText("Too little was covered")).toBeVisible();
  });

  it("hides the score from someone who is scoring by themselves", () => {
    renderAdmin(
      <OverallScore of={{ overall_score: 7.4, withheld_reason: null, score_hidden: true }} />,
    );
    expect(screen.getByText("Hidden until you've scored it")).toBeVisible();
    expect(screen.queryByText("7.4")).toBeNull();
  });
});

describe("EndedNotice", () => {
  it.each([
    ["candidate_unwell", "The candidate didn't feel well."],
    ["candidate_ended", "The candidate asked to stop."],
    ["technical", "It ended because of a technical problem."],
  ] as const)("says why an interview ended early: %s", (reason, words) => {
    renderAdmin(<EndedNotice reason={reason} />);
    expect(screen.getByText(words)).toBeVisible();
  });

  it("says nothing for an interview that ran its course", () => {
    const { container } = renderAdmin(<EndedNotice reason="finished" />);
    expect(container.querySelector("p")).toBeNull();
  });
});

describe("WorthChecking", () => {
  it("lists what a person should look at, each with its moment in the recording", async () => {
    vi.mocked(sessionApi.getTranscript).mockResolvedValue(TRANSCRIPT);
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(
      evaluated({ transcript_confidence: { minimum: 0.6, low: ["q-1"] } }),
    );
    const jump = vi.fn();
    renderAdmin(
      <EvidenceJumpContext.Provider value={jump}>
        <WorthChecking id="iv-1" canManage />
      </EvidenceJumpContext.Provider>,
    );
    expect(await screen.findByText("1 question from the candidate needs a reply")).toBeVisible();
    expect(await screen.findByText("1 answer to listen to")).toBeVisible();
    // From the words speech recognition was least sure of, not from the start of the answer.
    await userEvent.click(
      screen.getByRole("button", { name: "Listen from 1:20: What is an index?" }),
    );
    expect(jump).toHaveBeenCalledWith(80_000);
    expect(screen.getByText("1 answer to read again")).toBeVisible();
    expect(screen.getByText("Worded like a written page")).toBeVisible();
    // One weak sign alone isn't brought up.
    expect(screen.queryByText("What is a deadlock?")).toBeNull();
  });

  it("records what the candidate was told", async () => {
    vi.mocked(sessionApi.getTranscript).mockResolvedValue({ ...TRANSCRIPT, questions: [] });
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(evaluated({}));
    vi.mocked(sessionApi.handleCandidateQuestion).mockResolvedValue({
      ...ASKED,
      status: "answered",
      answer: "Eight people.",
      handled_by_name: "Asha Rao",
      handled_at: "2026-12-07T04:40:00Z",
    });
    renderAdmin(<WorthChecking id="iv-1" canManage />);
    await userEvent.click(
      await screen.findByRole("button", { name: "Mark as handled: How big is the team?" }),
    );
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(
      within(dialog).getByLabelText("What the candidate was told"),
      "Eight people.",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as handled" }));
    await waitFor(() =>
      expect(sessionApi.handleCandidateQuestion).toHaveBeenCalledWith("iv-1", "cq-1", {
        status: "answered",
        answer: "Eight people.",
      }),
    );
    expect(await screen.findByText("1 handled")).toBeVisible();
  });

  it("can't be changed by a reader who doesn't manage interviews, and hides when empty", async () => {
    vi.mocked(sessionApi.getTranscript).mockResolvedValue({ ...TRANSCRIPT, questions: [] });
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(evaluated({}));
    const { unmount } = renderAdmin(<WorthChecking id="iv-1" canManage={false} />);
    expect(await screen.findByText("How big is the team?")).toBeVisible();
    expect(screen.queryByRole("button")).toBeNull();
    unmount();
    vi.mocked(sessionApi.getTranscript).mockResolvedValue({
      ...TRANSCRIPT,
      questions: [],
      candidate_questions: [],
    });
    renderAdmin(<WorthChecking id="iv-1" canManage />);
    await waitFor(() => expect(sessionApi.getTranscript).toHaveBeenCalledTimes(2));
    expect(screen.queryByText("Worth checking")).toBeNull();
  });
});

describe("CodingReview", () => {
  const criterion = (score: number, max: number, extra = {}) => ({
    score,
    raw_score: score,
    supported: true,
    evidence: [{ line: 3, end_line: 3, quote: "seen = set()" }],
    rationale: "Keeps what it has seen in a set.",
    points: (score / 10) * max,
    max_points: max,
    ...extra,
  });

  it("shows the total out of 100, the points of each part, the mistakes and the inputs", async () => {
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(
      evaluated({
        overall_parts: {
          coding_counted: true,
          coding_weight: 30,
        } as unknown as NonNullable<evaluationApi.EvaluationBody["overall_parts"]>,
        coding: {
          status: "scored",
          score: 7.2,
          points: 72,
          questions: [
            {
              question_id: "q-9",
              skill: "Python",
              language: "python",
              submission_id: "sub-1",
              source: "submitted",
              status: "scored",
              score: 7.2,
              points: 72,
              verdict: {
                result: "partially_correct",
                basis: "tests",
                code: "some_failed",
                reason: "It passes 3 of 4 tests.",
                rule: "coding-verdict-v1",
              },
              tests: {
                status: "ran",
                passed: 3,
                total: 4,
                cases: [
                  { name: "The example", kind: "visible", status: "passed", args: "[[1, 1]]" },
                  {
                    name: "Nothing in the list",
                    kind: "edge",
                    status: "error",
                    args: "[[]]",
                    expected: "null",
                    error: "IndexError: list index out of range",
                  },
                ],
              },
              approach: {
                used: "a set of what was seen",
                match: "Remember what was seen",
                valid: true,
                note: "",
              },
              accepted_approaches: [
                {
                  name: "Remember what was seen",
                  how: "Walk once and keep each number in a set.",
                  time: "O(n)",
                  space: "O(n)",
                },
                {
                  name: "Sort first",
                  how: "Sort, then compare neighbours.",
                  time: "O(n log n)",
                  space: "O(1)",
                },
              ],
              requires: "Return the first repeated number.",
              criteria: {
                correctness: criterion(8, 35),
                time_complexity: criterion(9, 10, { estimate: "O(n)" }),
              },
              summary: "Works for ordinary lists.",
              defects: [
                {
                  line: 5,
                  end_line: 6,
                  quote: "return nums[0]",
                  problem: "Fails on an empty list.",
                  breaks: "edge",
                },
              ],
              traces: [
                {
                  input: "[]",
                  edge_case: true,
                  steps: "The loop is skipped.",
                  expected: "None",
                  actual: "IndexError",
                  correct: false,
                },
              ],
              edge_cases_missed: ["An empty list"],
              flags: [],
              unsupported: [],
              model: "mock",
            },
          ],
        } as unknown as evaluationApi.EvaluationBody["coding"],
      }),
    );
    renderAdmin(<CodingReview id="iv-1" />);
    expect(await screen.findByText("out of 100")).toBeVisible();
    expect(screen.getByText(/It's 30% of the overall score/)).toBeVisible();
    // The verdict and its reason come before the marks (Q14).
    const verdict = screen.getByText("Partially correct");
    expect(verdict.parentElement).toHaveTextContent("It passes 3 of 4 tests.");
    expect(
      verdict.compareDocumentPosition(screen.getByText("out of 100")) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // How it did on each test, the failed ones first (Q79).
    expect(screen.getByText(/The code was run on the question's tests/)).toBeVisible();
    const tests = within(screen.getByRole("table", { name: "How the code did on each test" }));
    const [, failed] = tests.getAllByRole("row");
    expect(failed).toHaveTextContent("Nothing in the list");
    expect(failed).toHaveTextContent("Gave IndexError: list index out of range");
    // The accepted approaches with their complexity, and the one this code follows (Q13).
    expect(screen.getByText(/It's the accepted approach “Remember what was seen”/)).toBeVisible();
    expect(screen.getByText("Time O(n log n), memory O(1)")).toBeVisible();
    const row = screen.getByRole("row", { name: /Correctness/ });
    expect(row).toHaveTextContent("28 of 35");
    expect(row).toHaveTextContent("Line 3:");
    expect(screen.getByRole("row", { name: /Speed/ })).toHaveTextContent("About O(n)");
    expect(screen.getByRole("row", { name: /Total/ })).toHaveTextContent("72 of 100");
    expect(screen.getByText("Only unusual inputs go wrong")).toBeVisible();
    await userEvent.click(screen.getByText("1 input followed through the code"));
    expect(screen.getByText("Should give None. Gives IndexError.")).toBeVisible();
  });

  it("says that code which wasn't run was only read, and that it isn't the candidate's fault", async () => {
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(
      evaluated({
        coding: {
          status: "scored",
          score: 8,
          points: 80,
          questions: [
            {
              question_id: "q-9",
              skill: "Python",
              language: "python",
              source: "submitted",
              status: "scored",
              score: 8,
              points: 80,
              verdict: {
                result: "correct",
                basis: "reading",
                code: "reads_right",
                reason: "",
                rule: "coding-verdict-v1",
              },
              tests: { status: "not_run", reason: "runner_away" },
              criteria: { correctness: criterion(8, 35) },
              summary: "",
              edge_cases_missed: [],
              flags: ["coding_not_run"],
              unsupported: [],
            },
          ],
        } as unknown as evaluationApi.EvaluationBody["coding"],
      }),
    );
    renderAdmin(<CodingReview id="iv-1" />);
    expect(await screen.findByText("Correct")).toBeVisible();
    expect(screen.getByText("It wasn't run. Read closely, it solves the task.")).toBeVisible();
    expect(screen.getByText(/The code was read, not run/)).toBeVisible();
    expect(screen.getByText(/That says nothing about the candidate/)).toBeVisible();
  });

  it("says when nothing was written, and when the coding question wasn't reached", async () => {
    vi.mocked(evaluationApi.getEvaluation).mockResolvedValue(
      evaluated({
        coding: {
          status: "not_asked",
          score: null,
          questions: [],
        } as unknown as evaluationApi.EvaluationBody["coding"],
      }),
    );
    renderAdmin(<CodingReview id="iv-1" />);
    expect(await screen.findByText("The coding question wasn't reached.")).toBeVisible();
  });
});

describe("CandidateFeedback", () => {
  const item = (
    key: string,
    title: string,
    extra: Partial<reportsApi.CandidateReportItem> = {},
  ): reportsApi.CandidateReportItem => ({
    key,
    title,
    text: `${title} words`,
    include: false,
    allowed: true,
    suggested: `${title} words`,
    warnings: [],
    ...extra,
  });
  const REPORT: reportsApi.CandidateReport = {
    interview_id: "iv-1",
    status: "draft",
    ready: true,
    items: [
      item("completion", "Your interview", { include: true }),
      item("technical_feedback", "Technical feedback"),
      item("coding_feedback", "Coding feedback", { allowed: false }),
    ],
    preview: [{ key: "completion", title: "Your interview", text: "Your interview words" }],
    can_release: true,
    released: [],
    approved_by: null,
    approved_by_name: null,
    approved_at: null,
    withdrawn_at: null,
    withdrawn_reason: null,
  };

  it("previews the parts that are on, and shares only after they're confirmed", async () => {
    // Nothing is stored yet: saving makes it a draft, and must not take the question away.
    vi.mocked(reportsApi.getCandidateReport).mockResolvedValue({ ...REPORT, status: "none" });
    const edited: reportsApi.CandidateReport = {
      ...REPORT,
      items: REPORT.items.map((one) =>
        one.key === "technical_feedback"
          ? { ...one, include: true, text: "Good on indexes. 8 of 10.", warnings: ["score"] }
          : one,
      ),
      preview: [
        ...(REPORT.preview ?? []),
        {
          key: "technical_feedback",
          title: "Technical feedback",
          text: "Good on indexes. 8 of 10.",
        },
      ],
    };
    vi.mocked(reportsApi.saveCandidateReport).mockResolvedValue(edited);
    vi.mocked(reportsApi.approveCandidateReport).mockResolvedValue({
      ...edited,
      status: "released",
      released: edited.preview ?? [],
      approved_by_name: "Asha Rao",
      approved_at: "2026-12-07T04:40:00Z",
    });
    renderAdmin(<CandidateFeedback id="iv-1" name="Ravi Kumar" canRelease />);
    const switches = await screen.findAllByRole("switch");
    expect(switches[2]).toBeDisabled();
    await userEvent.click(switches[1] as HTMLElement);
    const words = screen.getAllByRole("textbox")[1] as HTMLElement;
    await userEvent.clear(words);
    await userEvent.type(words, "Good on indexes. 8 of 10.");
    await userEvent.click(screen.getByRole("button", { name: "Approve and share…" }));
    const dialog = await screen.findByRole("dialog", { name: "Share this with Ravi Kumar?" });
    expect(reportsApi.saveCandidateReport).toHaveBeenCalledWith("iv-1", {
      completion: { text: "Your interview words", include: true },
      technical_feedback: { text: "Good on indexes. 8 of 10.", include: true },
      coding_feedback: { text: "Coding feedback words", include: false },
    });
    expect(reportsApi.approveCandidateReport).not.toHaveBeenCalled();
    expect(within(dialog).getByText("Good on indexes. 8 of 10.")).toBeVisible();
    expect(within(dialog).getByText(/This mentions a score/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Approve and share" }));
    expect(await screen.findByText("What Ravi Kumar can read")).toBeVisible();
    expect(screen.getByText(/Approved by Asha Rao/)).toBeVisible();
  });

  it("withdraws shared feedback with a reason", async () => {
    vi.mocked(reportsApi.getCandidateReport).mockResolvedValue({
      ...REPORT,
      status: "released",
      released: REPORT.preview ?? [],
      approved_by_name: "Asha Rao",
      approved_at: "2026-12-07T04:40:00Z",
    });
    vi.mocked(reportsApi.withdrawCandidateReport).mockResolvedValue({
      ...REPORT,
      status: "withdrawn",
      withdrawn_reason: "Wrong person",
      withdrawn_at: "2026-12-07T05:00:00Z",
    });
    renderAdmin(<CandidateFeedback id="iv-1" name="Ravi Kumar" canRelease />);
    await userEvent.click(await screen.findByRole("button", { name: "Withdraw…" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Withdraw feedback" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox"), "Wrong person");
    await userEvent.click(confirm);
    expect(await screen.findByText("This was withdrawn: Wrong person")).toBeVisible();
    expect(reportsApi.withdrawCandidateReport).toHaveBeenCalledWith("iv-1", "Wrong person");
  });

  it("is read-only without the permission to share", async () => {
    vi.mocked(reportsApi.getCandidateReport).mockResolvedValue(REPORT);
    renderAdmin(<CandidateFeedback id="iv-1" name="Ravi Kumar" canRelease={false} />);
    expect(
      await screen.findByText(
        "Only a recruiter with permission to share feedback can change this.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve and share…" })).toBeNull();
    for (const one of screen.getAllByRole("switch")) expect(one).toBeDisabled();
  });
});
