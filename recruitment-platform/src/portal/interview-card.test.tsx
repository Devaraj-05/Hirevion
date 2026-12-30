import { act, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { InterviewCard, type PortalInterview } from "./interview-card";

const NOW = "2026-10-12T04:30:00Z";

function interview(overrides: Partial<PortalInterview> = {}): PortalInterview {
  return {
    id: "0199-iv",
    reference: "IV-0042",
    job_title: "Backend Engineer",
    status: "invited",
    starts_at: "2026-10-13T06:30:00Z",
    expires_at: "2026-10-14T18:29:00Z",
    timezone: "Asia/Kolkata",
    duration_minutes: 45,
    language: "en",
    can_take: false,
    third_eye: "optional",
    recorded: "your screen, camera and microphone, and the conversation's transcript",
    ...overrides,
  };
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: false });
  vi.setSystemTime(new Date(NOW));
});

afterEach(() => {
  vi.useRealTimers();
});

describe("InterviewCard", () => {
  it("asks for the time first when it is theirs to choose", () => {
    const unchosen = interview({
      starts_at: NOW,
      expires_at: "2026-10-20T08:30:00Z",
      booking: { booked: false, change_until: null, no_time_at: null },
    });
    renderWithIntl(<InterviewCard interview={unchosen} serverNow={NOW} />);
    expect(screen.getByText(/Choose a time by 20 Oct 2026/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Choose your time" })).toHaveAttribute(
      "href",
      "/interviews/0199-iv/times",
    );
    expect(screen.queryByText("Window")).toBeNull();
    expect(screen.queryByRole("link", { name: "Ask to reschedule" })).toBeNull();
  });

  it("shows the time they chose, with a way to change it and their calendar's links", () => {
    const booked = interview({
      starts_at: "2026-10-13T06:30:00Z",
      expires_at: "2026-10-13T07:15:00Z",
      booking: { booked: true, change_until: "2026-10-13T04:30:00Z", no_time_at: null },
      calendar: { google: "https://calendar.google.test/x", outlook: "https://outlook.test/x" },
    });
    renderWithIntl(<InterviewCard interview={booked} serverNow={NOW} />);
    expect(screen.getByText("Your time")).toBeVisible();
    // The day once.
    expect(screen.getAllByText(/13 Oct 2026/)[0]?.textContent?.match(/13 Oct/g)).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Change your time" })).toHaveAttribute(
      "href",
      "/interviews/0199-iv/times",
    );
    expect(screen.getByRole("link", { name: "Outlook" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Calendar file" })).toHaveAttribute(
      "href",
      "/api/v1/portal/interviews/0199-iv/calendar.ics",
    );
  });

  it("shows the job, the window in the interview's time zone and when it opens", () => {
    renderWithIntl(<InterviewCard interview={interview()} serverNow={NOW} />);
    expect(screen.getByRole("heading", { name: "Backend Engineer" })).toBeVisible();
    expect(screen.getByText("Invited")).toBeVisible();
    expect(screen.getByText(/13 Oct 2026/)).toBeVisible();
    expect(screen.getByText("45 minutes")).toBeVisible();
    expect(screen.getByText("Opens in 1 day 2 hours")).toBeVisible();
    expect(screen.getByRole("link", { name: "Ask to reschedule" })).toHaveAttribute(
      "href",
      "/requests?kind=reschedule&interview=0199-iv",
    );
  });

  it("counts down to the window's end once it opens, then says it has closed", () => {
    const open = interview({ starts_at: "2026-10-12T04:00:00Z", can_take: true });
    renderWithIntl(<InterviewCard interview={open} serverNow={NOW} />);
    expect(screen.getByText("Open now: start it in the Hirevion interview app.")).toBeVisible();
    expect(screen.getByText("Closes in 2 days 13 hours")).toBeVisible();
    act(() => {
      vi.advanceTimersByTime(3 * 86_400_000);
    });
    expect(screen.getByText("The window has closed.")).toBeVisible();
  });

  it("lets an interrupted interview finish its duration after the window ends", () => {
    const interrupted = interview({
      status: "interrupted",
      starts_at: "2026-10-12T03:00:00Z",
      expires_at: "2026-10-12T04:00:00Z",
      can_take: true,
    });
    renderWithIntl(<InterviewCard interview={interrupted} serverNow={NOW} />);
    expect(screen.getByText("Closes in 15 minutes")).toBeVisible();
    expect(screen.getByText("Open now: start it in the Hirevion interview app.")).toBeVisible();
  });

  it("links to the browser only when this interview may be taken in one (ADR-0164)", () => {
    const { unmount } = renderWithIntl(<InterviewCard interview={interview()} serverNow={NOW} />);
    expect(screen.queryByRole("link", { name: "take it in your browser" })).toBeNull();
    unmount();
    const link = "https://candidate.example.test/interview/";
    renderWithIntl(<InterviewCard interview={interview({ browser_link: link })} serverNow={NOW} />);
    expect(screen.getByRole("link", { name: "take it in your browser" })).toHaveAttribute(
      "href",
      link,
    );
  });

  it("says before the time is chosen that a browser will do, without a link that wouldn't work", () => {
    const waiting = interview({
      browser_link: "https://candidate.example.test/interview/",
      booking: { booked: false, change_until: null, no_time_at: null },
      calendar: null,
    });
    renderWithIntl(<InterviewCard interview={waiting} serverNow={NOW} />);
    expect(screen.getByText(/you can take it in your browser\. The link comes here/)).toBeVisible();
    expect(screen.queryByRole("link", { name: "take it in your browser" })).toBeNull();
  });

  it("offers no reschedule for an interview that has run", () => {
    renderWithIntl(
      <InterviewCard interview={interview({ status: "completed" })} serverNow={NOW} />,
    );
    expect(screen.getByText("Completed")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Ask to reschedule" })).toBeNull();
    expect(screen.queryByText(/Opens in/)).toBeNull();
  });
});
