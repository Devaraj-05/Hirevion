import type { FlowEvent } from "../flow/flow";
import { isCommandError } from "../native/commands";

/** The message key for a failed command; unknown codes fall back to a generic message. */
export const KNOWN_ERRORS = [
  "invalid-credentials",
  "account-locked",
  "account-disabled",
  "app-update-required",
  "no-interview",
  "job-closed",
  "interview-not-available",
  "interview-expired",
  "interview-not-open",
  "time-not-chosen",
  "interview-already-taken",
  "interview-other-device",
  "browser-not-allowed",
  "otp-invalid",
  "otp-expired",
  "otp-attempts-exceeded",
  "help-closed",
  "network",
] as const;
export type ErrorKey = (typeof KNOWN_ERRORS)[number] | "unknown";

export function errorKey(error: unknown): ErrorKey {
  if (!isCommandError(error)) return "unknown";
  return (KNOWN_ERRORS as readonly string[]).includes(error.code)
    ? (error.code as ErrorKey)
    : "unknown";
}

/** The server won't begin an interview with this copy of the app: what the update page says. */
export function appRefused(error: unknown): Extract<FlowEvent, { type: "app-refused" }> | null {
  if (!isCommandError(error)) return null;
  if (error.code !== "app-outdated" && error.code !== "app-not-verified") return null;
  const said = (name: string) => {
    const value = error.extra?.[name];
    return typeof value === "string" ? value : null;
  };
  return {
    type: "app-refused",
    reason: error.code === "app-outdated" ? "outdated" : "not-verified",
    minimumVersion: said("minimum_version"),
    downloadUrl: said("download_url"),
  };
}

/** Errors that mean the session is gone and the candidate must sign in again. */
export function isSessionLost(error: unknown): boolean {
  return (
    isCommandError(error) &&
    ["signed-out", "refresh-invalid", "refresh-reused", "otp-attempts-exceeded"].includes(
      error.code,
    )
  );
}
