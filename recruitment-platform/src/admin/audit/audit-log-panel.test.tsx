import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { listOrganizations } from "@/admin/api";
import { renderAdmin } from "@/test/render";
import { exportHref, listAuditLogs, verifyAuditLogs } from "./api";
import { AuditLogPanel, toQuery } from "./audit-log-panel";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  listAuditLogs: vi.fn(),
  verifyAuditLogs: vi.fn(),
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

  it("offers the export only for a window", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel />);
    await screen.findByRole("table");
    expect(screen.queryByRole("link", { name: "Export CSV" })).toBeNull();
    await user.type(screen.getByLabelText("From"), "2026-11-01");
    await user.type(screen.getByLabelText("To"), "2026-11-30");
    await user.click(screen.getByRole("button", { name: "Apply filters" }));
    const link = screen.getByRole("link", { name: "Export CSV" });
    expect(link.getAttribute("href")).toMatch(/^\/api\/v1\/audit-logs\/export\?from=.+&to=.+/);
  });

  it("lets the platform choose whose log to read", async () => {
    const user = userEvent.setup();
    renderAdmin(<AuditLogPanel platform />);
    const whose = await screen.findByLabelText("Whose log");
    expect(listAuditLogs).toHaveBeenLastCalledWith({ kind: "platform" }, {}, null);
    await screen.findByRole("option", { name: "Acme" });
    await user.selectOptions(whose, "org-1");
    expect(listAuditLogs).toHaveBeenLastCalledWith(
      { kind: "platform", organization: "org-1" },
      {},
      null,
    );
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

  it("builds the platform's export link with the organisation", () => {
    expect(exportHref({ kind: "platform", organization: "org-1" }, { from: "a", to: "b" })).toBe(
      "/api/v1/platform/audit-logs/export?from=a&to=b&organization=org-1",
    );
  });
});
