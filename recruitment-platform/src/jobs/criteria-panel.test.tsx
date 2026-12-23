import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as screeningApi from "@/screening/api";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { CriteriaPanel } from "./criteria-panel";
import { ScoringPanel } from "./scoring-panel";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getCriteria: vi.fn(),
  getMustHaves: vi.fn(),
  saveCriteria: vi.fn(),
}));
vi.mock("@/screening/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/screening/api")>()),
  getScreeningConfig: vi.fn(),
  saveScreeningConfig: vi.fn(),
  resetScreeningConfig: vi.fn(),
}));

function skill(name: string, overrides: Partial<api.CriteriaSkill> = {}): api.CriteriaSkill {
  return {
    name,
    skill_id: null,
    importance: "required",
    min_years: null,
    kind: "technical",
    weight: 1,
    mandatory: false,
    min_evidence: "any",
    alternatives: [],
    quote: null,
    origin: "jd",
    ...overrides,
  };
}

const CRITERIA: api.JobCriteria = {
  version: 4,
  skills: [
    skill("Python", { mandatory: true, min_evidence: "professional", weight: 3, min_years: 3 }),
    skill("Kubernetes", { alternatives: ["Nomad"] }),
    skill("Go", { importance: "preferred" }),
  ],
  requirements: [
    {
      kind: "education",
      statement: "Bachelor's degree in Computer Science",
      rule: { level: "bachelor", fields: ["Computer Science"] },
      mandatory: true,
      on_fail: "review",
      if_absent: "review",
      quote: null,
      origin: "jd",
    },
  ],
  alternative_titles: ["API Engineer"],
  seniority: "senior",
  industry: "Payments",
  experience_min: 4,
  experience_max: null,
};

const CONFIG: screeningApi.ScreeningConfig = {
  weights: {
    must_have: 35,
    experience: 25,
    responsibilities: 15,
    projects: 10,
    education: 10,
    preferred: 5,
  },
  credits: {
    professional: 1,
    internship: 0.85,
    project: 0.7,
    mentioned: 0.35,
    related: 0.3,
    implies: 0.25,
    partial: 0.5,
    below_minimum: 0.5,
    stale: 0.8,
  },
  thresholds: { strong: 80, good: 65, partial: 45, coverage: 0.4 },
  policies: { gate_skills: "not_eligible" },
  blind: true,
  version: 2,
  inherited: false,
  source: "job",
};

function mustHaves(names: string[], found: Partial<api.MustHaves> = {}): api.MustHaves {
  return {
    limit: 5,
    checked: 0,
    turned_away: 0,
    warnings: [],
    items: names.map((name) => ({
      key: name,
      kind: "skill",
      label: name,
      on_fail: "not_eligible",
      failed: 0,
      alone: 0,
    })),
    ...found,
  };
}

beforeEach(() => {
  resetNavigation("/jobs/j-1", "");
  vi.mocked(api.getCriteria).mockResolvedValue(CRITERIA);
  vi.mocked(api.getMustHaves).mockResolvedValue(mustHaves(["Python"]));
  vi.mocked(api.saveCriteria).mockReset();
  vi.mocked(screeningApi.getScreeningConfig).mockResolvedValue(CONFIG);
  vi.mocked(screeningApi.saveScreeningConfig).mockReset();
  vi.mocked(screeningApi.resetScreeningConfig).mockReset();
});

describe("CriteriaPanel", () => {
  it("shows what candidates are matched on", async () => {
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    const panel = await screen.findByRole("region", { name: "Matching criteria" });
    const skills = await within(panel).findByRole("list", { name: "Skills" });
    const [python, kubernetes] = within(skills).getAllByRole("listitem");
    expect(python).toHaveTextContent("Python");
    expect(python).toHaveTextContent("Gate");
    expect(python).toHaveTextContent("At work");
    expect(python).toHaveTextContent("3+ yrs");
    expect(python).toHaveTextContent("Weight 3");
    expect(kubernetes).toHaveTextContent("Or: Nomad");
    const requirements = within(panel).getByRole("list", { name: "Requirements" });
    expect(requirements).toHaveTextContent("Bachelor's degree in Computer Science");
    expect(requirements).toHaveTextContent("Review if not met");
    expect(panel).toHaveTextContent("Senior");
    expect(panel).toHaveTextContent("API Engineer");
  });

  it("edits the gates, weights and requirements, and saves them all", async () => {
    const user = userEvent.setup();
    vi.mocked(api.saveCriteria).mockResolvedValue(CRITERIA);
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Edit criteria" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit matching criteria" });
    await user.click(within(sheet).getByRole("checkbox", { name: "Kubernetes is a gate" }));
    await user.selectOptions(within(sheet).getByLabelText("Weight of Go"), "4");
    await user.selectOptions(
      within(sheet).getAllByLabelText("If not met")[0] as HTMLElement,
      "flag",
    );
    await user.click(within(sheet).getByRole("button", { name: "Add requirement" }));
    const statements = within(sheet).getAllByLabelText("Requirement");
    await user.type(statements.at(-1) as HTMLElement, "Willing to work rotational shifts");
    await user.click(within(sheet).getByRole("button", { name: "Save criteria" }));
    await waitFor(() => expect(api.saveCriteria).toHaveBeenCalledTimes(1));
    const [jobId, body] = vi.mocked(api.saveCriteria).mock.calls[0] as [string, api.CriteriaBody];
    expect(jobId).toBe("j-1");
    expect(body.skills.map((s) => [s.name, s.mandatory, s.weight])).toEqual([
      ["Python", true, 3],
      ["Kubernetes", true, 1],
      ["Go", false, 4],
    ]);
    expect(body.requirements.map((r) => [r.kind, r.statement, r.on_fail])).toEqual([
      ["education", "Bachelor's degree in Computer Science", "flag"],
      ["custom", "Willing to work rotational shifts", "not_eligible"],
    ]);
  });

  it("offers no editing to a reader who may not edit the job", async () => {
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit={false} />);
    await screen.findByRole("region", { name: "Matching criteria" });
    expect(screen.queryByRole("button", { name: "Edit criteria" })).not.toBeInTheDocument();
  });
});

describe("ScoringPanel", () => {
  it("shows how matches are weighed", async () => {
    renderAdmin(<ScoringPanel jobId="j-1" canEdit />);
    const panel = await screen.findByRole("region", { name: "Scoring" });
    expect(await within(panel).findByText("This job's own settings")).toBeInTheDocument();
    const weights = within(panel).getByRole("list", { name: "Weights" });
    expect(weights).toHaveTextContent("Must-have skills35%");
    expect(panel).toHaveTextContent("Strong from 80");
    expect(panel).toHaveTextContent("Not eligible if not met");
    expect(panel).toHaveTextContent("Screened blind");
  });

  it("saves weights that add up to 100, and goes back to the default", async () => {
    const user = userEvent.setup();
    vi.mocked(screeningApi.saveScreeningConfig).mockResolvedValue(CONFIG);
    vi.mocked(screeningApi.resetScreeningConfig).mockResolvedValue({
      ...CONFIG,
      inherited: true,
      source: "organization",
    });
    renderAdmin(<ScoringPanel jobId="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Edit scoring" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit scoring" });
    const mustHave = within(sheet).getByLabelText("Weight of Must-have skills");
    await user.clear(mustHave);
    await user.type(mustHave, "45");
    expect(within(sheet).getByText("The weights must add up to 100.")).toBeInTheDocument();
    const save = within(sheet).getByRole("button", { name: "Save scoring" });
    expect(save).toBeDisabled();
    const experience = within(sheet).getByLabelText("Weight of Relevant experience");
    await user.clear(experience);
    await user.type(experience, "15");
    expect(save).toBeEnabled();
    await user.click(save);
    await waitFor(() =>
      expect(screeningApi.saveScreeningConfig).toHaveBeenCalledWith(
        "j-1",
        expect.objectContaining({
          weights: expect.objectContaining({ must_have: 45, experience: 15 }),
          thresholds: { strong: 80, good: 65, partial: 45, coverage: 0.4 },
          policies: { gate_skills: "not_eligible" },
        }),
      ),
    );
    await user.click(await screen.findByRole("button", { name: "Edit scoring" }));
    const again = await screen.findByRole("dialog", { name: "Edit scoring" });
    await user.click(within(again).getByRole("button", { name: "Use the organisation's default" }));
    await waitFor(() => expect(screeningApi.resetScreeningConfig).toHaveBeenCalledWith("j-1"));
  });
});

describe("the gates' warning", () => {
  it("says nothing about a few gates nobody was checked against", async () => {
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    await screen.findByRole("list", { name: "Skills" });
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
    expect(screen.queryByText(/turn away/)).not.toBeInTheDocument();
  });

  it("says how many a few gates turn away, without a warning", async () => {
    vi.mocked(api.getMustHaves).mockResolvedValue(
      mustHaves(["Python"], { checked: 50, turned_away: 12 }),
    );
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    expect(
      await screen.findByText("The gates turn away 12 of 50 ranked people."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("warns with the reason, and names the gates that turn people away alone", async () => {
    const names = ["Python", "Kafka", "Rust", "Go", "Scala", "SQL"];
    const found = mustHaves(names, {
      checked: 50,
      turned_away: 43,
      warnings: ["too_many", "turns_most_away"],
    });
    found.items = found.items.map((item) =>
      item.label === "Kafka" ? { ...item, failed: 30, alone: 9 } : item,
    );
    vi.mocked(api.getMustHaves).mockResolvedValue(found);
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent("6 gates are too many");
    expect(note).toHaveTextContent("only 38 of 100 meet all 6");
    expect(note).toHaveTextContent("43 of 50");
    expect(within(note).getByText("Kafka: 9 people")).toBeInTheDocument();
  });

  it("warns while the gates are being chosen, before they're saved", async () => {
    const user = userEvent.setup();
    vi.mocked(api.getMustHaves).mockResolvedValue(mustHaves(["Python"], { limit: 2 }));
    renderAdmin(<CriteriaPanel jobId="j-1" canEdit />);
    await user.click(await screen.findByRole("button", { name: "Edit criteria" }));
    const sheet = await screen.findByRole("dialog", { name: "Edit matching criteria" });
    // Python and the degree are gates already; a third is one too many here.
    expect(within(sheet).queryByRole("note")).not.toBeInTheDocument();
    await user.click(within(sheet).getByRole("checkbox", { name: "Go is a gate" }));
    expect(await within(sheet).findByRole("note")).toHaveTextContent("3 gates are too many");
    await user.click(within(sheet).getByRole("checkbox", { name: "Go is a gate" }));
    await waitFor(() => expect(within(sheet).queryByRole("note")).not.toBeInTheDocument());
  });
});
