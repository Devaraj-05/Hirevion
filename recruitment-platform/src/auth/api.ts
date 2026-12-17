import { type components, isApiProblem } from "@hirevion/api-client";
import { apiClient } from "@/data/api";
import { fieldErrors } from "@/data/problems";

/**
 * The browser's calls to `/api/v1/auth/*`, each answering what its form needs to show. The API
 * never says whether an account exists, so neither do these results.
 */

export type SignInResult =
  | { ok: true }
  /** The password was right; the second step names this sign-in by `challenge` (ADR-0086). */
  | { ok: false; reason: "mfa"; challenge: string; enrolment: boolean }
  | { ok: false; reason: "invalid" }
  /** The password was right, but the organisation signs its members in only through its
   * identity provider (the SSO-only mode, ADR-0102). */
  | { ok: false; reason: "sso" }
  | { ok: false; reason: "locked"; retryAfter: number | null }
  | { ok: false; reason: "unavailable" };

/** Why a two-step answer wasn't accepted: a wrong code, or a sign-in that must start again. */
export type MfaFailure =
  | { ok: false; reason: "invalid" }
  | { ok: false; reason: "expired" }
  | { ok: false; reason: "locked"; retryAfter: number | null }
  | { ok: false; reason: "unavailable" };

export type MfaSetup = components["schemas"]["MfaSetupResponse"];
export type MfaStatus = components["schemas"]["MfaStatusResponse"];

export type PasswordResult =
  | { ok: true }
  | { ok: false; reason: "expired" }
  | { ok: false; reason: "rejected"; problems: Record<string, string> }
  | { ok: false; reason: "unavailable" };

export type EmailChangeResult =
  | { ok: true }
  | { ok: false; reason: "rejected"; problems: Record<string, string> }
  | { ok: false; reason: "unavailable" };

export type SessionItem = components["schemas"]["SessionItem"];

export async function signIn(email: string, password: string): Promise<SignInResult> {
  try {
    await apiClient().POST("/api/v1/auth/login", { body: { email, password } });
    return { ok: true };
  } catch (error) {
    if (isApiProblem(error) && error.status === 401) {
      const challenge = error.raw.challenge;
      if (
        typeof challenge === "string" &&
        (error.code === "mfa-required" || error.code === "mfa-enrolment-required")
      ) {
        return {
          ok: false,
          reason: "mfa",
          challenge,
          enrolment: error.code === "mfa-enrolment-required",
        };
      }
      return { ok: false, reason: "invalid" };
    }
    if (isApiProblem(error) && error.code === "sso-required") return { ok: false, reason: "sso" };
    if (isApiProblem(error) && error.status === 429) return locked(error.raw.retry_after);
    return { ok: false, reason: "unavailable" };
  }
}

function locked(retry: unknown): { ok: false; reason: "locked"; retryAfter: number | null } {
  return { ok: false, reason: "locked", retryAfter: typeof retry === "number" ? retry : null };
}

function mfaFailure(error: unknown): MfaFailure {
  if (!isApiProblem(error)) return { ok: false, reason: "unavailable" };
  if (error.status === 429) return locked(error.raw.retry_after);
  if (error.code === "invalid-code" || error.status === 422)
    return { ok: false, reason: "invalid" };
  if (error.status === 401 || error.status === 409) return { ok: false, reason: "expired" };
  return { ok: false, reason: "unavailable" };
}

/** The second step of a sign-in: a code from the authenticator app, or a recovery code. */
export async function verifySignIn(
  challenge: string,
  answer: { code: string } | { recoveryCode: string },
): Promise<{ ok: true } | MfaFailure> {
  const body =
    "code" in answer
      ? { challenge, code: answer.code }
      : { challenge, recovery_code: answer.recoveryCode };
  try {
    await apiClient().POST("/api/v1/auth/login/mfa", { body });
    return { ok: true };
  } catch (error) {
    return mfaFailure(error);
  }
}

/** Starts setting two-step verification up during a sign-in that needs it. */
export async function startSignInEnrolment(
  challenge: string,
): Promise<{ ok: true; setup: MfaSetup } | MfaFailure> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/login/mfa/enrolment", {
      body: { challenge },
    });
    return { ok: true, setup: data as MfaSetup };
  } catch (error) {
    return mfaFailure(error);
  }
}

/** Confirms the set-up with its first code; the sign-in finishes and the recovery codes come
 * back this once. */
export async function confirmSignInEnrolment(
  challenge: string,
  code: string,
): Promise<{ ok: true; recoveryCodes: string[] } | MfaFailure> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/login/mfa/enrolment/confirm", {
      body: { challenge, code },
    });
    return { ok: true, recoveryCodes: data?.recovery_codes ?? [] };
  } catch (error) {
    return mfaFailure(error);
  }
}

/** The signed-in user's two-step verification. */
export async function getMfaStatus(): Promise<MfaStatus> {
  const { data } = await apiClient().GET("/api/v1/auth/mfa");
  return data as MfaStatus;
}

/** A new secret to set up two-step verification (steps up: wrap in `withStepUp`). */
export async function startMfaSetup(): Promise<MfaSetup> {
  const { data } = await apiClient().POST("/api/v1/auth/mfa/totp");
  return data as MfaSetup;
}

/** Turns two-step verification on; the session is replaced and the recovery codes come back
 * this once. A wrong code answers `invalid`. */
export async function confirmMfaSetup(
  code: string,
): Promise<{ ok: true; recoveryCodes: string[] } | { ok: false; reason: "invalid" }> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/mfa/totp/confirm", { body: { code } });
    return { ok: true, recoveryCodes: data?.recovery_codes ?? [] };
  } catch (error) {
    if (isApiProblem(error) && error.status === 422) return { ok: false, reason: "invalid" };
    throw error;
  }
}

/** Turns two-step verification off (steps up). */
export async function disableMfa(): Promise<void> {
  await apiClient().DELETE("/api/v1/auth/mfa/totp");
}

/** Ten new recovery codes; the old ones stop working (steps up). */
export async function regenerateRecoveryCodes(): Promise<string[]> {
  const { data } = await apiClient().POST("/api/v1/auth/mfa/recovery-codes");
  return data?.recovery_codes ?? [];
}

/** Ends the API session. Failures are ignored: the browser signs out regardless. */
export async function signOutOfApi(): Promise<void> {
  try {
    await apiClient().POST("/api/v1/auth/logout");
  } catch {
    // Already signed out, or the API is unreachable; the cookies go either way.
  }
}

export async function requestPasswordReset(
  email: string,
): Promise<"sent" | "limited" | "unavailable"> {
  try {
    await apiClient().POST("/api/v1/auth/password/forgot", { body: { email } });
    return "sent";
  } catch (error) {
    return isApiProblem(error) && error.status === 429 ? "limited" : "unavailable";
  }
}

function passwordFailure(error: unknown): PasswordResult {
  if (isApiProblem(error) && error.code === "invalid-token")
    return { ok: false, reason: "expired" };
  if (isApiProblem(error) && error.code === "password-rejected") {
    return { ok: false, reason: "rejected", problems: fieldErrors(error) };
  }
  return { ok: false, reason: "unavailable" };
}

/** From an emailed link: a reset of a forgotten password, or an invited user's first one. */
export async function setNewPassword(
  mode: "reset" | "set",
  token: string,
  password: string,
): Promise<PasswordResult> {
  try {
    if (mode === "reset") {
      await apiClient().POST("/api/v1/auth/password/reset", { body: { token, password } });
    } else {
      await apiClient().POST("/api/v1/auth/password/set", { body: { token, password } });
    }
    return { ok: true };
  } catch (error) {
    return passwordFailure(error);
  }
}

export async function changePassword(current: string, next: string): Promise<PasswordResult> {
  try {
    await apiClient().POST("/api/v1/auth/password/change", {
      body: { current_password: current, new_password: next },
    });
    return { ok: true };
  } catch (error) {
    return passwordFailure(error);
  }
}

export async function changeEmail(newEmail: string, password: string): Promise<EmailChangeResult> {
  try {
    await apiClient().POST("/api/v1/auth/email/change", {
      body: { new_email: newEmail, password },
    });
    return { ok: true };
  } catch (error) {
    if (isApiProblem(error) && error.code === "password-rejected") {
      return { ok: false, reason: "rejected", problems: fieldErrors(error) };
    }
    return { ok: false, reason: "unavailable" };
  }
}

export async function verifyEmail(token: string): Promise<"verified" | "expired" | "unavailable"> {
  try {
    await apiClient().POST("/api/v1/auth/email/verify", { body: { token } });
    return "verified";
  } catch (error) {
    return isApiProblem(error) && error.code === "invalid-token" ? "expired" : "unavailable";
  }
}

export type StepUpResult =
  | { ok: true }
  | { ok: false; reason: "wrong" }
  /** The SSO-only mode: confirm through the organisation's identity provider (ADR-0102). */
  | { ok: false; reason: "sso" }
  | { ok: false; reason: "locked"; retryAfter: number | null }
  | { ok: false; reason: "unavailable" };

/** Confirms the password before a sensitive change (ADR-0014). */
export async function stepUp(password: string): Promise<StepUpResult> {
  try {
    await apiClient().POST("/api/v1/auth/step-up", { body: { password } });
    return { ok: true };
  } catch (error) {
    if (isApiProblem(error) && error.status === 422) return { ok: false, reason: "wrong" };
    if (isApiProblem(error) && error.code === "sso-required") return { ok: false, reason: "sso" };
    if (isApiProblem(error) && error.status === 429) {
      const retry = error.raw.retry_after;
      return { ok: false, reason: "locked", retryAfter: typeof retry === "number" ? retry : null };
    }
    return { ok: false, reason: "unavailable" };
  }
}

/** Where single sign-on sends the browser (D4-2, ADR-0087), or why it can't: `none` when the
 * address's domain has no single sign-on, or the account doesn't sign in with it. */
export type SsoStartResult =
  | { ok: true; redirectUrl: string }
  | { ok: false; reason: "none" }
  | { ok: false; reason: "unavailable" };

function ssoStarted(redirectUrl: string | undefined): SsoStartResult {
  return redirectUrl ? { ok: true, redirectUrl } : { ok: false, reason: "unavailable" };
}

/** Home-realm discovery: the organisation's sign-in page for this email's domain. */
export async function startSso(email: string, next: string): Promise<SsoStartResult> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/sso/start", { body: { email, next } });
    return ssoStarted(data?.redirect_url);
  } catch (error) {
    if (isApiProblem(error) && error.status === 404) return { ok: false, reason: "none" };
    return { ok: false, reason: "unavailable" };
  }
}

/** Confirms a sensitive change by signing in at the organisation's provider again; the
 * browser comes back to `next`. */
export async function startSsoStepUp(next: string): Promise<SsoStartResult> {
  try {
    const { data } = await apiClient().POST("/api/v1/auth/sso/step-up", { body: { next } });
    return ssoStarted(data?.redirect_url);
  } catch (error) {
    if (isApiProblem(error) && error.status === 409) return { ok: false, reason: "none" };
    return { ok: false, reason: "unavailable" };
  }
}

export async function listSessions(): Promise<SessionItem[]> {
  const { data } = await apiClient().GET("/api/v1/auth/sessions");
  return data ?? [];
}

export async function revokeSession(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/auth/sessions/{session_id}", {
    params: { path: { session_id: id } },
  });
}

export async function revokeOtherSessions(): Promise<void> {
  await apiClient().POST("/api/v1/auth/sessions/revoke-others");
}
