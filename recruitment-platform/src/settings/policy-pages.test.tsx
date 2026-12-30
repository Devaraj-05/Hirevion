import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as proctoringApi from "@/admin/proctoring/api";
import * as retentionApi from "@/admin/retention/api";
import * as candidatesApi from "@/candidates/api";
import * as sessionApi from "@/interviews/session-api";
import { renderAdmin } from "@/test/render";
import { BriefingSettings } from "./briefing-settings";
import { ProctoringSettings } from "./proctoring-settings";
import { RetentionSettings } from "./retention-settings";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/admin/proctoring/api", async (original) => ({
  ...(await original<typeof proctoringApi>()),
  getPolicy: vi.fn(),
  savePolicy: vi.fn(),
  listRules: vi.fn(),
  createRule: vi.fn(),
  setRuleEnabled: vi.fn(),
  deleteRule: vi.fn(),
}));
vi.mock("./identity-settings", () => ({ IdentitySettings: () => null }));
vi.mock("@/admin/retention/api", async (original) => ({
  ...(await original<typeof retentionApi>()),
  getRetention: vi.fn(),
  saveRetention: vi.fn(),
  listHolds: vi.fn(),
  placeHold: vi.fn(),
  releaseHold: vi.fn(),
}));
vi.mock("@/candidates/api", async (original) => ({
  ...(await original<typeof candidatesApi>()),
  searchCandidates: vi.fn(),
}));
vi.mock("@/interviews/session-api", async (original) => ({
  ...(await original<typeof sessionApi>()),
  getInterviewBriefing: vi.fn(),
  saveInterviewBriefing: vi.fn(),
}));

const KINDS = ["extended_time", "breaks"];
const POLICY = {
  overrides: { escalation: { kept: true } },
  accommodations_offered: KINDS,
  categories: [{ key: "ai_assistant", name: "AI assistants and overlays", severity: "CRITICAL" }],
  defaults: {
    presets: { off: [], strict: ["face", "gaze"] },
    events: ["FACE_ABSENT", "VM_DETECTED"],
    tiers: { FACE_ABSENT: { warn_after_ms: 5000, critical_after_ms: 30000 } },
    fixed: { VM_DETECTED: "INFO" },
    escalation: {},
    gaze: {},
    nudges: {
      enabled: true,
      min_severity: "WARNING",
      cooldown_seconds: 60,
      max_per_interview: 6,
    },
    accommodations: KINDS,
  },
} as unknown as proctoringApi.PolicyView;
const RULE = {
  id: "r-1",
  platform: true,
  action: "block",
  match: "publisher",
  value: "TeamViewer GmbH",
  label: "TeamViewer",
  category: "ai_assistant",
  conditions: [],
  enabled: true,
} as unknown as proctoringApi.AppRule;
const RETENTION: retentionApi.RetentionPolicy = {
  screen_recordings: 90,
  camera_recordings: 90,
  third_eye_recordings: 90,
  identity_photos: 7,
  proctor_events: 90,
  interview_reports: 365,
  help_messages: 180,
  future_jobs: 365,
  audit_logs: 365,
};
const HOLD: retentionApi.LegalHold = {
  id: "h-1",
  subject_type: "interview",
  subject_id: "i-1",
  candidate_name: "Asha Rao",
  interview_reference: "IV-0042",
  reason: "Claim 2026-41",
  placed_by: "u-1",
  created_at: "2026-11-30T10:00:00Z",
  released_by: null,
  released_at: null,
  release_reason: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(proctoringApi.getPolicy).mockResolvedValue(POLICY);
  vi.mocked(proctoringApi.savePolicy).mockImplementation(async (body) => body);
  vi.mocked(proctoringApi.listRules).mockResolvedValue([
    RULE,
    { ...RULE, id: "r-2", platform: false, label: "Overlay" },
  ]);
  vi.mocked(retentionApi.getRetention).mockResolvedValue(RETENTION);
  vi.mocked(retentionApi.saveRetention).mockImplementation(async (body) => body);
  vi.mocked(retentionApi.listHolds).mockResolvedValue([HOLD]);
  vi.mocked(sessionApi.getInterviewBriefing).mockResolvedValue({
    instructions: ["Sit somewhere quiet"],
    faq: [{ question: "Is it remote?", answer: "Hybrid." }],
  });
  vi.mocked(sessionApi.saveInterviewBriefing).mockImplementation(async (body) => body);
});

describe("Proctoring rules", () => {
  it("saves what differs from the defaults and keeps what it doesn't show", async () => {
    renderAdmin(<ProctoringSettings />);
    const warn = await screen.findByLabelText("Warning after, in seconds, for Face not visible");
    expect(warn).toHaveValue("5");
    await userEvent.clear(warn);
    await userEvent.type(warn, "8");
    await userEvent.selectOptions(screen.getByLabelText("Severity of Virtual machine"), "WARNING");
    await userEvent.clear(screen.getByLabelText("Most reminders in one interview"));
    await userEvent.type(screen.getByLabelText("Most reminders in one interview"), "3");
    await userEvent.click(screen.getByRole("switch", { name: "Breaks" }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(proctoringApi.savePolicy).toHaveBeenCalledWith({
      overrides: {
        escalation: { kept: true },
        tiers: { FACE_ABSENT: { warn_after_ms: 8000, critical_after_ms: 30000 } },
        fixed: { VM_DETECTED: "WARNING" },
        nudges: {
          enabled: true,
          min_severity: "WARNING",
          cooldown_seconds: 60,
          max_per_interview: 3,
        },
      },
      accommodations_offered: ["extended_time"],
    });
  });

  it("refuses a critical time that comes before the warning", async () => {
    renderAdmin(<ProctoringSettings />);
    const critical = await screen.findByLabelText(
      "Critical after, in seconds, for Face not visible",
    );
    await userEvent.clear(critical);
    await userEvent.type(critical, "2");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Face not visible: the critical time must be longer than the warning time.",
    );
    expect(proctoringApi.savePolicy).not.toHaveBeenCalled();
  });

  it("asks before removing a rule of the organisation's own", async () => {
    vi.mocked(proctoringApi.deleteRule).mockResolvedValue();
    renderAdmin(<ProctoringSettings />);
    const remove = await screen.findByRole("button", { name: /^Remove rule Overlay/ });
    // The platform's rules can't be removed here.
    expect(screen.getAllByRole("button", { name: /^Remove rule/ })).toEqual([remove]);
    await userEvent.click(remove);
    const dialog = screen.getByRole("dialog", { name: /Remove the rule for Overlay/ });
    expect(proctoringApi.deleteRule).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(vi.mocked(proctoringApi.deleteRule).mock.calls[0]?.[0]).toBe("r-2");
  });
});

describe("Data retention", () => {
  it("saves a longer time at once, with every class", async () => {
    renderAdmin(<RetentionSettings />);
    const days = await screen.findByLabelText("Screen recordings (days)");
    await userEvent.clear(days);
    await userEvent.type(days, "120");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    // help_messages is sent too: left out, the API would put it back to its default.
    expect(retentionApi.saveRetention).toHaveBeenCalledWith({
      ...RETENTION,
      screen_recordings: 120,
    });
  });

  it("asks before a shorter time deletes data", async () => {
    renderAdmin(<RetentionSettings />);
    const days = await screen.findByLabelText("Screen recordings (days)");
    await userEvent.clear(days);
    await userEvent.type(days, "30");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    const dialog = screen.getByRole("dialog", { name: "Keep data for less time?" });
    expect(dialog).toHaveTextContent("Screen recordings: 90 days now, 30 days after this");
    expect(retentionApi.saveRetention).not.toHaveBeenCalled();
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Save and delete older data" }),
    );
    await waitFor(() => expect(retentionApi.saveRetention).toHaveBeenCalled());
  });

  it("names whom a hold is about, and places one on a candidate found by name", async () => {
    vi.mocked(candidatesApi.searchCandidates).mockResolvedValue({
      items: [{ id: "c-9", name: "Neha Joshi", email: "neha@example.test" }],
      next_cursor: null,
    } as unknown as Awaited<ReturnType<typeof candidatesApi.searchCandidates>>);
    vi.mocked(retentionApi.placeHold).mockResolvedValue(HOLD);
    renderAdmin(<RetentionSettings />);
    expect(await screen.findByText("Interview IV-0042, Asha Rao")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Place a hold" }));
    const dialog = screen.getByRole("dialog", { name: "Place a hold" });
    await userEvent.type(within(dialog).getByLabelText(/^Find the candidate/), "neha");
    await userEvent.click(within(dialog).getByRole("button", { name: "Search" }));
    await userEvent.click(await within(dialog).findByRole("radio", { name: /Neha Joshi/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Place hold" }));
    expect(retentionApi.placeHold).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Dispute 12");
    await userEvent.click(within(dialog).getByRole("button", { name: "Place hold" }));
    expect(retentionApi.placeHold).toHaveBeenCalledWith("candidate", "c-9", "Dispute 12");
  });
});

describe("Interview briefing", () => {
  it("refuses half a question and saves whole ones", async () => {
    renderAdmin(<BriefingSettings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a question" }));
    await userEvent.type(screen.getByLabelText("Question 2"), "Is parking free?");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(screen.getByText("Give both the question and its answer, or remove it.")).toBeVisible();
    expect(sessionApi.saveInterviewBriefing).not.toHaveBeenCalled();
    await userEvent.type(screen.getAllByLabelText("Answer")[1] as HTMLElement, "Yes.");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(sessionApi.saveInterviewBriefing).toHaveBeenCalledWith({
      instructions: ["Sit somewhere quiet"],
      faq: [
        { question: "Is it remote?", answer: "Hybrid." },
        { question: "Is parking free?", answer: "Yes." },
      ],
    });
  });
});
