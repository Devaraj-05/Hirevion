import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderAdmin } from "@/test/render";
import { AiLimits } from "./ai-limits";

describe("what the AI's scores can and can't tell", () => {
  it("says what a resume score misses and that the decision is the reader's", async () => {
    const user = userEvent.setup();
    renderAdmin(<AiLimits about="screening" />);
    const open = screen.getByRole("button", { name: "How far to trust these scores" });
    await user.click(open);
    const dialog = await screen.findByRole("dialog", { name: "How far to trust these scores" });
    expect(within(dialog).getByText(/reads only what the resume says/)).toBeVisible();
    expect(within(dialog).getByText(/Nobody is rejected by the AI/)).toBeVisible();
    await user.click(within(dialog).getAllByRole("button", { name: "Close" })[0] as HTMLElement);
    expect(open).toHaveFocus();
  });

  it("says that an interview's signals aren't proof, and that no emotion is read", async () => {
    const user = userEvent.setup();
    renderAdmin(<AiLimits about="interview" />);
    await user.click(screen.getByRole("button", { name: "How far to trust these scores" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/emotions and character are never judged/)).toBeVisible();
    expect(within(dialog).getByText(/not proof/)).toBeVisible();
  });
});
