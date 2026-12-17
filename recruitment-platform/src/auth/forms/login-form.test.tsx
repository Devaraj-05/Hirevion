import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  confirmSignInEnrolment,
  signIn,
  startSignInEnrolment,
  startSso,
  verifySignIn,
} from "@/auth/api";
import { signInWithPasskey } from "@/auth/passkeys";
import { passkeysSupported } from "@/auth/webauthn";
import { renderWithIntl } from "@/test/render";
import { LoginForm } from "./login-form";

vi.mock("@/auth/api", () => ({
  signIn: vi.fn(),
  verifySignIn: vi.fn(),
  startSignInEnrolment: vi.fn(),
  confirmSignInEnrolment: vi.fn(),
  startSso: vi.fn(),
}));

vi.mock("@/auth/passkeys", () => ({ signInWithPasskey: vi.fn() }));
vi.mock("@/auth/webauthn", () => ({ passkeysSupported: vi.fn(() => false) }));

beforeEach(() => {
  vi.mocked(signIn).mockReset();
  vi.mocked(verifySignIn).mockReset();
  vi.mocked(startSignInEnrolment).mockReset();
  vi.mocked(confirmSignInEnrolment).mockReset();
  vi.mocked(startSso).mockReset();
  vi.mocked(signInWithPasskey).mockReset();
  vi.mocked(passkeysSupported).mockReturnValue(false);
});

async function submit(next: string, onSignedIn = vi.fn()) {
  const user = userEvent.setup();
  renderWithIntl(<LoginForm next={next} onSignedIn={onSignedIn} />);
  await user.type(screen.getByLabelText("Email"), "ravi@acme.example.test");
  await user.type(screen.getByLabelText("Password"), "correct horse battery staple");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  return onSignedIn;
}

describe("LoginForm", () => {
  it("goes to the page the visitor wanted once signed in", async () => {
    vi.mocked(signIn).mockResolvedValue({ ok: true });
    const onSignedIn = await submit("/jobs?status=open");
    expect(signIn).toHaveBeenCalledWith("ravi@acme.example.test", "correct horse battery staple");
    expect(onSignedIn).toHaveBeenCalledWith("/jobs?status=open");
  });

  it("never sends the visitor off the site", async () => {
    vi.mocked(signIn).mockResolvedValue({ ok: true });
    const onSignedIn = await submit("https://evil.example");
    expect(onSignedIn).toHaveBeenCalledWith("/jobs");
  });

  it("says when the email or password is wrong, and moves focus to the message", async () => {
    vi.mocked(signIn).mockResolvedValue({ ok: false, reason: "invalid" });
    const onSignedIn = await submit("/dashboard");
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Email or password is incorrect.");
    expect(alert).toHaveFocus();
    expect(onSignedIn).not.toHaveBeenCalled();
  });

  it("says how long to wait after too many attempts", async () => {
    vi.mocked(signIn).mockResolvedValue({ ok: false, reason: "locked", retryAfter: 120 });
    await submit("/dashboard");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again in 2 minutes.",
    );
  });

  it("checks the fields before calling the API", async () => {
    const user = userEvent.setup();
    renderWithIntl(<LoginForm next="/dashboard" onSignedIn={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter your email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(signIn).not.toHaveBeenCalled();
  });
});

describe("LoginForm's second step (ADR-0086)", () => {
  const challenge = { ok: false, reason: "mfa", challenge: "c-1", enrolment: false } as const;

  it("asks for the code after the password, then signs in", async () => {
    vi.mocked(signIn).mockResolvedValue(challenge);
    vi.mocked(verifySignIn).mockResolvedValue({ ok: true });
    const onSignedIn = await submit("/jobs?status=open");
    const user = userEvent.setup();
    const code = await screen.findByLabelText("Verification code");
    expect(code).toHaveAttribute("autocomplete", "one-time-code");
    expect(code).toHaveAttribute("inputmode", "numeric");
    expect(onSignedIn).not.toHaveBeenCalled();
    await user.type(code, "123 456");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(verifySignIn).toHaveBeenCalledWith("c-1", { code: "123456" });
    expect(onSignedIn).toHaveBeenCalledWith("/jobs?status=open");
  });

  it("takes a recovery code instead", async () => {
    vi.mocked(signIn).mockResolvedValue(challenge);
    vi.mocked(verifySignIn).mockResolvedValue({ ok: true });
    const onSignedIn = await submit("/jobs");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Use a recovery code" }));
    await user.type(screen.getByLabelText("Recovery code"), "k7mq2-x9tfa");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(verifySignIn).toHaveBeenCalledWith("c-1", { recoveryCode: "k7mq2-x9tfa" });
    expect(onSignedIn).toHaveBeenCalledWith("/jobs");
  });

  it("says when the code is wrong, and checks it is six digits first", async () => {
    vi.mocked(signIn).mockResolvedValue(challenge);
    vi.mocked(verifySignIn).mockResolvedValue({ ok: false, reason: "invalid" });
    const onSignedIn = await submit("/jobs");
    const user = userEvent.setup();
    const code = await screen.findByLabelText("Verification code");
    await user.type(code, "12");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByText("Enter the 6-digit code.")).toBeInTheDocument();
    expect(verifySignIn).not.toHaveBeenCalled();
    await user.clear(code);
    await user.type(code, "654321");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("That code isn't right. Check it and try again.");
    expect(alert).toHaveFocus();
    expect(onSignedIn).not.toHaveBeenCalled();
  });

  it("goes back to the password when the sign-in has expired", async () => {
    vi.mocked(signIn).mockResolvedValue(challenge);
    vi.mocked(verifySignIn).mockResolvedValue({ ok: false, reason: "expired" });
    await submit("/jobs");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Verification code"), "654321");
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This sign-in has expired. Sign in again.",
    );
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("sets two-step verification up when it is required, then shows the recovery codes", async () => {
    vi.mocked(signIn).mockResolvedValue({ ...challenge, enrolment: true });
    vi.mocked(startSignInEnrolment).mockResolvedValue({
      ok: true,
      setup: {
        secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
        otpauth_uri: "otpauth://totp/Hirevion:olivia?secret=JBSWY3DPEHPK3PXP",
        qr_svg: '<svg xmlns="http://www.w3.org/2000/svg"></svg>',
      },
    });
    const codes = ["abcde-fghjk", "mnpqr-stuvw"];
    vi.mocked(confirmSignInEnrolment).mockResolvedValue({ ok: true, recoveryCodes: codes });
    const onSignedIn = await submit("/jobs");
    const user = userEvent.setup();

    const qr = await screen.findByRole("img", { name: "QR code for your authenticator app" });
    expect(qr.getAttribute("src")).toMatch(/^data:image\/svg\+xml,/);
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    expect(startSignInEnrolment).toHaveBeenCalledWith("c-1");

    await user.type(screen.getByLabelText("Verification code"), "123456");
    await user.click(screen.getByRole("button", { name: "Turn on" }));
    expect(confirmSignInEnrolment).toHaveBeenCalledWith("c-1", "123456");
    expect(await screen.findByRole("heading", { name: "Save your recovery codes" })).toBeVisible();
    for (const code of codes) expect(screen.getByText(code)).toBeInTheDocument();
    expect(onSignedIn).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "I've saved them, continue" }));
    expect(onSignedIn).toHaveBeenCalledWith("/jobs");
  });

  describe("single sign-on (ADR-0087)", () => {
    it("sends the visitor to their organisation's sign-in, found by the email's domain", async () => {
      vi.mocked(startSso).mockResolvedValue({
        ok: true,
        redirectUrl: "https://idp.example.test/auth?state=s",
      });
      const user = userEvent.setup();
      const onSignedIn = vi.fn();
      renderWithIntl(<LoginForm next="/interviews" onSignedIn={onSignedIn} />);
      await user.type(screen.getByLabelText("Email"), " grace@acme-sso.example.test ");
      await user.click(screen.getByRole("button", { name: "Use single sign-on" }));
      expect(startSso).toHaveBeenCalledWith("grace@acme-sso.example.test", "/interviews");
      expect(onSignedIn).toHaveBeenCalledWith("https://idp.example.test/auth?state=s");
      expect(signIn).not.toHaveBeenCalled();
    });

    it("asks for the email first", async () => {
      const user = userEvent.setup();
      renderWithIntl(<LoginForm next="/jobs" />);
      await user.click(screen.getByRole("button", { name: "Use single sign-on" }));
      expect(screen.getByText("Enter your email address.")).toBeInTheDocument();
      expect(startSso).not.toHaveBeenCalled();
    });

    it("says when the address has no single sign-on", async () => {
      vi.mocked(startSso).mockResolvedValue({ ok: false, reason: "none" });
      const user = userEvent.setup();
      renderWithIntl(<LoginForm next="/jobs" />);
      await user.type(screen.getByLabelText("Email"), "ravi@acme.example.test");
      await user.click(screen.getByRole("button", { name: "Use single sign-on" }));
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Single sign-on isn't set up for this email address. Sign in with your password.",
      );
    });

    it("explains why single sign-on sent the visitor back", () => {
      renderWithIntl(<LoginForm next="/jobs" ssoError="no-account" />);
      expect(screen.getByRole("alert")).toHaveTextContent(
        "There's no Hirevion account for you in this organisation. Ask your administrator to invite you.",
      );
    });
  });
});

describe("LoginForm with passkeys and the SSO-only mode (D4-5)", () => {
  it("offers a passkey where the browser has WebAuthn, and signs in with it", async () => {
    vi.mocked(passkeysSupported).mockReturnValue(true);
    vi.mocked(signInWithPasskey).mockResolvedValue({ ok: true });
    const onSignedIn = vi.fn();
    const user = userEvent.setup();
    renderWithIntl(<LoginForm next="/jobs?status=open" onSignedIn={onSignedIn} />);
    await user.click(await screen.findByRole("button", { name: "Sign in with a passkey" }));
    expect(onSignedIn).toHaveBeenCalledWith("/jobs?status=open");
  });

  it("hides the passkey button without WebAuthn", () => {
    renderWithIntl(<LoginForm next="/jobs" onSignedIn={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Sign in with a passkey" })).toBeNull();
  });

  it("says why a passkey didn't sign in", async () => {
    vi.mocked(passkeysSupported).mockReturnValue(true);
    vi.mocked(signInWithPasskey).mockResolvedValue({ ok: false, reason: "cancelled" });
    const user = userEvent.setup();
    renderWithIntl(<LoginForm next="/jobs" onSignedIn={vi.fn()} />);
    await user.click(await screen.findByRole("button", { name: "Sign in with a passkey" }));
    expect(screen.getByRole("alert")).toHaveTextContent("The passkey prompt was closed.");
  });

  it("sends members of an SSO-only organisation to single sign-on", async () => {
    vi.mocked(signIn).mockResolvedValue({ ok: false, reason: "sso" });
    await submit("/jobs");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Your organisation signs you in with single sign-on.",
    );
  });
});
