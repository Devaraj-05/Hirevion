import { ApiProblem } from "@hirevion/api-client";
import { toast } from "@hirevion/ui";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as library from "@/questions/api";
import { renderAdmin } from "@/test/render";
import * as interviews from "../assigned-api";
import { InterviewQuestions } from "./interview-questions";
import * as api from "./plan-api";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@hirevion/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@hirevion/ui")>()),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("../assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../assigned-api")>()),
  getInterview: vi.fn(),
}));
vi.mock("@/questions/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/questions/api")>()),
  listQuestions: vi.fn(),
}));
vi.mock("./plan-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./plan-api")>()),
  getQuestionPlan: vi.fn(),
  editQuestion: vi.fn(),
  replaceQuestion: vi.fn(),
  removeQuestion: vi.fn(),
  addQuestion: vi.fn(),
  orderQuestions: vi.fn(),
  approveQuestions: vi.fn(),
  askForQuestionsAgain: vi.fn(),
}));

function question(overrides: Partial<api.PlannedQuestion> = {}): api.PlannedQuestion {
  return {
    key: "g:1",
    skill: "PostgreSQL",
    difficulty: "medium",
    type: "technical",
    text: "How do you find out why a query is slow?",
    concept: "query plans",
    source: "generated",
    reason: { code: "job", message: "Written for this job" },
    quote: null,
    expected_concepts: ["the query plan", "statistics"],
    follow_ups: [{ when: "weak", prompt: "What does EXPLAIN show?" }],
    languages: [],
    checked: "full",
    warnings: [],
    edited: false,
    added: false,
    ...overrides,
  };
}

const FIRST = question();
const SECOND = question({
  key: "r:2",
  text: "What did you change in the billing service?",
  source: "resume",
  reason: { code: "resume", message: "Asks about the resume" },
  quote: "Rebuilt the billing service",
});
const PYTHON = question({ key: "g:3", skill: "Python", text: "When would you use a generator?" });

function plan(overrides: Partial<api.QuestionPlan> = {}): api.QuestionPlan {
  return {
    status: "ready",
    version: 3,
    questions: [FIRST, SECOND, PYTHON],
    pinned: [],
    skills: ["PostgreSQL", "Python"],
    approval: "waiting",
    approved_by: null,
    approved_at: null,
    invitation_waits: true,
    can_edit: true,
    ...overrides,
  };
}

const INTERVIEW = {
  id: "iv-1",
  status: "scheduled",
  candidate: { id: "c-1", name: "Asha Rao" },
  job_title: "Backend Engineer",
  starts_at: "2026-12-28T04:30:00Z",
  expires_at: "2026-12-30T04:30:00Z",
} as interviews.Interview;

const show = (canPick = true) =>
  renderAdmin(<InterviewQuestions id="iv-1" access={{ library: canPick }} />);

function problem(code: string, status = 409) {
  return new ApiProblem({ type: "about:blank", title: code, status, code, detail: "" });
}

const itemOf = async (text: string) => {
  const found = (await screen.findByText(text)).closest("li");
  if (!found) throw new Error(`no question ${text}`);
  return found;
};

async function choose(text: string, action: string) {
  const item = await itemOf(text);
  await userEvent.click(within(item).getByRole("button", { name: `Actions for: ${text}` }));
  await userEvent.click(await screen.findByRole("menuitem", { name: action }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(interviews.getInterview).mockResolvedValue(INTERVIEW);
  vi.mocked(api.getQuestionPlan).mockResolvedValue(plan());
});

describe("An interview's questions", () => {
  it("shows them under their skills with why each is there", async () => {
    show();
    expect(
      await screen.findByRole("heading", { level: 1, name: "Questions for Asha Rao" }),
    ).toBeInTheDocument();
    const group = screen.getByRole("region", { name: "PostgreSQL" });
    expect(within(group).getAllByRole("listitem").length).toBeGreaterThanOrEqual(2);
    expect(within(group).getByText("Written for this job, for PostgreSQL.")).toBeInTheDocument();
    expect(within(group).getByText("Asks about something the resume says.")).toBeInTheDocument();
    expect(within(group).getByText(/Rebuilt the billing service/)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Python" })).toBeInTheDocument();
    expect(screen.getByText("These questions need approval")).toBeInTheDocument();
    expect(screen.getByText("The invitation goes out once they're approved.")).toBeInTheDocument();
  });

  it("approves the version on the screen, and says who approved", async () => {
    vi.mocked(api.approveQuestions).mockResolvedValue(
      plan({
        approval: "approved",
        invitation_waits: false,
        approved_by: { id: "u-1", name: "Meera Iyer" },
        approved_at: "2026-12-22T06:00:00Z",
      }),
    );
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Approve questions" }));
    await waitFor(() => expect(api.approveQuestions).toHaveBeenCalledWith("iv-1", 3));
    expect(await screen.findByText(/^Approved by Meera Iyer on/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve questions" })).toBeNull();
    expect(toast.success).toHaveBeenCalledWith(
      "Questions approved. The invitation is on its way.",
      {},
    );
  });

  it("sends only what was changed, and shows the advice that comes back", async () => {
    vi.mocked(api.editQuestion).mockResolvedValue(
      plan({
        version: 4,
        questions: [
          question({
            text: "Is a query plan useful?",
            edited: true,
            warnings: [{ code: "yes_no", message: "yes or no" }],
          }),
          SECOND,
          PYTHON,
        ],
      }),
    );
    show();
    await choose(FIRST.text, "Edit…");
    const dialog = await screen.findByRole("dialog", { name: "Edit the question" });
    const text = within(dialog).getByLabelText("Question");
    const save = within(dialog).getByRole("button", { name: "Save question" });
    expect(save).toBeDisabled();
    await userEvent.clear(text);
    expect(text).toHaveAccessibleDescription("Write the question.");
    await userEvent.type(text, "Is a query plan useful?");
    await userEvent.click(save);
    await waitFor(() =>
      expect(api.editQuestion).toHaveBeenCalledWith("iv-1", "g:1", {
        version: 3,
        text: "Is a query plan useful?",
      }),
    );
    const item = await itemOf("Is a query plan useful?");
    expect(within(item).getByText("Edited")).toBeInTheDocument();
    expect(
      within(item).getByText("It can be answered with yes or no. Ask how, why or what instead."),
    ).toBeInTheDocument();
  });

  it("moves a question with the keyboard and says where it is now", async () => {
    vi.mocked(api.orderQuestions).mockResolvedValue(
      plan({ version: 4, questions: [SECOND, FIRST, PYTHON] }),
    );
    show();
    const up = await screen.findByRole("button", { name: `Move up: ${FIRST.text}` });
    expect(up).toBeDisabled();
    screen.getByRole("button", { name: `Move down: ${FIRST.text}` }).focus();
    await userEvent.keyboard("{Enter}");
    await waitFor(() =>
      expect(api.orderQuestions).toHaveBeenCalledWith("iv-1", {
        version: 3,
        skill: "PostgreSQL",
        keys: ["r:2", "g:1"],
      }),
    );
    expect(await screen.findByText("Moved to place 2 of 2")).toBeInTheDocument();
  });

  it("replaces one with a new question, saying one is being written", async () => {
    let answer: (value: api.QuestionPlan) => void = () => {};
    vi.mocked(api.replaceQuestion).mockReturnValue(
      new Promise((resolve) => {
        answer = resolve;
      }),
    );
    show();
    await choose(FIRST.text, "Replace with a new one");
    expect(await screen.findByText(/Another question is being written/)).toBeInTheDocument();
    expect(api.replaceQuestion).toHaveBeenCalledWith("iv-1", "g:1", 3, null);
    answer(plan({ version: 4, questions: [question({ key: "g:9", text: "New one?" }), SECOND] }));
    expect(await screen.findByText("New one?")).toBeInTheDocument();
  });

  it("puts an approved library question in its place", async () => {
    vi.mocked(library.listQuestions).mockResolvedValue({
      items: [
        {
          id: "lq-1",
          text: "How does an index speed up a query?",
          difficulty: "easy",
          type: "technical",
        } as library.Question,
      ],
      next_cursor: null,
    });
    vi.mocked(api.replaceQuestion).mockResolvedValue(plan({ version: 4 }));
    show();
    await choose(FIRST.text, "Replace from the library…");
    const dialog = await screen.findByRole("dialog", { name: "Replace this question" });
    await userEvent.click(
      await within(dialog).findByRole("radio", { name: /How does an index speed up a query/ }),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this question" }));
    await waitFor(() => expect(api.replaceQuestion).toHaveBeenCalledWith("iv-1", "g:1", 3, "lq-1"));
    expect(library.listQuestions).toHaveBeenCalledWith(
      expect.objectContaining({ status: "approved", skill: "PostgreSQL" }),
    );
  });

  it("asks before removing one, and says why it can't be when a skill needs it", async () => {
    vi.mocked(api.removeQuestion).mockRejectedValue(problem("last-question", 422));
    show();
    await choose(PYTHON.text, "Remove…");
    const dialog = await screen.findByRole("dialog", { name: "Remove this question?" });
    expect(within(dialog).getByText(PYTHON.text)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove question" }));
    await waitFor(() => expect(api.removeQuestion).toHaveBeenCalledWith("iv-1", "g:3", 3));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/keeps at least one/), {}),
    );
  });

  it("adds a question the recruiter writes", async () => {
    vi.mocked(api.addQuestion).mockResolvedValue(plan({ version: 4 }));
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Add a question…" }));
    const dialog = await screen.findByRole("dialog", { name: "Add a question" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Skill"), "Python");
    await userEvent.selectOptions(within(dialog).getByLabelText("Level"), "hard");
    await userEvent.type(within(dialog).getByLabelText("Question"), "How does asyncio help?");
    await userEvent.type(
      within(dialog).getByLabelText("What a strong answer covers"),
      "the event loop{Enter}waiting on input",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Add question" }));
    await waitFor(() =>
      expect(api.addQuestion).toHaveBeenCalledWith(
        "iv-1",
        expect.objectContaining({
          version: 3,
          skill: "Python",
          difficulty: "hard",
          text: "How does asyncio help?",
          expected_concepts: ["the event loop", "waiting on input"],
        }),
        expect.any(String),
      ),
    );
  });

  it("shows the newest questions when someone changed them meanwhile", async () => {
    vi.mocked(api.approveQuestions).mockRejectedValue(problem("plan-changed"));
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Approve questions" }));
    await waitFor(() => expect(api.getQuestionPlan).toHaveBeenCalledTimes(2));
    expect(toast.error).toHaveBeenCalledWith(expect.stringMatching(/Someone changed/), {});
  });

  it("refuses politely once the interview has started", async () => {
    vi.mocked(interviews.getInterview).mockResolvedValue({ ...INTERVIEW, status: "in_progress" });
    vi.mocked(api.getQuestionPlan).mockResolvedValue(
      plan({ can_edit: false, approval: "not_needed", invitation_waits: false }),
    );
    show();
    expect(await screen.findByText(/no longer waiting to start/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Actions for/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add a question…" })).toBeNull();
    expect(screen.getByText(FIRST.text)).toBeInTheDocument();
  });

  it("says they are being prepared, and offers another try when that failed", async () => {
    vi.mocked(api.getQuestionPlan).mockResolvedValue(
      plan({ status: "pending", questions: [], can_edit: false }),
    );
    const first = show();
    expect(await screen.findByText(/are being written from the job/)).toBeInTheDocument();
    first.unmount();
    vi.mocked(api.getQuestionPlan).mockResolvedValue(
      plan({ status: "failed", questions: [], can_edit: false }),
    );
    vi.mocked(api.askForQuestionsAgain).mockResolvedValue(
      plan({ status: "pending", questions: [], can_edit: false }),
    );
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Prepare them again" }));
    await waitFor(() => expect(api.askForQuestionsAgain).toHaveBeenCalledWith("iv-1"));
    expect(await screen.findByText(/are being written from the job/)).toBeInTheDocument();
  });

  it("says so when the interview isn't there, and retries another failure", async () => {
    vi.mocked(interviews.getInterview).mockRejectedValue(problem("interview-not-found", 404));
    const first = show();
    expect(await screen.findByText("This interview isn't available")).toBeInTheDocument();
    first.unmount();
    vi.mocked(interviews.getInterview).mockResolvedValue(INTERVIEW);
    vi.mocked(api.getQuestionPlan).mockRejectedValueOnce(problem("internal", 500));
    show();
    await userEvent.click(await screen.findByRole("button", { name: /try again/i }));
    expect(await screen.findByText(FIRST.text)).toBeInTheDocument();
  });
});
