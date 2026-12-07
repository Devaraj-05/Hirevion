import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  confirmMfaSetup,
  disableMfa,
  getMfaStatus,
  type MfaStatus,
  regenerateRecoveryCodes,
  startMfaSetup,
} from "@/auth/api";
import { renderAdmin } from "@/test/render";
import { MfaCard } from "./mfa-card";

vi.mock("@/auth/api", () => ({
  getMfaStatus: vi.fn(),
  startMfaSetup: vi.fn(),
  confirmMfaSetup: vi.fn(),
  disableMfa: vi.fn(),
  regenerateRecoveryCodes: vi.fn(),
  stepUp: vi.fn(),
}));

const off: MfaStatus = {
  enabled: false,
  enabled_at: null,
  required: false,
  recovery_codes_left: 0,
};
const on: MfaStatus = {
  enabled: true,
  enabled_at: "2026-12-01T09:30:00Z",
  required: false,
  recovery_codes_left: 7,
};
const setup = {
  secret: "JBSWY3DPEHPK3PXP",
  otpauth_uri: "otpauth://totp/Hirevion:ravi?secret=JBSWY3DPEHPK3PXP",
  qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
};

beforeEach(() => {
  for (const mock of [
    getMfaStatus,
    startMfaSetup,
    confirmMfaSetup,
    disableMfa,
    regenerateRecoveryCodes,
  ]) {
    vi.mocked(mock).mockReset();
  }
});

describe("MfaCard", () => {
  it("sets two-step verification up and shows the recovery codes once", async () => {
    vi.mocked(getMfaStatus).mockResolvedValueOnce(off).mockResolvedValue(on);
    vi.mocked(startMfaSetup).mockResolvedValue(setup);
    vi.mocked(confirmMfaSetup)
      .mockResolvedValueOnce({ ok: false, reason: "invalid" })
      .mockResolvedValue({ ok: true, recoveryCodes: ["abcde-fghjk", "mnpqr-stuvw"] });
    const user = userEvent.setup();
    renderAdmin(<MfaCard />);

    expect(await screen.findByText("Off")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Set up" }));
    expect(
      await screen.findByRole("img", { name: "QR code for your authenticator app" }),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Verification code"), "111111");
    await user.click(screen.getByRole("button", { name: "Turn on" }));
    expect(await screen.findByText("That code isn't right. Check it and try again.")).toBeVisible();

    await user.clear(screen.getByLabelText("Verification code"));
    await user.type(screen.getByLabelText("Verification code"), "123 456");
    await user.click(screen.getByRole("button", { name: "Turn on" }));
    expect(confirmMfaSetup).toHaveBeenLastCalledWith("123456");
    expect(await screen.findByText("abcde-fghjk")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Done" }));
    expect(await screen.findByText("On")).toBeInTheDocument();
    expect(screen.getByText("7 recovery codes left.")).toBeInTheDocument();
  });

  it("replaces the recovery codes and turns it off after asking", async () => {
    // On until it is turned off (renewing the codes reloads it too).
    vi.mocked(getMfaStatus).mockResolvedValue(on);
    vi.mocked(disableMfa).mockImplementation(async () => {
      vi.mocked(getMfaStatus).mockResolvedValue(off);
    });
    vi.mocked(regenerateRecoveryCodes).mockResolvedValue(["zzzzz-yyyyy"]);
    const user = userEvent.setup();
    renderAdmin(<MfaCard />);

    await user.click(await screen.findByRole("button", { name: "New recovery codes" }));
    expect(await screen.findByText("zzzzz-yyyyy")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Done" }));

    await user.click(screen.getByRole("button", { name: "Turn off" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Turn off" }));
    expect(disableMfa).toHaveBeenCalled();
    expect(await screen.findByText("Off")).toBeInTheDocument();
  });

  it("can't be turned off when the organisation requires it", async () => {
    vi.mocked(getMfaStatus).mockResolvedValue({ ...on, required: true });
    renderAdmin(<MfaCard />);
    expect(
      await screen.findByText("Your organisation requires two-step verification for your role."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn off" })).not.toBeInTheDocument();
  });
});
