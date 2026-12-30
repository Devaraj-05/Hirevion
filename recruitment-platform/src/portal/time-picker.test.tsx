import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import * as api from "./api";
import { TimePicker } from "./time-picker";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  readTimes: vi.fn(),
  chooseTime: vi.fn(),
  giveUpTime: vi.fn(),
  noTimeSuits: vi.fn(),
}));

const NOON = "12:00 – 12:45 pm";
const MIDNIGHT = "11:45 pm – 12:30 am";

const slot = (id: string, starts_at: string, ends_at: string) => ({ id, starts_at, ends_at });
const FIRST = slot("s-1", "2026-12-24T06:30:00Z", "2026-12-24T07:15:00Z");
const LATE = slot("s-2", "2026-12-24T18:15:00Z", "2026-12-24T19:00:00Z");

function times(overrides: Partial<api.PortalTimes> = {}): api.PortalTimes {
  return {
    interview_id: "iv-1",
    job_title: "Backend Engineer",
    duration_minutes: 45,
    language: "en",
    now: "2026-12-23T04:30:00Z",
    timezone: "Asia/Kolkata",
    free: [FIRST, LATE],
    booked: null,
    can_change: false,
    change_until: null,
    choose_until: "2026-12-30T08:30:00Z",
    no_time_at: null,
    calendar: null,
    ...overrides,
  } as api.PortalTimes;
}

const MINE = times({
  booked: FIRST,
  free: [LATE],
  can_change: true,
  change_until: "2026-12-24T04:30:00Z",
  choose_until: null,
  calendar: { google: "https://calendar.google.test/x", outlook: "https://outlook.test/x" },
});

function open(initial = times()) {
  renderWithIntl(<TimePicker initial={initial} company="Acme" />);
}

async function inKolkata() {
  await userEvent.selectOptions(screen.getByLabelText("Your time zone"), "Asia/Kolkata");
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.readTimes).mockResolvedValue({ ok: true, times: times() });
});

describe("TimePicker", () => {
  it("shows the times in the zone they choose, and moves them when it changes", async () => {
    open();
    await inKolkata();
    expect(screen.getByText("Thursday, 24 December 2026")).toBeVisible();
    expect(screen.getByRole("radio", { name: NOON })).toBeVisible();
    // Across midnight: still two times, without their dates.
    expect(screen.getByRole("radio", { name: MIDNIGHT })).toBeVisible();
    await userEvent.selectOptions(screen.getByLabelText("Your time zone"), "UTC");
    expect(screen.getByRole("radio", { name: "6:30 – 7:15 am" })).toBeVisible();
  });

  it("books the chosen time with their time zone, and says so", async () => {
    vi.mocked(api.chooseTime).mockResolvedValue({ ok: true, times: MINE });
    open();
    await inKolkata();
    expect(screen.getByRole("button", { name: "Book this time" })).toBeDisabled();
    await userEvent.click(screen.getByRole("radio", { name: NOON }));
    await userEvent.click(screen.getByRole("button", { name: "Book this time" }));
    expect(api.chooseTime).toHaveBeenCalledWith("iv-1", "s-1", "Asia/Kolkata");
    expect(await screen.findByRole("status")).toHaveTextContent("Your time is booked");
    const yours = screen.getByRole("region", { name: "Your time" });
    expect(yours).toHaveTextContent("Thursday, 24 December 2026");
    expect(within(yours).getByRole("link", { name: "Google" })).toHaveAttribute(
      "href",
      "https://calendar.google.test/x",
    );
    // The others are hidden until they want to move it.
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("says when someone else was faster, and shows what is left", async () => {
    vi.mocked(api.chooseTime).mockResolvedValue({ ok: false, reason: "taken" });
    vi.mocked(api.readTimes).mockResolvedValue({ ok: true, times: times({ free: [LATE] }) });
    open();
    await inKolkata();
    await userEvent.click(screen.getByRole("radio", { name: NOON }));
    await userEvent.click(screen.getByRole("button", { name: "Book this time" }));
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByRole("radio", { name: NOON })).toBeNull();
    expect(screen.getByRole("radio", { name: MIDNIGHT })).toBeVisible();
  });

  it("moves a time, and gives one up only after asking", async () => {
    vi.mocked(api.giveUpTime).mockResolvedValue({ ok: true, times: times() });
    open(MINE);
    await userEvent.click(screen.getByRole("button", { name: "Move to another time" }));
    expect(screen.getAllByRole("radio")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Give up this time" }));
    expect(api.giveUpTime).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, give it up" }));
    expect(api.giveUpTime).toHaveBeenCalledWith("iv-1");
  });

  it("offers a request once it is too late to change it", () => {
    open({ ...MINE, can_change: false, change_until: null });
    expect(screen.queryByRole("button", { name: "Move to another time" })).toBeNull();
    expect(screen.getByRole("link", { name: /Acme/ })).toHaveAttribute(
      "href",
      "/requests?kind=reschedule&interview=iv-1",
    );
  });

  it("tells the company that none suits, with when they could", async () => {
    vi.mocked(api.noTimeSuits).mockResolvedValue({
      ok: true,
      times: times({ no_time_at: "2026-12-23T04:31:00Z" }),
    });
    open();
    const none = screen.getByRole("region", { name: /suit/ });
    await userEvent.type(within(none).getByRole("textbox"), " After 6 pm ");
    await userEvent.click(within(none).getByRole("button"));
    expect(api.noTimeSuits).toHaveBeenCalledWith("iv-1", "After 6 pm");
    expect(await within(none).findByRole("status")).toHaveTextContent("Acme");
  });
});
