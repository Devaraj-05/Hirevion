/** Query keys of the administration and platform pages; a change invalidates its list's prefix. */
export const keys = {
  roles: ["admin", "roles"] as const,
  organization: ["admin", "organization"] as const,
  candidateAccess: ["organization", "candidate-access"] as const,
  organizations: ["platform", "organizations"] as const,
};
