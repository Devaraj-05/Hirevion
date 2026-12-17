import { ApiProblem } from "@hirevion/api-client";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { startSsoStepUp, stepUp } from "@/auth/api";
import { confirmWithPasskey } from "@/auth/passkeys";
import type { SignInMethods } from "@/auth/permissions";
import { renderWithIntl } from "@/test/render";
import { StepUpProvider, useStepUp } from "./step-up";

// Dialogs typed into by userEvent take longer than the default 5 s when the whole suite runs.
vi.setConfig({ testTimeout: 15_000 });

vi.mock("@/auth/api", () => ({ stepUp: vi.fn(), startSsoStepUp: vi.fn() }));
vi.mock("@/auth/passkeys", () => ({ confirmWithPasskey: vi.fn() }));

function problem(code: string, status = 403) {
  return new ApiProblem({ type: `urn:hirevion:problem:${code}`, title: code, status, code });
}

/** A button that runs `call` through step-up and shows what came of it. */
function Harness({ call }: { call: () => Promise<string> }) {
  const withStepUp = useStepUp();
  const [outcome, setOutcome] = useState("");
  return (
    <>
      <button
        type="button"
        onClick={() =>
          withStepUp(call).then(setOutcome, (error: unknown) =>
            setOutcome(error instanceof ApiProblem ? `refused: ${error.code}` : "failed"),
          )
        }
      >
        Change roles
      </button>
      <output>{outcome}</output>
    </>
  );
}

function setup(
  call: () => Promise<string>,
  methods?: SignInMethods,
  onRedirect: (target: string) => void = vi.fn(),
) {
  const user = userEvent.setup();
  renderWithIntl(
    <StepUpProvider methods={methods} onRedirect={onRedirect}>
      <Harness call={call} />
    </StepUpProvider>,
  );
  return user;
}

beforeEach(() => {
  vi.mocked(stepUp).mockReset();
  vi.mocked(startSsoStepUp).mockReset();
  vi.mocked(confirmWithPasskey).mockReset();
});

describe("step-up", () => {
  it("asks for the password once, then retries the change", async () => {
    const call = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(problem("step-up-required"))
      .mockResolvedValueOnce("saved");
    vi.mocked(stepUp).mockResolvedValue({ ok: true });
    const user = setup(call);

    await user.click(screen.getByRole("button", { name: "Change roles" }));
    const dialog = await screen.findByRole("dialog", { name: "Confirm your password" });
    expect(dialog).toBeInTheDocument();
    await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await user.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("saved"));
    expect(stepUp).toHaveBeenCalledWith("correct horse battery staple");
    expect(call).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the dialog open after a wrong password", async () => {
    vi.mocked(stepUp).mockResolvedValue({ ok: false, reason: "wrong" });
    const user = setup(() => Promise.reject(problem("step-up-required")));

    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await user.type(await screen.findByLabelText("Password"), "not my password");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("That password is incorrect.")).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says how long to wait when locked out", async () => {
    vi.mocked(stepUp).mockResolvedValue({ ok: false, reason: "locked", retryAfter: 60 });
    const user = setup(() => Promise.reject(problem("step-up-required")));

    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await user.type(await screen.findByLabelText("Password"), "not my password");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(
      await screen.findByText("Too many attempts. Try again in 1 minute."),
    ).toBeInTheDocument();
  });

  it("gives the original refusal back when cancelled", async () => {
    const user = setup(() => Promise.reject(problem("step-up-required")));
    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("refused: step-up-required"),
    );
    expect(stepUp).not.toHaveBeenCalled();
  });

  it("lets other refusals through untouched", async () => {
    const user = setup(() => Promise.reject(problem("forbidden")));
    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("refused: forbidden"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  describe("with single sign-on (ADR-0087)", () => {
    const refused = () => Promise.reject(problem("step-up-required"));

    it("offers the organisation's sign-in beside the password", async () => {
      vi.mocked(startSsoStepUp).mockResolvedValue({
        ok: true,
        redirectUrl: "https://idp.example.test/auth?prompt=login",
      });
      const onRedirect = vi.fn();
      const user = setup(refused, { password: true, sso: true }, onRedirect);

      await user.click(screen.getByRole("button", { name: "Change roles" }));
      await screen.findByRole("dialog", { name: "Confirm your password" });
      expect(screen.getByLabelText("Password")).toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Confirm with single sign-on" }));

      expect(startSsoStepUp).toHaveBeenCalledWith("/");
      expect(onRedirect).toHaveBeenCalledWith("https://idp.example.test/auth?prompt=login");
      expect(stepUp).not.toHaveBeenCalled();
    });

    it("asks only for the organisation's sign-in when there's no password", async () => {
      vi.mocked(startSsoStepUp).mockResolvedValue({ ok: false, reason: "unavailable" });
      const user = setup(refused, { password: false, sso: true });

      await user.click(screen.getByRole("button", { name: "Change roles" }));
      await screen.findByRole("dialog", { name: "Confirm it's you" });
      expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Confirm with single sign-on" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Single sign-on isn't available right now. Try again in a moment.",
      );
    });

    it("doesn't offer it to someone who signs in with a password only", async () => {
      const user = setup(refused);
      await user.click(screen.getByRole("button", { name: "Change roles" }));
      await screen.findByRole("dialog", { name: "Confirm your password" });
      expect(
        screen.queryByRole("button", { name: "Confirm with single sign-on" }),
      ).not.toBeInTheDocument();
    });
  });
});

describe("step-up with a passkey (D4-5)", () => {
  it("confirms with a passkey, then makes the change", async () => {
    const call = vi
      .fn<() => Promise<string>>()
      .mockRejectedValueOnce(problem("step-up-required"))
      .mockResolvedValueOnce("changed");
    vi.mocked(confirmWithPasskey).mockResolvedValue({ ok: true });
    const user = setup(call, { password: true, sso: false, passkey: true });
    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await user.click(await screen.findByRole("button", { name: "Confirm with a passkey" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("changed"));
  });

  it("offers only the passkey to someone without a password", async () => {
    const call = vi.fn<() => Promise<string>>().mockRejectedValue(problem("step-up-required"));
    vi.mocked(confirmWithPasskey).mockResolvedValue({ ok: false, reason: "cancelled" });
    const user = setup(call, { password: false, sso: false, passkey: true });
    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await screen.findByText("Confirm it's you");
    expect(screen.queryByLabelText("Password")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Confirm with a passkey" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The passkey prompt was closed.");
  });

  it("says when the organisation asks for single sign-on instead", async () => {
    const call = vi.fn<() => Promise<string>>().mockRejectedValue(problem("step-up-required"));
    vi.mocked(stepUp).mockResolvedValue({ ok: false, reason: "sso" });
    const user = setup(call, { password: true, sso: false });
    await user.click(screen.getByRole("button", { name: "Change roles" }));
    await user.type(await screen.findByLabelText("Password"), "whatever it is");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your organisation asks you to confirm with single sign-on.",
    );
  });
});
