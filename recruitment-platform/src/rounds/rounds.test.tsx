import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as jobs from "@/jobs/api";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { CandidateRounds } from "./candidate-rounds";
import { MoveDialog } from "./move-dialog";
import { RoundsTab } from "./rounds-tab";

vi.setConfig({ testTimeout: 15_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getJobRounds: vi.fn(),
  saveJobRounds: vi.fn(),
  moveToRound: vi.fn(),
  getApplicationRounds: vi.fn(),
  addRoundNote: vi.fn(),
}));
vi.mock("@/jobs/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/jobs/api")>()),
  getJobChoices: vi.fn(),
}));

const round = (over: Partial<api.RoundItem> & { id: string; name: string }): api.RoundItem => ({
  position: 1,
  kind: "live_interview",
  owner_id: null,
  owner_name: null,
  instructions: "",
  interview_template_id: null,
  interview_template_name: null,
  waiting: 0,
  decided: 0,
  archived: false,
  ...over,
});
const FIRST = round({ id: "r-1", name: "Round 1", kind: "ai_interview", waiting: 4, decided: 1 });
const SECOND = round({ id: "r-2", name: "Round 2", position: 2, owner_name: "Meera Iyer" });
const HR = round({ id: "r-3", name: "HR", position: 3, kind: "hr" });
const some = (over: Partial<api.JobRounds> = {}): api.JobRounds => ({
  rounds: [FIRST, SECOND, HR],
  archived: [],
  unplaced: 0,
  suggested: [],
  ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(jobs.getJobChoices).mockResolvedValue({
    departments: [],
    teams: [],
    people: [{ id: "u-1", name: "Meera Iyer" }],
    interview_templates: [{ id: "t-1", name: "Backend, first talk" }],
  });
});

describe("RoundsTab", () => {
  it("lists the rounds in order with who runs them and how many stand in each", async () => {
    vi.mocked(api.getJobRounds).mockResolvedValue(some({ unplaced: 2 }));
    renderAdmin(<RoundsTab jobId="j-1" canEdit={false} canViewCandidates />);
    const items = within(await screen.findByRole("list")).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining("Round 1"),
      expect.stringContaining("Round 2"),
      expect.stringContaining("HR"),
    ]);
    expect(
      within(items[0] as HTMLElement).getByRole("link", { name: "4 waiting" }),
    ).toHaveAttribute("href", "/jobs/j-1?tab=ranking&round=r-1");
    expect(items[0]).toHaveTextContent("1 decided");
    expect(items[1]).toHaveTextContent("Run by Meera Iyer");
    expect(screen.getByRole("link", { name: "2 candidates" })).toHaveAttribute(
      "href",
      "/jobs/j-1?tab=ranking&round=none",
    );
    expect(screen.queryByRole("button", { name: "Edit rounds" })).not.toBeInTheDocument();
  });

  it("offers rounds to start from, and saves them reordered, renamed and added to", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJobRounds).mockResolvedValue(
      some({
        rounds: [],
        suggested: [
          { name: "Round 1", kind: "ai_interview", instructions: "" },
          { name: "HR", kind: "hr", instructions: "" },
        ],
      }),
    );
    vi.mocked(api.saveJobRounds).mockResolvedValue(some());
    renderAdmin(<RoundsTab jobId="j-1" canEdit canViewCandidates />);
    expect(await screen.findByText(/Start from Round 1, HR/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Set up rounds" }));

    // With the keyboard: HR moves up, and focus stays with it.
    const up = await screen.findByRole("button", { name: "Move HR up" });
    up.focus();
    await user.keyboard("{Enter}");
    const names = () =>
      screen
        .getAllByRole("textbox", { name: "Name" })
        .map((box) => (box as HTMLInputElement).value);
    expect(names()).toEqual(["HR", "Round 1"]);
    expect(screen.getByText("HR is now number 1")).toBeInTheDocument();
    expect(document.activeElement?.closest("li")).toHaveAccessibleName("HR");

    await user.click(screen.getByRole("button", { name: "Add a round" }));
    expect(screen.getAllByRole("textbox", { name: "Name" })[2]).toHaveFocus();
    // A round without a name is said to need one, and nothing is sent.
    await user.click(screen.getByRole("button", { name: "Save rounds" }));
    expect(screen.getByText("Give the round a name")).toBeInTheDocument();
    expect(screen.getAllByRole("textbox", { name: "Name" })[2]).toHaveFocus();
    await user.keyboard("round 1");
    expect(screen.getByText("Another round has this name")).toBeInTheDocument();
    expect(api.saveJobRounds).not.toHaveBeenCalled();
    await user.clear(screen.getAllByRole("textbox", { name: "Name" })[2] as HTMLElement);
    await user.keyboard("Panel");
    const last = screen.getByRole("listitem", { name: "Panel" });
    await user.selectOptions(within(last).getByLabelText("Run by"), "Meera Iyer");
    const ai = screen.getByRole("listitem", { name: "Round 1" });
    await user.selectOptions(
      within(ai).getByLabelText("Interview template"),
      "Backend, first talk",
    );
    await user.click(screen.getByRole("button", { name: "Save rounds" }));
    await waitFor(() =>
      expect(api.saveJobRounds).toHaveBeenCalledWith("j-1", [
        { name: "HR", kind: "hr", instructions: "", owner_id: null, interview_template_id: null },
        {
          name: "Round 1",
          kind: "ai_interview",
          instructions: "",
          owner_id: null,
          interview_template_id: "t-1",
        },
        {
          name: "Panel",
          kind: "live_interview",
          instructions: "",
          owner_id: "u-1",
          interview_template_id: null,
        },
      ]),
    );
    expect(await screen.findByRole("button", { name: "Edit rounds" })).toBeInTheDocument();
  });

  it("says why a round people wait in can't be removed, and keeps what was typed", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getJobRounds).mockResolvedValue(some());
    vi.mocked(api.saveJobRounds).mockRejectedValue(
      new ApiProblem({ type: "about:blank", title: "x", status: 409, code: "round-in-use" }),
    );
    renderAdmin(<RoundsTab jobId="j-1" canEdit canViewCandidates />);
    await user.click(await screen.findByRole("button", { name: "Edit rounds" }));
    await user.click(await screen.findByRole("button", { name: "Remove Round 1" }));
    await user.click(screen.getByRole("button", { name: "Save rounds" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Candidates still wait in a round");
    expect(screen.getAllByRole("textbox", { name: "Name" })).toHaveLength(2);
  });
});

describe("MoveDialog", () => {
  it("shows who would move and who stays before moving anyone, and needs a reason", async () => {
    const user = userEvent.setup();
    const answer: api.MoveResult = {
      moved: [{ application_id: "a-1", name: "Asha Rao", from_round_id: "r-1" }],
      skipped: [
        { application_id: "a-2", name: "Ravi Kumar", code: "decided" },
        { application_id: "a-3", name: "Imran Shaikh", code: "interview-active" },
      ],
    };
    vi.mocked(api.moveToRound).mockResolvedValue(answer);
    const onDone = vi.fn();
    renderAdmin(
      <MoveDialog
        jobId="j-1"
        rounds={[FIRST, SECOND]}
        applicationIds={["a-1", "a-2", "a-3"]}
        onDone={onDone}
        onCancel={vi.fn()}
      />,
    );
    const dialog = screen.getByRole("dialog", { name: "Move 3 candidates to a round" });
    expect(within(dialog).getByRole("button", { name: "Move" })).toBeDisabled();
    await user.selectOptions(within(dialog).getByLabelText("Round"), "Round 2");
    expect(await within(dialog).findByText("1 candidate moves to Round 2:")).toBeInTheDocument();
    const staying = within(dialog).getByRole("list", { name: "Candidates who stay" });
    expect(staying).toHaveTextContent("Ravi Kumar: already selected or rejected");
    expect(staying).toHaveTextContent(
      "Imran Shaikh: has an interview for their round that isn't finished",
    );
    expect(api.moveToRound).toHaveBeenLastCalledWith("j-1", {
      application_ids: ["a-1", "a-2", "a-3"],
      round_id: "r-2",
      preview: true,
    });
    const confirm = within(dialog).getByRole("button", { name: "Move 1 candidate" });
    expect(confirm).toBeDisabled();
    await user.type(within(dialog).getByLabelText("Why"), "Clear answers");
    await user.click(confirm);
    await waitFor(() => expect(onDone).toHaveBeenCalledWith(answer));
    expect(api.moveToRound).toHaveBeenLastCalledWith("j-1", {
      application_ids: ["a-1", "a-2", "a-3"],
      round_id: "r-2",
      reason: "Clear answers",
    });
  });
});

describe("CandidateRounds", () => {
  const stands = (over: Partial<api.ApplicationRounds> = {}): api.ApplicationRounds => ({
    current: { ...SECOND, instructions: "Ask about the last project." },
    rounds: [FIRST, SECOND],
    moves: [
      {
        id: "m-2",
        from_round: "Round 1",
        to_round: "Round 2",
        actor_name: "Meera Iyer",
        reason: "Clear answers",
        created_at: "2026-12-22T05:30:00Z",
      },
    ],
    notes: [],
    can_note: true,
    ...over,
  });

  it("shows where they are and why, and lets whoever runs the round write what they saw", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getApplicationRounds).mockResolvedValue(stands());
    vi.mocked(api.addRoundNote).mockResolvedValue(
      stands({
        notes: [
          {
            id: "n-1",
            author_id: "u-1",
            author_name: "Meera Iyer",
            interview_id: null,
            recommendation: "hire",
            ratings: { technical: 4 },
            rationale: "Explained trade-offs well.",
            created_at: "2026-12-23T05:30:00Z",
            round_id: "r-2",
            round_name: "Round 2",
          },
        ],
      }),
    );
    renderAdmin(<CandidateRounds applicationId="a-1" />);
    expect(await screen.findByText("In Round 2")).toBeInTheDocument();
    expect(screen.getByText("Ask about the last project.")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Moves between rounds" })).toHaveTextContent(
      "From Round 1 to Round 2Clear answersMeera Iyer",
    );
    const save = screen.getByRole("button", { name: "Save note" });
    expect(save).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Your recommendation after Round 2"), "Yes");
    await user.selectOptions(screen.getByLabelText("Technical"), "4 of 5");
    await user.type(screen.getByLabelText("What you saw"), "Explained trade-offs well.");
    await user.click(save);
    expect(await screen.findByRole("list", { name: "Notes from the rounds" })).toHaveTextContent(
      "Round 2YesExplained trade-offs well.Technical 4 of 5",
    );
    expect(api.addRoundNote).toHaveBeenCalledWith("a-1", {
      recommendation: "hire",
      ratings: { technical: 4 },
      rationale: "Explained trade-offs well.",
    });
    expect(screen.getByLabelText("What you saw")).toHaveValue("");
  });

  it("offers no note to someone who can't write one, and nothing for a job without rounds", async () => {
    vi.mocked(api.getApplicationRounds).mockResolvedValue(stands({ can_note: false }));
    const { unmount } = renderAdmin(<CandidateRounds applicationId="a-1" />);
    expect(await screen.findByText("In Round 2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save note" })).not.toBeInTheDocument();
    unmount();
    vi.mocked(api.getApplicationRounds).mockResolvedValue(
      stands({ current: null, rounds: [], moves: [], can_note: false }),
    );
    renderAdmin(<CandidateRounds applicationId="a-2" />);
    await waitFor(() => expect(api.getApplicationRounds).toHaveBeenCalledWith("a-2"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Rounds" })).toBeNull());
  });
});
