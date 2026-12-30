import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as interviews from "@/interviews/assigned-api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import { DecisionQueue } from "./decision-queue";

vi.mock("@/interviews/assigned-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/interviews/assigned-api")>()),
  listInterviews: vi.fn(),
}));

const one = (id: string, name: string, job = "j-1") =>
  ({ id, job_id: job, candidate: { id: `c-${id}`, name } }) as interviews.InterviewSummary;
const QUEUE = [
  one("iv-1", "Asha Rao"),
  one("iv-2", "Ravi Kumar"),
  one("iv-3", "Meera Iyer", "j-2"),
];

beforeEach(() => {
  resetNavigation("/evaluation", "job=j-1&interview=iv-2");
  vi.mocked(interviews.listInterviews)
    .mockReset()
    .mockResolvedValue({ items: QUEUE, next_cursor: null });
});

describe("DecisionQueue", () => {
  it("says where this interview stands and links the ones beside it", async () => {
    renderAdmin(<DecisionQueue interviewId="iv-2" />);
    expect(await screen.findByText("2 of 3 awaiting a decision")).toBeVisible();
    expect(interviews.listInterviews).toHaveBeenCalledWith({
      status_group: "awaiting",
      limit: 100,
    });
    expect(screen.getByRole("link", { name: "Previous: Asha Rao" })).toHaveAttribute(
      "href",
      "/evaluation?job=j-1&interview=iv-1",
    );
    expect(screen.getByRole("link", { name: "Next: Meera Iyer" })).toHaveAttribute(
      "href",
      "/evaluation?job=j-2&interview=iv-3",
    );
  });

  it("names the keys that step through the queue", async () => {
    renderAdmin(<DecisionQueue interviewId="iv-2" />);
    expect(await screen.findByRole("link", { name: "Next: Meera Iyer" })).toHaveAttribute(
      "aria-keyshortcuts",
      "J",
    );
    expect(screen.getByRole("link", { name: "Previous: Asha Rao" })).toHaveAttribute(
      "aria-keyshortcuts",
      "K",
    );
  });

  it("goes on to the longest waiting once this one is decided", async () => {
    renderAdmin(<DecisionQueue interviewId="iv-9" />);
    expect(await screen.findByText("3 interviews still await a decision")).toBeVisible();
    expect(screen.getByRole("link", { name: "Next: Asha Rao" })).toBeVisible();
    expect(screen.queryByText("Previous")).toBeNull();
  });

  it("has nowhere to go from the ends of the queue", async () => {
    renderAdmin(<DecisionQueue interviewId="iv-1" />);
    expect(await screen.findByRole("button", { name: "Previous" })).toBeDisabled();
  });

  it("says when nothing awaits a decision, and when there are more than it read", async () => {
    vi.mocked(interviews.listInterviews).mockResolvedValue({ items: [], next_cursor: null });
    const { unmount } = renderAdmin(<DecisionQueue interviewId="iv-1" />);
    expect(await screen.findByText("No interviews await a decision.")).toBeVisible();
    unmount();
    vi.mocked(interviews.listInterviews).mockResolvedValue({ items: QUEUE, next_cursor: "more" });
    renderAdmin(<DecisionQueue interviewId="iv-1" />);
    expect(await screen.findByText("1 of more than 3 awaiting a decision")).toBeVisible();
  });
});
