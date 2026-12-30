import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { sawUpdates } from "./api";
import type { PortalUpdate } from "./server";
import { Updates } from "./updates";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  sawUpdates: vi.fn(),
}));

const update = (over: Partial<PortalUpdate> = {}): PortalUpdate => ({
  kind: "invited",
  at: "2026-12-23T06:30:00Z",
  job_title: "Backend Engineer",
  interview_id: "i-1",
  new: false,
  ...over,
});

beforeEach(() => {
  vi.mocked(sawUpdates).mockReset();
});

describe("what is new for a candidate", () => {
  it("marks the news and remembers that they saw it", () => {
    renderWithIntl(
      <Updates
        updates={[
          update({ kind: "report", at: "2026-12-23T09:00:00Z", new: true }),
          update(),
          update({ kind: "request_answered", job_title: null }),
        ]}
      />,
    );
    const [report, invited] = screen.getAllByRole("listitem");
    expect(report).toHaveTextContent("New");
    expect(invited).toHaveTextContent("You are invited to an interview for Backend Engineer.");
    expect(invited).not.toHaveTextContent("New");
    expect(screen.getByRole("link", { name: /report about your interview/ })).toHaveAttribute(
      "href",
      "/report",
    );
    expect(sawUpdates).toHaveBeenCalledExactlyOnceWith("2026-12-23T09:00:00Z");
  });

  it("shows the latest five, then the rest, and nothing when there is none", async () => {
    const { unmount } = renderWithIntl(
      <Updates updates={Array.from({ length: 7 }, () => update())} />,
    );
    expect(screen.getAllByRole("listitem")).toHaveLength(5);
    expect(sawUpdates).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Show 2 more" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(7);
    unmount();
    renderWithIntl(<Updates updates={[]} />);
    expect(screen.queryByRole("heading")).toBeNull();
  });
});
