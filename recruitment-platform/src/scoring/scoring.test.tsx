import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as evaluationApi from "@/interviews/evaluation-api";
import * as jobsApi from "@/jobs/api";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { BlindForm } from "./blind-form";
import { ScoreSheets } from "./score-sheets";
import { WaitingForMyScores } from "./waiting";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getMyScoreSheet: vi.fn(),
  submitMyScoreSheet: vi.fn(),
  cancelScoreSheet: vi.fn(),
  listScoreSheets: vi.fn(),
  openScoreSheet: vi.fn(),
  listWaitingSheets: vi.fn(),
}));
vi.mock("@/interviews/evaluation-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/evaluation-api")>()),
  saveMyScores: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  getJobChoices: vi.fn(),
}));

const STATUS = {
  id: "sh-1",
  interview_id: "iv-1",
  reviewer_id: "u-2",
  reviewer_name: "Meera Iyer",
  status: "open",
  created_at: "2026-12-07T04:00:00Z",
  submitted_at: null,
} as api.SheetStatus;

const SHEET = {
  ...STATUS,
  dimensions: ["correctness", "completeness"],
  questions: [
    {
      question_id: "q-1",
      kind: "technical",
      skill: "SQL",
      difficulty: "medium",
      text: "What is an index?",
      answer: "It speeds up reads and slows down writes.",
      expected_concepts: ["Faster reads", "Cost on writes"],
      parent_question: null,
    },
  ],
  scores: [],
  missing: ["q-1"],
} as unknown as api.ScoreSheet;

beforeEach(() => {
  vi.clearAllMocks();
});

describe("BlindForm", () => {
  it("shows the answer without any other score, and sends once each answer has one", async () => {
    vi.mocked(api.getMyScoreSheet).mockResolvedValue(SHEET);
    vi.mocked(evaluationApi.saveMyScores).mockImplementation(
      async (_id, question, dimensions, note) =>
        ({ question_id: question, dimensions, note }) as unknown as Awaited<
          ReturnType<typeof evaluationApi.saveMyScores>
        >,
    );
    vi.mocked(api.submitMyScoreSheet).mockResolvedValue({ ...SHEET, status: "submitted" });
    renderAdmin(<BlindForm id="iv-1" />);
    expect(await screen.findByText("It speeds up reads and slows down writes.")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("0 of 1 answers scored");
    const send = screen.getByRole("button", { name: "Send my scores…" });
    expect(send).toBeDisabled();

    const [first] = screen.getAllByRole("textbox");
    await userEvent.type(first as HTMLElement, "11");
    expect(screen.getByRole("button", { name: "Save scores" })).toBeDisabled();
    await userEvent.clear(first as HTMLElement);
    await userEvent.type(first as HTMLElement, "7");
    await userEvent.click(screen.getByRole("button", { name: "Save scores" }));
    await waitFor(() => expect(evaluationApi.saveMyScores).toHaveBeenCalledTimes(1));
    expect(vi.mocked(evaluationApi.saveMyScores).mock.calls[0]?.[1]).toBe("q-1");
    await waitFor(() => expect(send).toBeEnabled());

    await userEvent.click(send);
    const dialog = await screen.findByRole("dialog", { name: "Send your scores?" });
    expect(api.submitMyScoreSheet).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Send my scores" }));
    await waitFor(() => expect(api.submitMyScoreSheet).toHaveBeenCalledWith("iv-1"));
  });

  it("lets the person stop, after saying that their scores are deleted", async () => {
    vi.mocked(api.getMyScoreSheet).mockResolvedValue(SHEET);
    renderAdmin(<BlindForm id="iv-1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Stop scoring…" }));
    const dialog = await screen.findByRole("dialog", { name: "Stop scoring this interview?" });
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Stop and delete my scores" }),
    );
    await waitFor(() => expect(api.cancelScoreSheet).toHaveBeenCalledWith("iv-1", "sh-1"));
  });
});

describe("ScoreSheets", () => {
  it("asks a colleague who hasn't been asked yet, and shows who is done without scores", async () => {
    vi.mocked(api.listScoreSheets).mockResolvedValue({ items: [STATUS], can_ask: true });
    vi.mocked(jobsApi.getJobChoices).mockResolvedValue({
      departments: [],
      teams: [],
      templates: [],
      people: [
        { id: "u-2", name: "Meera Iyer" },
        { id: "u-3", name: "Vikram Shah" },
      ],
    } as unknown as Awaited<ReturnType<typeof jobsApi.getJobChoices>>);
    vi.mocked(api.openScoreSheet).mockResolvedValue({
      ...STATUS,
      id: "sh-2",
      reviewer_id: "u-3",
      reviewer_name: "Vikram Shah",
    });
    renderAdmin(<ScoreSheets id="iv-1" canChoose />);
    expect(await screen.findByText("Meera Iyer")).toBeVisible();
    expect(screen.getByText("Scoring")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Ask someone…" }));
    const dialog = await screen.findByRole("dialog");
    const person = await within(dialog).findByLabelText("Person");
    await waitFor(() => expect(person).toBeEnabled());
    expect(within(person).queryByRole("option", { name: "Meera Iyer" })).toBeNull();
    await userEvent.selectOptions(person, "u-3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Ask to score" }));
    await waitFor(() => expect(api.openScoreSheet).toHaveBeenCalledWith("iv-1", "u-3"));
  });

  it("shows nothing when nobody was asked and the reader can't ask", async () => {
    vi.mocked(api.listScoreSheets).mockResolvedValue({ items: [], can_ask: false });
    renderAdmin(<ScoreSheets id="iv-1" canChoose />);
    await waitFor(() => expect(api.listScoreSheets).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText("Scored by people")).toBeNull());
  });
});

describe("WaitingForMyScores", () => {
  it("links the interviews that wait for the reader's scores", async () => {
    vi.mocked(api.listWaitingSheets).mockResolvedValue([
      {
        id: "sh-1",
        interview_id: "iv-1",
        reference: "IV-0001",
        candidate_name: "Ravi Kumar",
        job_title: "Backend Engineer",
        requested_by_name: "Asha Rao",
        created_at: "2026-12-07T04:00:00Z",
      },
    ]);
    renderAdmin(<WaitingForMyScores />);
    expect(await screen.findByRole("link", { name: "Ravi Kumar" })).toHaveAttribute(
      "href",
      "/evaluation?interview=iv-1",
    );
    expect(screen.getByText("asked by Asha Rao")).toBeVisible();
  });
});
