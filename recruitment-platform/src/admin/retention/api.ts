import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

export type RetentionPolicy = components["schemas"]["RetentionPolicy"];
export type LegalHold = components["schemas"]["Hold"];
export type HoldSubject = "candidate" | "interview";

export const RETENTION_CLASSES = [
  "screen_recordings",
  "camera_recordings",
  "third_eye_recordings",
  "identity_photos",
  "proctor_events",
  "interview_reports",
  "help_messages",
  "future_jobs",
  "audit_logs",
] as const satisfies readonly (keyof RetentionPolicy)[];

export const retentionKeys = {
  policy: ["organization", "retention"] as const,
  holds: ["legal-holds"] as const,
};

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function getRetention(): Promise<RetentionPolicy> {
  return required((await apiClient().GET("/api/v1/organization/retention")).data);
}

export async function saveRetention(policy: RetentionPolicy): Promise<RetentionPolicy> {
  return required((await apiClient().PUT("/api/v1/organization/retention", { body: policy })).data);
}

export async function listHolds(): Promise<LegalHold[]> {
  return required((await apiClient().GET("/api/v1/legal-holds")).data);
}

export async function placeHold(
  subjectType: HoldSubject,
  subjectId: string,
  reason: string,
): Promise<LegalHold> {
  return required(
    (
      await apiClient().POST("/api/v1/legal-holds", {
        body: { subject_type: subjectType, subject_id: subjectId, reason },
      })
    ).data,
  );
}

export async function releaseHold(holdId: string, reason: string): Promise<LegalHold> {
  return required(
    (
      await apiClient().POST("/api/v1/legal-holds/{hold_id}/release", {
        params: { path: { hold_id: holdId } },
        body: { reason },
      })
    ).data,
  );
}

/** The candidate's complete data (a data-access request): a plain link the gateway serves. */
export function dataExportHref(candidateId: string): string {
  return `/api/v1/candidates/${encodeURIComponent(candidateId)}/data-export`;
}

export async function eraseCandidate(candidateId: string) {
  return required(
    (
      await apiClient().POST("/api/v1/candidates/{candidate_id}/erase", {
        params: { path: { candidate_id: candidateId } },
      })
    ).data,
  );
}
