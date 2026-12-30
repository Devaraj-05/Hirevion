import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import * as api from "./api";
import { GroupFigures } from "./group-figures";

vi.setConfig({ testTimeout: 20_000 });

vi.mock("./api", async (original) => ({
  ...(await original<typeof api>()),
  getProtectedSettings: vi.fn(),
  getGroupFigures: vi.fn(),
  exportAuditFigures: vi.fn(),
}));

function group(overrides: Partial<api.FairnessGroup>): api.FairnessGroup {
  return {
    group: "female",
    people: 40,
    went_on: 12,
    shown: "exact",
    rate: 0.3,
    low: 0.18,
    high: 0.45,
    impact_ratio: 0.6,
    ratio_exact: true,
    flagged: true,
    p_value: 0.031,
    share: 0.4,
    ...overrides,
  };
}

const DATA: api.GroupFigures = {
  year: 2026,
  as_of: "2026-12-01",
  least_group: 10,
  people: 130,
  answered: 100,
  questions: [
    {
      question: "sex",
      steps: [
        {
          step: "shortlisted",
          people: 130,
          went_on: 50,
          median: null,
          groups: [
            group({}),
            group({
              group: "male",
              people: 60,
              went_on: 30,
              rate: 0.5,
              impact_ratio: 1,
              flagged: false,
              p_value: null,
            }),
            group({
              group: "another",
              people: null,
              went_on: null,
              shown: "hidden",
              rate: null,
              low: null,
              high: null,
              impact_ratio: null,
              flagged: null,
              p_value: null,
              share: null,
            }),
          ],
          unknown: null,
        },
        {
          step: "selected",
          people: 40,
          went_on: 6,
          median: null,
          groups: [
            group({
              shown: "at_most",
              went_on: null,
              rate: 0.25,
              low: null,
              high: null,
              impact_ratio: 0.7,
              ratio_exact: false,
              flagged: true,
              p_value: null,
            }),
          ],
          unknown: 12,
        },
      ],
      gaps: {
        resume_score: [
          { group: "female", people: 40, average: 61.2, difference: -3.4, low: -7.1, high: 0.3 },
        ],
      },
    },
  ],
};

beforeEach(() => {
  vi.mocked(api.getProtectedSettings)
    .mockReset()
    .mockResolvedValue({ enabled: true } as api.ProtectedSettings);
  vi.mocked(api.getGroupFigures).mockReset().mockResolvedValue(DATA);
  vi.mocked(api.exportAuditFigures)
    .mockReset()
    .mockResolvedValue(new Blob(["a"]));
});

describe("how groups fare", () => {
  it("shows rates and impact ratios, and marks one under four fifths", async () => {
    renderAdmin(<GroupFigures thisYear={2026} />);
    const table = await screen.findByRole("table", { name: /Resume to shortlist/ });
    const women = within(table).getByRole("row", { name: /^Female/ });
    expect(women).toHaveTextContent("30%");
    expect(women).toHaveTextContent("0.6");
    expect(women).toHaveTextContent("Look into it");
    expect(women).toHaveTextContent("Hardly luck (p 0.031)");
    expect(within(table).getByRole("row", { name: /^Male/ })).toHaveTextContent(
      "Within four fifths",
    );
  });

  it("says a small group is hidden and gives no number for it", async () => {
    renderAdmin(<GroupFigures thisYear={2026} />);
    const table = await screen.findByRole("table", { name: /Resume to shortlist/ });
    const few = within(table).getByRole("row", { name: /^Another/ });
    expect(few).toHaveTextContent("Under 10, or hidden");
    expect(few).toHaveTextContent("Can't be said");
    expect(few.textContent).not.toMatch(/%/);
    expect(screen.getByText(/How many didn't answer is hidden/)).toBeInTheDocument();
  });

  it("says at most when the exact rate would give people away", async () => {
    renderAdmin(<GroupFigures thisYear={2026} />);
    const table = await screen.findByRole("table", { name: /Interview to selected/ });
    const women = within(table).getByRole("row", { name: /^Female/ });
    expect(women).toHaveTextContent("at most 25%");
    expect(women).toHaveTextContent("at most 0.7");
  });

  it("gives a score gap with its range, and says when there may be none", async () => {
    renderAdmin(<GroupFigures thisYear={2026} />);
    const line = await screen.findByText(/61\.2 on average/);
    expect(line).toHaveTextContent("-3.4 against everybody else (likely -7.1 to +0.3)");
    expect(line).toHaveTextContent("There may be no difference.");
  });

  it("reads another year and gives that year's file", async () => {
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }),
    );
    renderAdmin(<GroupFigures thisYear={2026} />);
    await screen.findByRole("table", { name: /Resume to shortlist/ });
    await userEvent.selectOptions(screen.getByLabelText("Applied in"), "2025");
    await waitFor(() => expect(api.getGroupFigures).toHaveBeenLastCalledWith(2025));
    const download = screen.getByRole("button", { name: "Bias audit CSV" });
    await waitFor(() => expect(download).toBeEnabled());
    await userEvent.click(download);
    await waitFor(() => expect(api.exportAuditFigures).toHaveBeenCalledWith(2025));
  });

  it("asks for no figures while candidates aren't asked, and points at the settings", async () => {
    vi.mocked(api.getProtectedSettings).mockResolvedValue({
      enabled: false,
    } as api.ProtectedSettings);
    renderAdmin(<GroupFigures thisYear={2026} />);
    expect(await screen.findByRole("link", { name: "Open the settings" })).toHaveAttribute(
      "href",
      "/settings/protected-details",
    );
    expect(api.getGroupFigures).not.toHaveBeenCalled();
  });

  it("shows nothing before enough people have answered", async () => {
    vi.mocked(api.getGroupFigures).mockResolvedValue({
      ...DATA,
      as_of: null,
      answered: null,
      questions: [],
    });
    renderAdmin(<GroupFigures thisYear={2026} />);
    expect(await screen.findByText(/at least 10 people/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByRole("button", { name: "Bias audit CSV" })).toBeDisabled();
  });
});
