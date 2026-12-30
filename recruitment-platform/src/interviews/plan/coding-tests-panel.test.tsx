import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderAdmin } from "@/test/render";
import { CodingTestsPanel } from "./coding-tests-panel";
import * as api from "./plan-api";

vi.setConfig({ testTimeout: 20_000 });
vi.mock("./plan-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./plan-api")>()),
  getCodingTests: vi.fn(),
  saveCodingTests: vi.fn(),
}));

const APPROACH: api.CodingApproach = {
  name: "One pass",
  how: "Remember the biggest number so far.",
  time: "O(n)",
  space: "O(1)",
  key_ideas: ["Start from the first"],
  mistakes: [],
  solution: "def biggest(numbers):\n    return max(numbers)\n",
};
const TESTS: api.CodingTests = {
  id: "kit-1",
  status: "ready",
  problems: [],
  version: 2,
  query: false,
  signature: null,
  any_order: false,
  approaches: [APPROACH],
  tests: [
    { name: "The example", kind: "visible", args: "[[1, 3, 2]]", expected: "3" },
    { name: "A long list", kind: "large", args: '[{"$make": "ints"}]', expected: "" },
  ],
  edited_by: null,
  checked_at: "2026-12-23T10:00:00Z",
};

async function open() {
  await userEvent.click(screen.getByText("Tests and accepted approaches"));
}

beforeEach(() => {
  vi.mocked(api.getCodingTests).mockReset().mockResolvedValue(TESTS);
  vi.mocked(api.saveCodingTests).mockReset();
});

describe("CodingTestsPanel", () => {
  it("reads them when it's opened: the state, the approaches' complexity and the tests", async () => {
    renderAdmin(<CodingTestsPanel id="iv-1" canEdit={false} />);
    expect(api.getCodingTests).not.toHaveBeenCalled();
    await open();
    expect(await screen.findByText("Ready")).toBeVisible();
    expect(screen.getByText("Time O(n), memory O(1)")).toBeVisible();
    expect(screen.getByText("Example the candidate sees")).toBeVisible();
    expect(screen.getByText(/what the approaches give/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Change them" })).toBeNull();
  });

  it("says why they can't be used", async () => {
    vi.mocked(api.getCodingTests).mockResolvedValue({
      ...TESTS,
      status: "needs_person",
      problems: ["“One pass” gives 4 for “The example”, not 3"],
    });
    renderAdmin(<CodingTestsPanel id="iv-1" canEdit />);
    await open();
    expect(await screen.findByText("Needs a person")).toBeVisible();
    expect(screen.getByText(/gives 4 for “The example”/)).toBeVisible();
  });

  it("saves a change against the version it was read at, and says they're being checked", async () => {
    vi.mocked(api.saveCodingTests).mockResolvedValue({ ...TESTS, status: "checking", version: 3 });
    renderAdmin(<CodingTestsPanel id="iv-1" canEdit />);
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Change them" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Add a test" }));
    // A test without a name can't be saved.
    expect(dialog.getByRole("button", { name: "Save and check" })).toBeDisabled();
    const names = dialog.getAllByRole("textbox", { name: "Name" });
    await userEvent.type(names[names.length - 1] as HTMLElement, "Only one number");
    await userEvent.click(dialog.getByRole("button", { name: "Save and check" }));
    await waitFor(() => expect(api.saveCodingTests).toHaveBeenCalled());
    expect(api.saveCodingTests).toHaveBeenCalledWith("kit-1", {
      version: 2,
      any_order: false,
      approaches: [APPROACH],
      tests: [
        ...TESTS.tests,
        { name: "Only one number", kind: "hidden", args: "[]", expected: "" },
      ],
    });
    expect(await screen.findByText("Being checked")).toBeVisible();
  });

  it("keeps the words when the API refuses them, with its reason", async () => {
    vi.mocked(api.saveCodingTests).mockRejectedValue(
      new ApiProblem({
        type: "about:blank",
        title: "Unprocessable",
        status: 422,
        code: "not-json",
        detail: "“The example”: the result isn't valid JSON",
      }),
    );
    renderAdmin(<CodingTestsPanel id="iv-1" canEdit />);
    await open();
    await userEvent.click(await screen.findByRole("button", { name: "Change them" }));
    const dialog = within(await screen.findByRole("dialog"));
    await userEvent.click(dialog.getByRole("button", { name: "Save and check" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("isn't valid JSON");
  });
});
