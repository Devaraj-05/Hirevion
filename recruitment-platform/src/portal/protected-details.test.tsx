import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { deleteProtectedDetails, type ProtectedDetails, saveProtectedDetails } from "./api";
import { ProtectedDetailsForm } from "./protected-details";

vi.mock("./api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./api")>()),
  saveProtectedDetails: vi.fn(),
  deleteProtectedDetails: vi.fn(),
}));

const ASKED: ProtectedDetails = {
  questions: [
    { question: "sex", options: ["female", "male", "another"] },
    { question: "disability", options: ["yes", "no"] },
  ],
  declined: "prefer_not_to_say",
  answers: {},
  answered_on: null,
  keep_until: null,
  keep_days: 730,
  notice_version: "v-1",
  notice: ["Answering is your choice."],
};
const KEPT: ProtectedDetails = {
  ...ASKED,
  answers: { sex: "female" },
  answered_on: "2026-12-20",
  keep_until: "2028-12-19",
};

beforeEach(() => {
  vi.mocked(saveProtectedDetails).mockReset();
  vi.mocked(deleteProtectedDetails).mockReset();
});

describe("details for fairness checks", () => {
  it("chooses nothing for them and lets every question be declined", () => {
    renderWithIntl(<ProtectedDetailsForm details={ASKED} />);
    for (const radio of screen.getAllByRole("radio")) expect(radio).not.toBeChecked();
    expect(screen.getAllByRole("radio", { name: "I'd rather not say" })).toHaveLength(2);
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save my answers" })).toBeDisabled();
  });

  it("saves nothing without their agreement, and then only what they answered", async () => {
    vi.mocked(saveProtectedDetails).mockResolvedValue({ ok: true, details: KEPT });
    renderWithIntl(<ProtectedDetailsForm details={ASKED} />);
    await userEvent.click(screen.getByRole("radio", { name: "Female" }));
    await userEvent.click(screen.getByRole("button", { name: "Save my answers" }));
    expect(saveProtectedDetails).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Tick the box if you agree");
    await userEvent.click(screen.getByRole("checkbox"));
    await userEvent.click(screen.getByRole("button", { name: "Save my answers" }));
    expect(saveProtectedDetails).toHaveBeenCalledWith({ sex: "female", disability: null }, "v-1");
    expect(await screen.findByText(/Your answers are deleted on 19 December 2028/)).toBeVisible();
  });

  it("lets an answer be cleared again", async () => {
    renderWithIntl(<ProtectedDetailsForm details={KEPT} />);
    const sex = screen.getByRole("group", { name: "Sex" });
    expect(within(sex).getByRole("radio", { name: "Female" })).toBeChecked();
    await userEvent.click(within(sex).getByRole("button", { name: "Clear this answer" }));
    expect(within(sex).getByRole("radio", { name: "Female" })).not.toBeChecked();
  });

  it("deletes everything at once", async () => {
    vi.mocked(deleteProtectedDetails).mockResolvedValue("ok");
    renderWithIntl(<ProtectedDetailsForm details={KEPT} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete my answers" }));
    expect(await screen.findByText("Your answers are deleted.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Delete my answers" })).toBeNull();
    expect(screen.getByRole("radio", { name: "Female" })).not.toBeChecked();
  });

  it("still shows and deletes earlier answers after the company stopped asking", () => {
    renderWithIntl(<ProtectedDetailsForm details={{ ...KEPT, questions: [] }} />);
    expect(screen.getByRole("button", { name: "Delete my answers" })).toBeEnabled();
    expect(screen.getByText("The company has stopped asking for these details.")).toBeVisible();
  });
});
