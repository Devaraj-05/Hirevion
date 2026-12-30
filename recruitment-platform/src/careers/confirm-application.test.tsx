import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderWithIntl } from "@/test/render";
import { ConfirmApplication } from "./confirm-application";
import type { Confirmation } from "./server";

const WAITING: Confirmation = {
  state: "waiting",
  job_title: "Backend Engineer",
  company: "Acme",
  email: "asha@example.test",
  filename: "cv.pdf",
  account_token: null,
};

afterEach(() => vi.unstubAllGlobals());

function answers(body: object, status = 200) {
  const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}

describe("confirming an application", () => {
  it("changes nothing until the button is pressed, then offers a password", async () => {
    const fetcher = answers({ ...WAITING, state: "confirmed", account_token: "acc" });
    const { container } = renderWithIntl(<ConfirmApplication token="t1" initial={WAITING} />);
    expect(container.querySelector("form")).toHaveAttribute(
      "action",
      "/api/v1/careers/confirmations/t1",
    );
    expect(fetcher).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Confirm my application" }));
    expect(await screen.findByRole("heading", { name: "We have your application" })).toHaveFocus();
    expect(screen.getByRole("link", { name: "Choose a password" })).toHaveAttribute(
      "href",
      "/invitation/acc",
    );
  });

  it("says so when it didn't work, and can be tried again", async () => {
    answers({ code: "internal-error" }, 500);
    renderWithIntl(<ConfirmApplication token="t1" initial={WAITING} />);
    await userEvent.click(screen.getByRole("button", { name: "Confirm my application" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That didn't work");
    expect(screen.getByRole("button", { name: "Confirm my application" })).toBeEnabled();
  });

  it("tells someone who had applied before", () => {
    renderWithIntl(<ConfirmApplication token="t1" initial={{ ...WAITING, state: "repeated" }} />);
    expect(screen.getByText(/You had already applied for Backend Engineer/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Sign in to follow it" })).toHaveAttribute(
      "href",
      "/applications",
    );
  });
});
