import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { saveBlob } from "@/admin/audit/api";
import { resetNavigation, router } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { TechnicalDesk, TechnicalLink } from "./technical-desk";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getDiagnostics: vi.fn(),
  getDiagnosticsFile: vi.fn(),
  getProblemLog: vi.fn(),
  closeProblemReport: vi.fn(),
}));
vi.mock("@/admin/audit/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/admin/audit/api")>()),
  saveBlob: vi.fn(),
}));

const report = (over: Partial<api.ProblemReport> = {}): api.ProblemReport => ({
  id: "p-1",
  reference: "IV-0007-1",
  sent_at: "2026-12-31T05:20:00Z",
  kept_until: "2027-01-30T05:20:00Z",
  client: "app",
  app_version: "1.4.0",
  os: "Windows 11",
  note: "The screen went black",
  log_characters: 120,
  shortened: false,
  closed_at: null,
  closed_by: null,
  ...over,
});
const found = (over: Partial<api.Diagnostics> = {}): api.Diagnostics => ({
  interview_id: "iv-1",
  reference: "IV-0007",
  status: "in_progress",
  started_at: "2026-12-31T05:00:00Z",
  ended_at: null,
  client: "app",
  app_version: "1.4.0",
  os: "Windows 11",
  interruptions: 1,
  reconnects: 1,
  history: [
    {
      at: "2026-12-31T04:55:00Z",
      until: null,
      area: "checks",
      what: "passed",
      details: { warned: ["third_eye"], failed: [] },
    },
    {
      at: "2026-12-31T05:10:00Z",
      until: "2026-12-31T05:11:00Z",
      area: "recording",
      what: "gap",
      details: { track: "screen-2", reason: "missing" },
    },
    { at: "2026-12-31T05:12:00Z", until: null, area: "agent", what: "something_new", details: {} },
  ],
  shortened: false,
  tracks: [{ track: "screen-1", status: null, arrived: 12, waiting: 1, most_attempts: 4, gaps: 0 }],
  ai: [{ purpose: "engine.analysis", calls: 4, failed: 1, usual_ms: 900, slowest_ms: 2400 }],
  reports: [report()],
  ...over,
});

const open = async (over: Partial<api.Diagnostics> = {}) => {
  vi.mocked(api.getDiagnostics).mockResolvedValue(found(over));
  resetNavigation("/interviews", "job=j-1&technical=iv-1");
  renderAdmin(<TechnicalDesk />);
  return screen.findByRole("dialog", { name: "Technical details of IV-0007" });
};

beforeEach(() => {
  vi.clearAllMocks();
  resetNavigation("/interviews");
});

describe("an interview's technical details (ADR-0174)", () => {
  it("asks for nothing until somebody opens them", () => {
    renderAdmin(<TechnicalDesk />);
    expect(api.getDiagnostics).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens over the page the reader is on, and gives the page back", async () => {
    resetNavigation("/evaluation", "interview=iv-1");
    renderAdmin(<TechnicalLink interviewId="iv-1" />);
    await userEvent.click(screen.getByRole("button", { name: "Technical details" }));
    expect(router.replace).toHaveBeenCalledWith("/evaluation?interview=iv-1&technical=iv-1", {
      scroll: false,
    });
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(router.replace).toHaveBeenLastCalledWith("/interviews?job=j-1", { scroll: false });
  });

  it("says in words what happened, and shows what it has no words for", async () => {
    const dialog = await open();
    expect(dialog).toHaveTextContent("it has no effect on the result");
    expect(dialog).toHaveTextContent("System check passed · third eye");
    expect(dialog).toHaveTextContent("A piece of the recording is missing · Screen 2 · missing");
    expect(dialog).toHaveTextContent("agent: something new");
    expect(dialog).toHaveTextContent(
      "12 pieces arrived · 1 piece hasn't arrived · up to 4 attempts for one piece",
    );
    expect(dialog).toHaveTextContent("4 requests, 1 failed. The slowest took 2.4 seconds.");
    expect(dialog).toHaveTextContent("Desktop app · 1.4.0");
  });

  it("shows a report, and its log only when it is asked for", async () => {
    vi.mocked(api.getProblemLog).mockResolvedValue("recording: screen-1 stopped");
    const dialog = await open();
    expect(dialog).toHaveTextContent("The screen went black");
    expect(api.getProblemLog).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Show the app's log" }));
    expect(await screen.findByRole("log", { name: "App log of IV-0007-1" })).toHaveTextContent(
      "recording: screen-1 stopped",
    );
    expect(screen.queryByRole("button", { name: "Show the app's log" })).toBeNull();
  });

  it("marks a report as solved, and says by whom", async () => {
    const solved = report({ closed_at: "2026-12-31T06:00:00Z", closed_by: "Ravi" });
    vi.mocked(api.closeProblemReport).mockResolvedValue(solved);
    const dialog = await open();
    vi.mocked(api.getDiagnostics).mockResolvedValue(found({ reports: [solved] }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as solved" }));
    await waitFor(() => expect(api.closeProblemReport).toHaveBeenCalledWith("p-1"));
    expect(await screen.findByText(/Solved by Ravi/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark as solved" })).toBeNull();
  });

  it("saves the file for support under the interview's reference", async () => {
    const file = new Blob(["{}"]);
    vi.mocked(api.getDiagnosticsFile).mockResolvedValue(file);
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the file" }));
    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(file, "IV-0007-technical.json"));
  });
});
