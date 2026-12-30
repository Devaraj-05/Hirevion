import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import messages from "../../messages/en-IN.json";
import * as api from "./api";
import { NotificationBell } from "./bell";
import { NotificationsPage } from "./notifications-page";
import { fromClock, NotificationSettingsPage, toClock } from "./settings-page";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  countUnread: vi.fn(),
  listNotifications: vi.fn(),
  markNotification: vi.fn(),
  markAllRead: vi.fn(),
  deleteNotification: vi.fn(),
  getNotificationSettings: vi.fn(),
  saveNotificationSettings: vi.fn(),
}));

const told = (over: Partial<api.Notification> = {}): api.Notification => ({
  id: "n-1",
  kind: "resumes_screened",
  count: 12,
  read: false,
  first_at: "2026-12-23T04:00:00Z",
  last_at: "2026-12-23T05:00:00.123456Z",
  link: "/jobs/j-1?tab=ranking",
  job_title: "Backend Engineer",
  interview_reference: null,
  candidate_name: null,
  details: {},
  ...over,
});
const settings = (over: Partial<api.NotificationSettings> = {}): api.NotificationSettings => ({
  choices: [
    { kind: "help_requested", in_app: true, email: "now" },
    { kind: "resumes_screened", in_app: true, email: "off" },
  ],
  timezone: null,
  used_timezone: "Asia/Kolkata",
  quiet_hours: { start: 1260, end: 480 },
  daily_at: 540,
  urgent: ["help_requested"],
  ...over,
});
const page = (...items: api.Notification[]) => ({ items, next_cursor: null });

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.countUnread).mockResolvedValue(1);
  vi.mocked(api.listNotifications).mockResolvedValue(page(told()));
  vi.mocked(api.getNotificationSettings).mockResolvedValue(settings());
  vi.mocked(api.markNotification).mockResolvedValue(told({ read: true }));
  vi.mocked(api.markAllRead).mockResolvedValue(1);
});

describe("the bell (ADR-0152)", () => {
  it("says how many are unread and shows the latest, grouped", async () => {
    const user = userEvent.setup();
    renderAdmin(<NotificationBell />);
    await user.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const link = await screen.findByRole("link", { name: /12 resumes screened/ });
    expect(link).toHaveAttribute("href", "/jobs/j-1?tab=ranking");
    expect(link).toHaveTextContent("Backend Engineer");
    expect(screen.getByRole("link", { name: "See all notifications" })).toHaveAttribute(
      "href",
      "/notifications",
    );
    // Following it reads it.
    link.addEventListener("click", (event) => event.preventDefault());
    await user.click(link);
    expect(api.markNotification).toHaveBeenCalledWith("n-1", true);
  });

  it("asks again by itself, and counts no further than 99", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.mocked(api.countUnread).mockResolvedValue(0);
      renderAdmin(<NotificationBell />);
      expect(await screen.findByRole("button", { name: "Notifications" })).toBeInTheDocument();
      await waitFor(() => expect(api.countUnread).toHaveBeenCalledTimes(1));
      vi.mocked(api.countUnread).mockResolvedValue(100);
      await act(() => vi.advanceTimersByTimeAsync(30_000));
      expect(
        await screen.findByRole("button", { name: "Notifications, more than 99 unread" }),
      ).toHaveTextContent("99+");
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the notifications page", () => {
  it("says each kind in a whole sentence", async () => {
    const kinds = Object.keys(messages.notifications.says) as api.NotificationKind[];
    vi.mocked(api.listNotifications).mockResolvedValue(
      page(
        ...kinds.map((kind) =>
          told({
            id: kind,
            kind,
            count: 1,
            candidate_name: "Asha Rao",
            details: {
              how: "expired",
              what: "webhook",
              name: "Payroll",
              percent: 80,
              due: "2026-12-30",
              request: "data_access",
              browser: "Edge",
              system: "Windows",
            },
          }),
        ),
      ),
    );
    renderAdmin(<NotificationsPage />);
    const list = await screen.findByRole("list", { name: "Notifications" });
    const said = within(list)
      .getAllByRole("link")
      .map((link) => link.textContent ?? "");
    expect(said).toHaveLength(kinds.length);
    for (const text of said) expect(text).not.toMatch(/[{}]|undefined|notifications\./);
    expect(list).toHaveTextContent("Asha Rao asked for help");
    expect(list).toHaveTextContent("Asha Rao didn't take the interview in time");
    expect(list).toHaveTextContent("The webhook “Payroll” was turned off");
    expect(list).toHaveTextContent("Answer Asha Rao by 30 Dec 2026: A copy of my data");
    expect(list).toHaveTextContent("New sign-in to your account from Edge on Windows");
  });

  it("filters, reads all of what was shown, and deletes one", async () => {
    const user = userEvent.setup();
    vi.mocked(api.deleteNotification).mockResolvedValue();
    renderAdmin(<NotificationsPage />);
    await screen.findByText("12 resumes screened");
    await user.click(screen.getByRole("button", { name: "Mark all as read" }));
    // Up to the newest one listed: what came since hasn't been seen.
    expect(api.markAllRead).toHaveBeenCalledWith("2026-12-23T05:00:00.123456Z", null);
    await user.click(screen.getByRole("button", { name: "Delete: 12 resumes screened" }));
    expect(vi.mocked(api.deleteNotification).mock.calls[0]?.[0]).toBe("n-1");
    vi.mocked(api.listNotifications).mockResolvedValue(page());
    await user.click(screen.getByRole("button", { name: "Unread" }));
    expect(await screen.findByText("You have read everything.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("About"), "A candidate asks for help");
    await waitFor(() =>
      expect(api.listNotifications).toHaveBeenLastCalledWith(
        { unread: true, kind: "help_requested" },
        null,
        25,
      ),
    );
  });
});

describe("how somebody is told", () => {
  it("reads and writes times of the day", () => {
    expect([toClock(0), toClock(1260), toClock(545)]).toEqual(["00:00", "21:00", "09:05"]);
    expect([fromClock("21:00"), fromClock("09:05:00"), fromClock(""), fromClock("24:00")]).toEqual([
      1260,
      545,
      null,
      null,
    ]);
  });

  it("saves a choice for each kind, quiet hours and the time zone together", async () => {
    const user = userEvent.setup();
    vi.mocked(api.saveNotificationSettings).mockImplementation(async (body) =>
      settings({ ...body, timezone: body.timezone ?? null }),
    );
    renderAdmin(<NotificationSettingsPage />);
    const save = await screen.findByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();
    const row = screen.getByRole("row", { name: /A candidate asks for help/ });
    expect(row).toHaveTextContent("Also in quiet hours");
    await user.click(screen.getByRole("checkbox", { name: "In the app: Resumes are screened" }));
    await user.selectOptions(
      screen.getByRole("combobox", { name: "Email: Resumes are screened" }),
      "In a daily summary",
    );
    await user.click(screen.getByRole("switch", { name: "Quiet hours" }));
    await user.selectOptions(screen.getByLabelText("Time zone"), "Europe/Berlin");
    await user.click(save);
    await waitFor(() =>
      expect(vi.mocked(api.saveNotificationSettings).mock.calls[0]?.[0]).toEqual({
        choices: [
          { kind: "help_requested", in_app: true, email: "now" },
          { kind: "resumes_screened", in_app: false, email: "daily" },
        ],
        timezone: "Europe/Berlin",
        quiet_hours: null,
        daily_at: 540,
      }),
    );
  });
});
