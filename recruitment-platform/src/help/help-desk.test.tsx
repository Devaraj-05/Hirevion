import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { HelpDesk } from "./help-desk";
import { HelpHistory } from "./help-history";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  listWaitingHelp: vi.fn(),
  getHelpRequest: vi.fn(),
  seeHelpRequest: vi.fn(),
  replyToHelp: vi.fn(),
  giveMoreTime: vi.fn(),
  closeHelpRequest: vi.fn(),
  listInterviewHelp: vi.fn(),
}));

const asked = (over: Partial<api.WaitingHelp> = {}): api.WaitingHelp => ({
  id: "h-1",
  interview_id: "iv-1",
  interview_reference: "INT-0007",
  candidate_name: "Meera Iyer",
  job_title: "Backend Engineer",
  reason: "sound",
  created_at: new Date().toISOString(),
  seen: false,
  waiting_until: "2026-12-23T05:10:00Z",
  ...over,
});
const request = (over: Partial<api.TeamHelp> = {}): api.TeamHelp => ({
  id: "h-1",
  interview_id: "iv-1",
  interview_reference: "INT-0007",
  candidate_name: "Meera Iyer",
  job_id: "j-1",
  job_title: "Backend Engineer",
  interview_status: "in_progress",
  asked_when: "during",
  status: "waiting",
  reason: "sound",
  created_at: "2026-12-23T05:00:00Z",
  closed_at: null,
  closed_by: null,
  messages: [
    {
      id: "m-1",
      sender: "candidate",
      author: null,
      text: "I hear nothing since the last question.",
      sent_at: "2026-12-23T05:00:00Z",
    },
  ],
  waiting_until: "2026-12-23T05:10:00Z",
  ...over,
});
const answered = request({
  status: "answered",
  messages: [
    ...request().messages,
    { id: "m-2", sender: "team", author: "Ravi", text: "Hello", sent_at: "2026-12-23T05:01:00Z" },
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
  resetNavigation("/jobs");
  document.title = "Jobs";
  vi.mocked(api.listWaitingHelp).mockResolvedValue([]);
  vi.mocked(api.getHelpRequest).mockResolvedValue(request());
  vi.mocked(api.seeHelpRequest).mockResolvedValue(request({ status: "seen" }));
});

describe("candidates who ask for a person (ADR-0116)", () => {
  it("says nothing while nobody asks", async () => {
    renderAdmin(<HelpDesk />);
    await waitFor(() => expect(api.listWaitingHelp).toHaveBeenCalled());
    const desk = screen.getByRole("region", { name: "Candidates who need help" });
    expect(desk).toBeEmptyDOMElement();
    expect(document.title).toBe("Jobs");
  });

  it("tells who, about what and that the interview waits, on any page and in the tab", async () => {
    vi.mocked(api.listWaitingHelp).mockResolvedValue([asked()]);
    renderAdmin(<HelpDesk />);
    const desk = screen.getByRole("region", { name: "Candidates who need help" });
    expect(await within(desk).findByText("Meera Iyer needs help.")).toBeInTheDocument();
    // Announced at once, whatever the reader is doing.
    expect(desk).toHaveAttribute("aria-live", "assertive");
    expect(desk).toHaveTextContent("The interview is waiting.");
    expect(desk).toHaveTextContent("Can't hear, or can't be heard · Backend Engineer");
    expect(document.title).toBe("(1) Jobs");
    // A page that sets its title later keeps the count.
    document.title = "Interviews";
    await waitFor(() => expect(document.title).toBe("(1) Interviews"));
  });

  it("asks again by itself, within five seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      renderAdmin(<HelpDesk />);
      await waitFor(() => expect(api.listWaitingHelp).toHaveBeenCalledTimes(1));
      vi.mocked(api.listWaitingHelp).mockResolvedValue([asked()]);
      await act(() => vi.advanceTimersByTimeAsync(5_000));
      expect(await screen.findByText("Meera Iyer needs help.")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows three at a time and says how many more there are", async () => {
    vi.mocked(api.listWaitingHelp).mockResolvedValue(
      ["a", "b", "c", "d", "e"].map((id) => asked({ id, candidate_name: `Candidate ${id}` })),
    );
    renderAdmin(<HelpDesk />);
    expect(await screen.findByText("2 more candidates need help.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Answer Candidate/ })).toHaveLength(3);
  });

  it("opens the conversation by its address, and keeps the page's own address", async () => {
    resetNavigation("/jobs/j-1", "tab=resumes");
    vi.mocked(api.listWaitingHelp).mockResolvedValue([asked()]);
    renderAdmin(<HelpDesk />);
    await userEvent.click(await screen.findByRole("button", { name: "Answer Meera Iyer" }));
    expect(router.replace).toHaveBeenCalledWith("/jobs/j-1?tab=resumes&help=h-1", {
      scroll: false,
    });
  });
});

describe("one candidate's request", () => {
  it("tells the candidate that someone is looking, once, and shows what they wrote", async () => {
    resetNavigation("/interviews", "help=h-1");
    renderAdmin(<HelpDesk />);
    const dialog = await screen.findByRole("dialog", { name: "Help for Meera Iyer" });
    expect(within(dialog).getByRole("log")).toHaveTextContent("I hear nothing since");
    expect(dialog).toHaveTextContent("Backend Engineer · INT-0007 · during the interview");
    await waitFor(() => expect(api.seeHelpRequest).toHaveBeenCalledTimes(1));
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(router.replace).toHaveBeenCalledWith("/interviews", { scroll: false });
  });

  it("sends an answer, written or ready-made", async () => {
    resetNavigation("/interviews", "help=h-1");
    vi.mocked(api.replyToHelp).mockResolvedValue(answered);
    renderAdmin(<HelpDesk />);
    const box = await screen.findByLabelText("Write to Meera Iyer");
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Sound" }));
    // Nothing is sent before they have read it.
    expect(api.replyToHelp).not.toHaveBeenCalled();
    expect(box).toHaveFocus();
    expect((box as HTMLTextAreaElement).value).toContain("Windows Settings");
    await userEvent.clear(box);
    await userEvent.type(box, "Hello{Enter}");
    await waitFor(() => expect(api.replyToHelp).toHaveBeenCalledWith("h-1", "Hello"));
    expect(await screen.findByText("Ravi")).toBeInTheDocument();
    expect(box).toHaveValue("");
  });

  it("gives a waiting interview more time, and marks a request as solved", async () => {
    resetNavigation("/interviews", "help=h-1");
    vi.mocked(api.giveMoreTime).mockResolvedValue(
      request({ status: "seen", waiting_until: "2026-12-23T05:15:00Z" }),
    );
    vi.mocked(api.closeHelpRequest).mockResolvedValue(
      request({ status: "closed", closed_at: "2026-12-23T05:06:00Z", closed_by: "team" }),
    );
    renderAdmin(<HelpDesk />);
    await screen.findByText(/waits until 10:40 am/i);
    await userEvent.click(screen.getByRole("button", { name: "5 more minutes" }));
    expect(await screen.findByText(/waits until 10:45 am/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Mark as solved" }));
    await waitFor(() => expect(api.closeHelpRequest).toHaveBeenCalledWith("h-1"));
    expect(router.replace).toHaveBeenCalledWith("/interviews", { scroll: false });
  });

  it("has nothing left to do once it is closed", async () => {
    resetNavigation("/interviews", "help=h-1");
    vi.mocked(api.getHelpRequest).mockResolvedValue(
      request({ status: "closed", closed_at: "2026-12-23T05:06:00Z", closed_by: "candidate" }),
    );
    renderAdmin(<HelpDesk />);
    expect(await screen.findByText(/The candidate closed this at 10:36 am/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Mark as solved" })).toBeNull();
    expect(api.seeHelpRequest).not.toHaveBeenCalled();
  });
});

describe("the evaluation's record of it", () => {
  it("keeps the conversation beside the interview, and nothing when nobody asked", async () => {
    vi.mocked(api.listInterviewHelp).mockResolvedValueOnce([answered]);
    renderAdmin(<HelpHistory interviewId="iv-1" />);
    expect(await screen.findByText("Help from the team")).toBeInTheDocument();
    expect(screen.getByRole("log")).toHaveTextContent("Hello");

    vi.mocked(api.listInterviewHelp).mockResolvedValueOnce([]);
    const empty = renderAdmin(<HelpHistory interviewId="iv-2" />);
    await waitFor(() => expect(api.listInterviewHelp).toHaveBeenCalledTimes(2));
    expect(empty.container).toHaveTextContent("");
  });
});
