/**
 * Why single sign-on sent the visitor back to sign-in (`/login?sso=`, ADR-0087). Shared by the
 * sign-in page (a server component, which reads the query) and its form (a client one).
 */
export const SSO_REASONS = [
  "failed",
  "expired",
  "cancelled",
  "no-account",
  "disabled",
  "domain",
] as const;
export type SsoReason = (typeof SSO_REASONS)[number];

export function isSsoReason(value: unknown): value is SsoReason {
  return SSO_REASONS.some((reason) => reason === value);
}
