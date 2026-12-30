import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { FileDrop } from "./file-drop";
import { GroupedTable } from "./grouped-table";
import { PageControls } from "./page-controls";
import { PipelineStrip } from "./pipeline-strip";

const COUNTS = { resumes: 312, ranked: 180, interviews: 24, completed: 0, selected: 0 };

describe("PipelineStrip", () => {
  it("names every stage with its count", () => {
    renderWithIntl(<PipelineStrip counts={COUNTS} />);
    const strip = screen.getByRole("group", { name: "Where this job stands" });
    const terms = within(strip)
      .getAllByRole("term")
      .map((term) => term.textContent);
    const values = within(strip)
      .getAllByRole("definition")
      .map((value) => value.textContent);
    expect(terms).toEqual(["Resumes", "Ranked", "Interviews", "Completed", "Selected"]);
    expect(values).toEqual(["312", "180", "24", "0", "0"]);
  });

  it("colours a stage only when somebody is in it", () => {
    // Nobody was uploaded to this job, yet two were invited to an interview.
    const counts = { resumes: 0, ranked: 0, interviews: 2, completed: 0, selected: 1 };
    renderWithIntl(<PipelineStrip counts={counts} compact />);
    const filled = screen
      .getAllByTestId("pipeline-stage")
      .map((stage) => stage.getAttribute("data-filled"));
    expect(filled).toEqual(["false", "false", "true", "false", "true"]);
  });

  it("opens the place each count comes from, where the reader may go", () => {
    renderWithIntl(
      <PipelineStrip
        counts={COUNTS}
        links={{ resumes: "/jobs/j-1?tab=resumes", ranked: "/jobs/j-1?tab=ranking" }}
      />,
    );
    expect(screen.getByRole("link", { name: "Resumes: 312. Open" })).toHaveAttribute(
      "href",
      "/jobs/j-1?tab=resumes",
    );
    expect(screen.getByRole("link", { name: "Ranked: 180. Open" })).toHaveAttribute(
      "href",
      "/jobs/j-1?tab=ranking",
    );
    expect(screen.getAllByRole("link")).toHaveLength(2);
  });
});

describe("FileDrop", () => {
  it("takes chosen and dropped files", async () => {
    const onFiles = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(
      <FileDrop label="Upload job descriptions" hint="PDF, Word" accept=".pdf" onFiles={onFiles} />,
    );
    const file = new File(["x"], "job.pdf", { type: "application/pdf" });
    await user.upload(screen.getByLabelText("Choose files"), file);
    expect(onFiles).toHaveBeenLastCalledWith([file]);

    const zone = screen.getByRole("region", { name: "Upload job descriptions" });
    fireEvent.drop(zone, { dataTransfer: { files: [file] } });
    expect(onFiles).toHaveBeenCalledTimes(2);
    expect(screen.getByText("PDF, Word")).toBeInTheDocument();
  });

  it("takes nothing while disabled", () => {
    const onFiles = vi.fn();
    renderWithIntl(<FileDrop label="Upload" hint="" accept="" onFiles={onFiles} disabled />);
    fireEvent.drop(screen.getByRole("region", { name: "Upload" }), {
      dataTransfer: { files: [new File(["x"], "a.txt")] },
    });
    expect(onFiles).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Choose files")).toBeDisabled();
  });
});

describe("GroupedTable", () => {
  const rows = [
    { id: "a", name: "Asha" },
    { id: "b", name: "Ravi" },
  ];

  it("sorts by the headings that can, says which one is sorted, and asks to sort by another", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    renderWithIntl(
      <GroupedTable
        caption="People"
        columns={[
          { id: "name", header: "Name", cell: (row) => row.name, sort: "asc" },
          { id: "waiting", header: "Waiting", cell: () => 3, sort: "desc" },
          { id: "note", header: "Note", cell: () => "" },
        ]}
        rows={rows}
        getRowId={(row) => row.id}
        sorted="waiting"
        onSort={onSort}
      />,
    );
    const [name, waiting, note] = screen.getAllByRole("columnheader") as HTMLElement[];
    expect(name).toHaveAttribute("aria-sort", "none");
    expect(waiting).toHaveAttribute("aria-sort", "descending");
    expect(note).not.toHaveAttribute("aria-sort");
    expect(within(note as HTMLElement).queryByRole("button")).toBeNull();
    await user.click(within(name as HTMLElement).getByRole("button", { name: "Name" }));
    expect(onSort).toHaveBeenCalledWith("name");
  });

  it("renders a captioned table, its empty state and its footer", () => {
    const { rerender } = renderWithIntl(
      <GroupedTable
        caption="People"
        columns={[{ id: "name", header: "Name", cell: (row) => row.name }]}
        rows={rows}
        getRowId={(row) => row.id}
        empty="Nobody yet"
        footer="Footer"
      />,
    );
    const table = screen.getByRole("table", { name: "People" });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(screen.getByText("Footer")).toBeInTheDocument();
    rerender(
      <GroupedTable
        caption="People"
        columns={[{ id: "name", header: "Name", cell: (row: { name: string }) => row.name }]}
        rows={[]}
        getRowId={(row: { name: string }) => row.name}
        empty="Nobody yet"
      />,
    );
    expect(screen.getByText("Nobody yet")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});

describe("PageControls", () => {
  it("says which rows are shown and moves between pages", async () => {
    const onNext = vi.fn();
    const onPageSize = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(
      <PageControls
        pageIndex={1}
        pageSize={25}
        rowsOnPage={25}
        total={312}
        hasPrevious
        hasNext
        onPrevious={vi.fn()}
        onNext={onNext}
        onPageSize={onPageSize}
      />,
    );
    expect(screen.getByText("26–50 of 312")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(onNext).toHaveBeenCalled();
    await user.selectOptions(screen.getByLabelText("Rows per page"), "100");
    expect(onPageSize).toHaveBeenCalledWith(100);
  });

  it("stays out of the way for a short list", () => {
    renderWithIntl(
      <PageControls
        pageIndex={0}
        pageSize={25}
        rowsOnPage={3}
        total={3}
        hasPrevious={false}
        hasNext={false}
        onPrevious={vi.fn()}
        onNext={vi.fn()}
        onPageSize={vi.fn()}
      />,
    );
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });
});
