import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { renderAdmin } from "@/test/render";
import { AnalyticsView } from "./analytics-page";
import { SAMPLE_ANALYTICS as DATA } from "./sample";

function view(query: Record<string, string | undefined> = {}) {
  return renderAdmin(<AnalyticsView data={DATA} query={query} />);
}

describe("the analytics page", () => {
  it("shows the funnel's nine stages with their counts and the share of the stage before", () => {
    view();
    expect(screen.getByText("Candidate funnel")).toBeInTheDocument();
    expect(screen.getByText("Resumes read")).toBeInTheDocument();
    expect(screen.getByText("Selected, rejected or held")).toBeInTheDocument();
    expect(screen.getAllByText(/of the stage before/).length).toBeGreaterThan(0);
    expect(screen.getByText(/1 selected, 0 rejected, 0 on hold/)).toBeInTheDocument();
  });

  it("says when the figures were counted", () => {
    view();
    expect(screen.getByText(/^Counted at \d{1,2}:\d{2}/)).toBeInTheDocument();
  });

  it("puts every KPI beside its definition, and says where an unmeasured one is measured", () => {
    view();
    expect(screen.getByText("Screening quality")).toBeInTheDocument();
    expect(screen.getByText("How screening_quality is counted.")).toBeInTheDocument();
    expect(screen.getByText("Measured by the health dashboards")).toBeInTheDocument();
    expect(screen.getByText("Measured in crash reporting")).toBeInTheDocument();
    expect(screen.getByText("1,800 s")).toBeInTheDocument();
  });

  it("flags a group under four-fifths and says when one is too small to compare", () => {
    view();
    const table = screen.getByRole("table", { name: /Adverse impact/ });
    const chennai = within(table).getByRole("row", { name: /Chennai/ });
    expect(within(chennai).getByText("0.5: under four-fifths")).toBeInTheDocument();
    const delhi = within(table).getByRole("row", { name: /Delhi/ });
    expect(within(delhi).getByText("Too few to compare")).toBeInTheDocument();
  });

  it("gives the daily chart a text summary and a table", () => {
    view();
    expect(
      screen.getByRole("img", { name: /Applications per day over 2 days, 14 in all/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Applications by day" })).toBeInTheDocument();
  });

  it("links each table's CSV under the page's filters", () => {
    view({ job: "j1", from: "2026-11-01T00:00:00.000Z", to: undefined });
    const link = screen.getByRole("link", { name: /Download Candidate funnel as CSV/ });
    const href = new URL(link.getAttribute("href") ?? "", "https://app.example");
    expect(href.pathname).toBe("/api/v1/analytics/export");
    expect(Object.fromEntries(href.searchParams)).toEqual({
      job: "j1",
      from: "2026-11-01T00:00:00.000Z",
      table: "funnel",
    });
  });

  it("lists what each person did", () => {
    view();
    const table = screen.getByRole("table", { name: /Recruiter activity/ });
    expect(within(table).getByRole("row", { name: /Ravi Kumar 6 1 1 2/ })).toBeInTheDocument();
  });
});

describe("what a reader may see", () => {
  it("offers no CSV to a reader who may not export", () => {
    renderAdmin(<AnalyticsView data={DATA} query={null} />);
    expect(screen.queryByRole("link", { name: /as CSV/ })).not.toBeInTheDocument();
  });

  it("leaves out the candidate and proctoring sections a role doesn't include, and says so", () => {
    renderAdmin(
      <AnalyticsView data={{ ...DATA, withheld: ["candidates", "proctoring"] }} query={{}} />,
    );
    expect(screen.getByRole("note")).toHaveTextContent(/your role doesn't include/);
    expect(screen.queryByText("Candidate funnel")).not.toBeInTheDocument();
    expect(screen.queryByText("Adverse impact")).not.toBeInTheDocument();
    expect(screen.queryByText("Proctoring events")).not.toBeInTheDocument();
    expect(screen.getByText("Product KPIs")).toBeInTheDocument();
  });
});
