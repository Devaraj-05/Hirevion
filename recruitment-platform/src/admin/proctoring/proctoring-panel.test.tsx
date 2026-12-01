import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { createRule, getPolicy, listRules, savePolicy } from "./api";
import { ProctoringPanel } from "./proctoring-panel";

vi.mock("./api", async (original) => ({
  ...(await original<typeof import("./api")>()),
  getPolicy: vi.fn(),
  savePolicy: vi.fn(),
  listRules: vi.fn(),
  createRule: vi.fn(),
  setRuleEnabled: vi.fn(),
  deleteRule: vi.fn(),
}));

const KINDS = ["extended_time", "text_answers", "breaks"];
const VIEW = {
  overrides: {},
  accommodations_offered: KINDS,
  categories: [{ key: "ai_assistant", name: "AI assistants and overlays", severity: "CRITICAL" }],
  defaults: {
    presets: { off: [], strict: ["face", "gaze"] },
    events: ["FACE_ABSENT", "VM_DETECTED"],
    tiers: { FACE_ABSENT: { warn_after_ms: 5000, critical_after_ms: 30000 } },
    fixed: { VM_DETECTED: "INFO" },
    escalation: {},
    gaze: {},
    nudges: {},
    accommodations: KINDS,
  },
};
const PLATFORM_RULE = {
  id: "r-1",
  platform: true,
  action: "block",
  match: "publisher",
  value: "TeamViewer GmbH",
  label: "TeamViewer",
  category: "ai_assistant",
  conditions: [],
  enabled: true,
};

beforeEach(() => {
  vi.mocked(getPolicy).mockResolvedValue(VIEW);
  vi.mocked(savePolicy).mockImplementation(async (body) => body);
  vi.mocked(listRules).mockResolvedValue([PLATFORM_RULE]);
  vi.mocked(createRule).mockResolvedValue({ ...PLATFORM_RULE, id: "r-2", platform: false });
});

describe("ProctoringPanel", () => {
  it("saves only what differs from the defaults, and the accommodations offered", async () => {
    const user = userEvent.setup();
    renderAdmin(<ProctoringPanel />);
    const warn = await screen.findByLabelText("Warning after, in seconds, for Face not visible");
    expect(warn).toHaveValue("5");
    await user.clear(warn);
    await user.type(warn, "8");
    await user.selectOptions(screen.getByLabelText("Severity of Virtual machine"), "WARNING");
    await user.click(screen.getByRole("switch", { name: "Breaks" }));
    await user.click(screen.getByRole("button", { name: "Save policy" }));
    expect(savePolicy).toHaveBeenCalledWith({
      overrides: {
        tiers: { FACE_ABSENT: { warn_after_ms: 8000, critical_after_ms: 30000 } },
        fixed: { VM_DETECTED: "WARNING" },
      },
      accommodations_offered: ["extended_time", "text_answers"],
    });
  });

  it("shows the platform's rules read-only and adds the organisation's own", async () => {
    const user = userEvent.setup();
    renderAdmin(<ProctoringPanel />);
    const platform = (await screen.findByText("TeamViewer")).closest("li") as HTMLElement;
    expect(within(platform).getByText("Platform")).toBeVisible();
    expect(within(platform).queryByRole("button", { name: /Remove/ })).toBeNull();
    await user.selectOptions(screen.getByLabelText("Match by"), "name");
    expect(screen.getByText(/can't match by name alone/)).toBeVisible();
    await user.type(screen.getByLabelText("Value"), "overlay.exe");
    await user.type(screen.getByLabelText("Second value"), "Overlay Ltd");
    await user.click(screen.getByRole("button", { name: "Add rule" }));
    expect(createRule).toHaveBeenCalledWith({
      action: "block",
      match: "name",
      value: "overlay.exe",
      label: "",
      category: "ai_assistant",
      conditions: [{ match: "publisher", value: "Overlay Ltd" }],
    });
  });

  it("refuses seconds that aren't a number instead of saving them as never", async () => {
    const user = userEvent.setup();
    renderAdmin(<ProctoringPanel />);
    const warn = await screen.findByLabelText("Warning after, in seconds, for Face not visible");
    await user.clear(warn);
    await user.type(warn, "5e");
    await user.click(screen.getByRole("button", { name: "Save policy" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/as a number/);
    expect(savePolicy).not.toHaveBeenCalled();
  });

  it("keeps a refused rule's fields to correct", async () => {
    vi.mocked(createRule).mockRejectedValue(new Error("refused"));
    const user = userEvent.setup();
    renderAdmin(<ProctoringPanel />);
    await screen.findByText("TeamViewer");
    await user.type(screen.getByLabelText("Value"), "Overlay Ltd");
    await user.click(screen.getByRole("button", { name: "Add rule" }));
    expect(createRule).toHaveBeenCalled();
    expect(screen.getByLabelText("Value")).toHaveValue("Overlay Ltd");
  });
});
