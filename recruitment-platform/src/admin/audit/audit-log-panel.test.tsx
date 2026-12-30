import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { listOrganizations } from "@/admin/api";
import { renderAdmin } from "@/test/render";
import { exportAuditLogs, listAuditLogs, saveBlob, verifyAuditLogs } from "./api";
import { AuditLogPanel, toQuery, windowProblem } from "./audit-log-panel";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  listAuditLogs: vi.fn(),
  verifyAuditLogs: vi.fn(),
  exportAuditLogs: vi.fn(),
  saveBlob: vi.fn(),
}));
vi.mock("@/admin/api", async (original) => ({
  ...(await original<typeof import("@/admin/api")>()),
  listOrganizations: vi.fn(),
}));

const ENTRY = {
  id: "a-2",
  seq: 2,
  occurred_at: "2026-12-01T10:00:00Z",
  actor_type: "user",
  actor_id: "u-1",
  actor_name: "Asha Admin",
  via_platform: false,
  action: "ai.configuration_changed",
  resource_type: "organization",
  resource_id: "org-1",
  ip: "203.0.113.9",
  user_agent: "Browser",
  details: { after: { budget_alert_percent: 60 } },
};
const FROM_PLATFORM = {
  ...ENTRY,
  id: "a-1",
  seq: 1,
  actor_name: null,
  via_platform: true,
  action: "platform.quotas_changed",
};

beforeEach(() => {
  vi.mocked(listAuditLogs).mockResolvedValue({ items: [ENTRY, FROM_PLATFORM], next_cursor: "c2" });
  vi.mocked(verifyAuditLogs).mockResolvedValue({ ok: true, checked: 2, first_bad_seq: null });
  vi.mocked(exportAuditLogs).mockResolvedValue(new Blob(["seq\n"]));
  vi.mocked(listOrganizations).mockResolvedValue({
    items: [
      {
        id: "org-1",
        name: "Acme",
        slug: "acme",
        status: "active",
        user_count: 2,
        created_at: "2026-10-01T00:00:00Z",
      },
    ],
    next_cursor: null,
  });
});

describe("AuditLogPanel", () => {
  it("lists entries by name, marks the platform's, filters and pages", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel />);
    const table = await screen.findByRole("table", { name: "Audit log, newest first" });
    expect(within(table).getByText("Asha Admin")).toBeVisible();
    expect(within(table).getByText("Platform")).toBeVisible();
    expect(
      within(table).getByRole("rowheader", { name: "ai.configuration_changed" }),
    ).toBeVisible();
    await user.type(screen.getByLabelText("Action (or a prefix like screening.)"), "ai.");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(listAuditLogs).toHaveBeenLastCalledWith(
      { kind: "organization" },
      expect.objectContaining({ action: "ai." }),
      null,
    );
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(listAuditLogs).toHaveBeenLastCalledWith(
      { kind: "organization" },
      expect.objectContaining({ action: "ai." }),
      "c2",
    );
  });

  it("says who acted when it was no person", async () => {
    const by = (actor_type: string, seq: number) => ({
      ...ENTRY,
      id: `a-${seq}`,
      seq,
      actor_type,
      actor_name: null,
    });
    vi.mocked(listAuditLogs).mockResolvedValue({
      items: [by("agent", 4), by("scim", 3), by("system", 2), by("candidate", 1)],
      next_cursor: null,
    });
    renderAdmin(<AuditLogPanel />);
    const table = await screen.findByRole("table", { name: "Audit log, newest first" });
    for (const who of ["AI interviewer", "Directory sync", "System", "Candidate"]) {
      expect(within(table).getByText(who)).toBeVisible();
    }
    expect(within(table).queryByText("Unknown user")).toBeNull();
  });

  it("checks the chain and says whether it is intact", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel />);
    await user.click(await screen.findByRole("button", { name: "Check the chain" }));
    expect(await screen.findByText("Intact: 2 entries checked")).toBeVisible();
    vi.mocked(verifyAuditLogs).mockResolvedValue({ ok: false, checked: 1, first_bad_seq: 1 });
    await user.click(screen.getByRole("button", { name: "Check the chain" }));
    expect(
      await screen.findByText("Changed at entry 1: the log after it can't be trusted"),
    ).toBeVisible();
  });

  it("exports a window of a year at most, and refuses a reversed one before sending", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel />);
    await screen.findByRole("table");
    expect(screen.queryByRole("button", { name: "Export CSV" })).toBeNull();
    const from = screen.getByLabelText("From");
    const to = screen.getByLabelText("To");
    await user.type(from, "2026-11-30");
    await user.type(to, "2026-11-01");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The From day must be on or before the To day.",
    );
    expect(listAuditLogs).not.toHaveBeenCalledWith(
      expect.anything(),
      expect.objectContaining({ from: expect.any(String) }),
      null,
    );
    await user.clear(from);
    await user.type(from, "2024-01-01");
    await user.clear(to);
    await user.type(to, "2026-11-30");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    expect(screen.getByText("Export at most a year at a time.")).toBeVisible();
    await user.clear(from);
    await user.type(from, "2026-11-01");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(exportAuditLogs).toHaveBeenCalledWith(
      { kind: "organization" },
      expect.objectContaining({ from: expect.any(String), to: expect.any(String) }),
    );
    await vi.waitFor(() => expect(saveBlob).toHaveBeenCalled());
  });

  it("shows a failed load as a failure, not as an empty log", async () => {
    vi.mocked(listAuditLogs).mockRejectedValue(new Error("down"));
    renderAdmin(<AuditLogPanel />);
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(screen.queryByText("No entries")).toBeNull();
  });

  it("lets the platform choose whose log to read", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel platform />);
    const whose = await screen.findByLabelText("Whose log");
    expect(listAuditLogs).toHaveBeenLastCalledWith({ kind: "platform" }, {}, null);
    await screen.findByRole("option", { name: "Acme" });
    await user.click(screen.getByRole("button", { name: "Check the chain" }));
    expect(await screen.findByText("Intact: 2 entries checked")).toBeVisible();
    await user.selectOptions(whose, "org-1");
    expect(listAuditLogs).toHaveBeenLastCalledWith(
      { kind: "platform", organization: "org-1" },
      {},
      null,
    );
    // The platform log's check isn't shown under another organisation's.
    expect(screen.queryByText("Intact: 2 entries checked")).toBeNull();
    await user.type(screen.getByLabelText("Find an organisation"), "acm{Enter}");
    expect(listOrganizations).toHaveBeenLastCalledWith({ q: "acm", limit: 100 });
  });
});

describe("audit filters", () => {
  it("turns days into instants with the end day included, and drops empty fields", () => {
    const query = toQuery({
      action: " ",
      actor: "",
      resourceType: "job",
      resourceId: "",
      from: "2026-11-01",
      to: "2026-11-30",
    });
    expect(query.action).toBeUndefined();
    expect(query.resourceType).toBe("job");
    expect(new Date(query.to ?? "").getTime() - new Date(query.from ?? "").getTime()).toBe(
      30 * 24 * 3600 * 1000,
    );
  });

  it("knows a window's problems before it is sent", () => {
    const day = (d: string) => new Date(`${d}T00:00:00Z`).toISOString();
    expect(windowProblem({ from: day("2026-11-02"), to: day("2026-11-01") })).toBe("order");
    expect(windowProblem({ from: day("2026-11-01") })).toBeNull();
    expect(windowProblem({ from: day("2026-11-01") }, true)).toBe("needed");
    expect(windowProblem({ from: day("2025-01-01"), to: day("2026-11-01") }, true)).toBe("tooLong");
    expect(windowProblem({ from: day("2026-01-01"), to: day("2026-12-01") }, true)).toBeNull();
  });
});
