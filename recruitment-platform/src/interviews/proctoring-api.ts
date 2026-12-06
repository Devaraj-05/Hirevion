import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** An interview's proctoring evidence and the recruiter's review of an event (SP-14; PRD §66,
 * §67), on the Evaluation page's Proctoring tab (C8-27). */

type Schemas = components["schemas"];
export type ProctorEvent = Schemas["ProctorEventItem"];
export type ReviewOutcome = Schemas["ReviewBody"]["outcome"];
export type EvidenceList = Schemas["EvidenceList"];
export type EvidenceItem = Schemas["EvidenceItem"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function reviewEvent(
  id: string,
  eventId: string,
  outcome: ReviewOutcome,
  reason: string,
): Promise<ProctorEvent> {
  return required(
    (
      await apiClient().POST("/api/v1/proctoring/{interview_id}/events/{event_id}/review", {
        params: { path: { interview_id: id, event_id: eventId } },
        body: { outcome, reason },
      })
    ).data,
  );
}

/** The interview's evidence (PRD §67): snapshots carry a five-minute download link. Viewing it
 * is audited, so it is asked for only when the recruiter chooses to look. */
export async function getEvidence(id: string): Promise<EvidenceList> {
  return required(
    (
      await apiClient().GET("/api/v1/proctoring/{interview_id}/evidence", {
        params: { path: { interview_id: id } },
      })
    ).data,
  );
}

export const proctoringKeys = {
  evidence: (id: string) => ["interviews", "proctoring-evidence", id] as const,
};
