import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { answerMessages } from "@/messages/test-data";
import { resetNavigation } from "@/test/navigation";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { EvaluationSheet } from "./evaluation-sheet";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("@/messages/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/messages/api")>()),
  listTemplates: vi.fn(),
  previewMessage: vi.fn(),
  getCandidateEmails: vi.fn(),
}));
vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  getApplicationScreening: vi.fn(),
  verifyRequirement: vi.fn(),
  clearRequirement: vi.fn(),
  actOnApplications: vi.fn(),
  listCandidateNotes: vi.fn(),
  addCandidateNote: vi.fn(),
}));

const EDUCATION: api.EligibilityItem = {
  key: "r-0000000000000001",
  kind: "education",
  label: "Bachelor's degree in Computer Science",
  mandatory: true,
  on_fail: "review",
  if_absent: "review",
  status: "unknown",
  assessed: "unknown",
  code: "absent",
  reason: "The resume lists no education",
  quote: null,
  translation_unsure: false,
  verification: null,
};
const PYTHON_GATE: api.EligibilityItem = {
  key: "s-0000000000000002",
  kind: "skill",
  label: "Python",
  mandatory: true,
  on_fail: "not_eligible",
  if_absent: "fail",
  status: "pass",
  assessed: "fail",
  code: "missing",
  reason: "Not on the resume",
  quote: null,
  translation_unsure: false,
  verification: {
    status: "pass",
    reason: "Confirmed on a call",
    verified_by: "u-1",
    verified_at: "2026-12-17T10:00:00Z",
  },
};

function category(score: number | null, weight: number, contribution: number) {
  return { score, weight, contribution, applicable: score !== null };
}

function screening(
  overrides: Partial<NonNullable<api.ApplicationScreening["result"]>> = {},
): api.ApplicationScreening {
  return {
    application_id: "a-1",
    job_id: "j-1",
    stage: "ranked",
    rank: 1,
    candidate: { id: "c-1", name: "Asha Rao", headline: null, location: null, flags: {} },
    result: {
      id: "r-1",
      score: 63,
      factors: {},
      skill_match: {},
      experience: {},
      strengths: [],
      concerns: [],
      missing: [],
      knockouts: [],
      semantic_similarity: 0.6,
      similarity_status: "ready",
      blind: true,
      job_version: 3,
      config_version: 0,
      prompt_version: "screening-evidence-v1",
      model: "mock-llm",
      created_at: "2026-12-17T00:00:00Z",
      scoring_version: 2,
      match_category: "good",
      relevant_months: 48,
      total_months: 72,
      evidence_coverage: 0.8,
      required_coverage: 0.5,
      warnings: [],
      versions: { scoring: 2 },
      eligibility: { version: 1, status: "needs_review", items: [EDUCATION, PYTHON_GATE] },
      categories: {
        must_have: category(0.7, 35, 25.79),
        experience: category(0.9, 25, 23.68),
        responsibilities: category(0.5, 15, 7.89),
        projects: category(0.5, 10, 5.26),
        education: category(0, 10, 0),
        preferred: category(null, 5, 0),
      },
      criteria: {
        version: 1,
        skills: [
          {
            key: "python",
            name: "Python",
            importance: "required",
            mandatory: true,
            match: "direct",
            via: "Python",
            relation: null,
            level: "professional",
            months: 48,
            last_used: "2024-12",
            status: "match",
            source: "rules",
            verdict: null,
            evidence: [{ quote: "Built payment APIs in Python", level: "professional" }],
          },
          {
            key: "react",
            name: "React",
            importance: "preferred",
            mandatory: false,
            match: "related",
            via: "Next.js",
            relation: "implies",
            level: "professional",
            months: 0,
            last_used: null,
            status: "partial",
            source: "rules",
            verdict: null,
            evidence: [],
          },
          {
            key: "terraform",
            name: "Terraform",
            importance: "required",
            mandatory: false,
            match: "none",
            via: null,
            relation: null,
            level: null,
            months: 0,
            last_used: null,
            status: "no_match",
            source: "rules",
            verdict: null,
            evidence: [],
          },
        ],
        criteria: [
          {
            id: "C1",
            kind: "responsibility",
            ordinal: 0,
            text: "Build payment APIs",
            status: "partial",
            level: "professional",
            evidence: [
              { passage: "P1", kind: "position", ordinal: 0, quote: "Built payment APIs" },
            ],
            reasoning: "Built APIs, but not for card payments",
            confidence: "medium",
            review: false,
            flags: [],
          },
          {
            id: "C2",
            kind: "seniority",
            ordinal: null,
            text: "Works at senior level",
            status: "match",
            level: "professional",
            evidence: [],
            reasoning: "",
            confidence: "low",
            review: true,
            flags: ["contradiction"],
          },
          {
            id: "C3",
            kind: "responsibility",
            ordinal: 1,
            text: "Run on-call",
            status: "unknown",
            level: null,
            evidence: [],
            reasoning: "",
            confidence: null,
            review: false,
            flags: ["not-judged"],
          },
        ],
        experience: {
          relevant_months: 48,
          total_months: 72,
          last_relevant: "2024-12",
          months_since_relevant: 24,
          best_title_similarity: 0.71,
          seniority: { job: "senior", candidate: "mid", from: "years", alignment: "below" },
        },
        passages: {},
        model: "mock-llm",
        prompt_version: "screening-evidence-v1",
      },
      ...overrides,
    },
    history: [],
  };
}

function open(overrides: { canManage?: boolean } = {}) {
  const onClose = vi.fn();
  renderAdmin(
    <EvaluationSheet
      jobId="j-1"
      applicationId="a-1"
      name="Asha Rao"
      rank={1}
      canManage={overrides.canManage ?? true}
      canSchedule={false}
      onSchedule={() => {}}
      onClose={onClose}
    />,
  );
  return onClose;
}

beforeEach(() => {
  resetNavigation("/jobs/j-1", "tab=ranking");
  answerMessages();
  vi.mocked(api.getApplicationScreening).mockResolvedValue(screening());
  vi.mocked(api.listCandidateNotes).mockResolvedValue([]);
  vi.mocked(api.verifyRequirement).mockReset();
  vi.mocked(api.clearRequirement).mockReset();
  vi.mocked(api.actOnApplications).mockReset();
  vi.mocked(api.addCandidateNote).mockReset();
});

describe("EvaluationSheet", () => {
  it("shows the overall match and how the score is made", async () => {
    open();
    const sheet = await screen.findByRole("dialog", { name: "Why Asha Rao ranks #1" });
    const overall = await within(sheet).findByRole("region", { name: "Overall" });
    expect(overall).toHaveTextContent("Match 63");
    expect(overall).toHaveTextContent("Good");
    expect(overall).toHaveTextContent("Needs review");
    expect(overall).toHaveTextContent("Judged 80% of what the job asks");
    const made = within(overall).getByRole("list", { name: "How the score is made" });
    const [mustHave] = within(made).getAllByRole("listitem");
    expect(mustHave).toHaveTextContent("Must-have skills");
    expect(mustHave).toHaveTextContent("25.8 of 36.8 points");
    expect(made).toHaveTextContent("Nothing to judge for this job");
    expect(overall).toHaveTextContent(
      "A category with nothing to judge gives its points to the others.",
    );
  });

  it("shows the similarity, or that it's being rebuilt with another model", async () => {
    open();
    expect(await screen.findByText(/^Similarity to the job: 0\.60\./)).toBeVisible();
    cleanup();
    vi.mocked(api.getApplicationScreening).mockResolvedValue(
      screening({ semantic_similarity: null, similarity_status: "rebuilding" }),
    );
    open();
    expect(
      await screen.findByText("Similarity to the job: being rebuilt with a new AI model"),
    ).toBeVisible();
    expect(screen.queryByText(/Similarity to the job: \d/)).toBeNull();
  });

  it("shows each skill with where the resume shows it", async () => {
    open();
    const skills = await screen.findByRole("region", { name: "Skills" });
    const [python, react, terraform] = within(skills).getAllByRole("listitem");
    expect(python).toHaveTextContent("Python");
    expect(python).toHaveTextContent("Must-have");
    expect(python).toHaveTextContent("Gate");
    expect(python).toHaveTextContent("Used at work");
    expect(python).toHaveTextContent("for 4 years");
    expect(python).toHaveTextContent("“Built payment APIs in Python”");
    expect(react).toHaveTextContent("Related skill: Next.js");
    expect(react).toHaveTextContent("Partly shown");
    expect(terraform).toHaveTextContent("Not on the resume");
    expect(terraform).toHaveTextContent("Not shown");
  });

  it("shows relevant experience in months and the seniority", async () => {
    open();
    const experience = await screen.findByRole("region", { name: "Experience" });
    expect(experience).toHaveTextContent("4 years relevant, of 6 years in all");
    expect(experience).toHaveTextContent("Seniority Mid-level: below what the job asks (Senior)");
    expect(experience).toHaveTextContent("Last relevant work");
  });

  it("shows the AI's judgements with their quotes and flags", async () => {
    open();
    const evidence = await screen.findByRole("region", { name: "AI evidence" });
    expect(evidence).toHaveTextContent("Build payment APIs");
    expect(evidence).toHaveTextContent("Partly shown");
    expect(evidence).toHaveTextContent("Why: Built APIs, but not for card payments");
    expect(evidence).toHaveTextContent("“Built payment APIs”");
    expect(evidence).toHaveTextContent("Contradiction: check by hand");
    expect(evidence).toHaveTextContent("Run on-call");
    expect(evidence).toHaveTextContent("Not judged");
  });

  it("verifies a requirement with a reason, and undoes a verification", async () => {
    const user = userEvent.setup();
    vi.mocked(api.verifyRequirement).mockResolvedValue({
      version: 1,
      status: "pass",
      items: [],
    });
    vi.mocked(api.clearRequirement).mockResolvedValue({ version: 1, status: "fail", items: [] });
    open();
    const requirements = await screen.findByRole("region", { name: "Education and requirements" });
    const [education, gate] = within(requirements).getAllByRole("listitem") as [
      HTMLElement,
      HTMLElement,
    ];
    expect(education).toHaveTextContent("Not stated");
    expect(education).toHaveTextContent("Review if not met");
    await user.click(within(education).getByRole("button", { name: "Mark met" }));
    const save = within(education).getByRole("button", { name: "Save" });
    expect(save).toBeDisabled(); // a verification needs its reason
    await user.type(within(education).getByLabelText("Why"), "Degree certificate seen");
    await user.click(save);
    await waitFor(() =>
      expect(api.verifyRequirement).toHaveBeenCalledWith("a-1", "r-0000000000000001", {
        status: "pass",
        reason: "Degree certificate seen",
      }),
    );
    expect(gate).toHaveTextContent("Verified: Confirmed on a call");
    await user.click(within(gate).getByRole("button", { name: "Undo" }));
    await waitFor(() =>
      expect(api.clearRequirement).toHaveBeenCalledWith("a-1", "s-0000000000000002"),
    );
  });

  it("decides from the sheet, a rejection only with a reason", async () => {
    const user = userEvent.setup();
    vi.mocked(api.actOnApplications).mockResolvedValue({ applications: [], email: null });
    open();
    const decide = await screen.findByRole("region", { name: "Decide" });
    await user.click(within(decide).getByRole("button", { name: "Shortlist…" }));
    const shortlist = await screen.findByRole("dialog", { name: "Shortlist Asha Rao?" });
    await user.click(within(shortlist).getByRole("button", { name: "Shortlist without email" }));
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenCalledWith("j-1", {
        application_ids: ["a-1"],
        action: "shortlist",
      }),
    );
    await user.click(await within(decide).findByRole("button", { name: "Reject…" }));
    const reject = await screen.findByRole("dialog", { name: "Reject Asha Rao?" });
    const confirm = within(reject).getByRole("button", { name: "Reject without email" });
    await user.click(confirm);
    expect(api.actOnApplications).toHaveBeenCalledTimes(1);
    await user.type(within(reject).getByLabelText("Why rejected?"), "No payments work");
    await user.click(confirm);
    await waitFor(() =>
      expect(api.actOnApplications).toHaveBeenCalledWith("j-1", {
        application_ids: ["a-1"],
        action: "reject",
        reason: "No payments work",
      }),
    );
  });

  it("names the keys of its decisions", async () => {
    open();
    const decide = await screen.findByRole("region", { name: "Decide" });
    expect(within(decide).getByRole("button", { name: "Shortlist…" })).toHaveAttribute(
      "aria-keyshortcuts",
      "S",
    );
    expect(within(decide).getByRole("button", { name: "Reject…" })).toHaveAttribute(
      "aria-keyshortcuts",
      "R",
    );
  });

  it("adds a note about the candidate", async () => {
    const user = userEvent.setup();
    vi.mocked(api.addCandidateNote).mockResolvedValue({
      id: "n-1",
      body: "Call back on Monday",
      at_ms: null,
      author_id: "u-1",
      author_name: "Priya",
      created_at: "2026-12-17T10:00:00Z",
    } as api.CandidateNote);
    open();
    const notes = await screen.findByRole("region", { name: "Notes" });
    expect(await within(notes).findByText("No notes yet.")).toBeInTheDocument();
    await user.type(within(notes).getByLabelText("Add a note"), "Call back on Monday");
    await user.click(within(notes).getByRole("button", { name: "Add note" }));
    await waitFor(() =>
      expect(api.addCandidateNote).toHaveBeenCalledWith("c-1", "Call back on Monday"),
    );
  });

  it("opens the resume the ranking was made from", async () => {
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      ...screening(),
      resume: { id: "doc-1", filename: "asha.pdf", can_open: true },
    });
    open();
    const link = await screen.findByRole("link", { name: "Open resume (opens in a new tab)" });
    expect(link).toHaveAttribute("href", "/api/v1/documents/doc-1/download?view=true");
    expect(link).toHaveAttribute("target", "_blank");
  });

  it("offers no resume that can't be opened", async () => {
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      ...screening(),
      resume: { id: "doc-1", filename: "asha.pdf", can_open: false },
    });
    open();
    await screen.findByText("Overall");
    expect(screen.queryByRole("link", { name: /Open resume/ })).toBeNull();
  });

  it("offers no decisions or verification to a reader who may only look", async () => {
    open({ canManage: false });
    await screen.findByRole("region", { name: "Education and requirements" });
    expect(screen.queryByRole("button", { name: "Mark met" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Decide" })).not.toBeInTheDocument();
  });

  it("says when the resume couldn't be read", async () => {
    vi.mocked(api.getApplicationScreening).mockResolvedValue(
      screening({ match_category: "review", warnings: [{ reason: "resume-unread" }] }),
    );
    open();
    expect(
      await screen.findByText("The resume couldn't be read, so nothing here could be judged."),
    ).toBeInTheDocument();
  });

  it("shows a translated resume's own words under each quote", async () => {
    const hindi = "पाइथन में भुगतान एपीआई बनाए";
    const english = screening({ versions: { scoring: 2, language: "hi" } });
    const criteria = english.result?.criteria as { skills: { evidence: object[] }[] };
    vi.mocked(api.getApplicationScreening).mockResolvedValue({
      ...english,
      result: {
        ...(english.result as api.ScreeningResult),
        criteria: {
          ...criteria,
          skills: criteria.skills.map((skill, at) =>
            at === 0
              ? {
                  ...skill,
                  evidence: [
                    {
                      quote: "Built payment APIs in Python",
                      original: hindi,
                      translation_unsure: true,
                    },
                  ],
                }
              : skill,
          ),
        },
      },
    });
    open();
    const skills = await screen.findByRole("region", { name: "Skills" });
    expect(skills).toHaveTextContent("“Built payment APIs in Python”");
    const own = within(skills).getByText(hindi);
    expect(own).toHaveAttribute("lang", "hi");
    expect(skills).toHaveTextContent("This translation may be wrong.");
    expect(screen.getByText(/^This resume is in Hindi\./)).toBeInTheDocument();
    expect(screen.queryByText(/hasn't been tested/)).not.toBeInTheDocument();
  });

  it("asks for a reading by hand when nobody tried the resume's language", async () => {
    vi.mocked(api.getApplicationScreening).mockResolvedValue(
      screening({
        versions: { scoring: 2, language: "und" },
        warnings: [{ reason: "language-untested" }],
      }),
    );
    open();
    expect(
      await screen.findByText(/hasn't been tested with resumes in another language/),
    ).toBeInTheDocument();
  });

  it("says nothing about the language of an English resume", async () => {
    vi.mocked(api.getApplicationScreening).mockResolvedValue(
      screening({ versions: { scoring: 2, language: "en" } }),
    );
    open();
    await screen.findByRole("region", { name: "Skills" });
    expect(screen.queryByText(/This resume is in/)).not.toBeInTheDocument();
  });
});
