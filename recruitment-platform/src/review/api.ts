import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** An interview's review (SP-17; PRD §71, §72): the recordings, notes, scores, the result and
 * the proctoring events, on the Evaluation page (C8-27). Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type ReviewMedia = Schemas["ReviewMediaResponse"];
export type MediaTrack = Schemas["MediaTrackResponse"];
export type Note = Schemas["NoteResponse"];
export type Scores = Schemas["ScoresResponse"];
export type ScoreValue = Schemas["ScoreValueResponse"];
export type ScoreScope = Schemas["ScoreChangeBody"]["scope"];
export type HiringState = Schemas["HiringStateResponse"];
export type HiringStatus = HiringState["status"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const interview = (id: string) => ({ params: { path: { interview_id: id } } });
const application = (id: string) => ({ params: { path: { application_id: id } } });

export async function getReviewMedia(id: string): Promise<ReviewMedia> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}/review/media", interview(id))).data,
  );
}

export async function listInterviewNotes(id: string): Promise<Note[]> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}/notes", interview(id))).data,
  ).items;
}

export async function addInterviewNote(
  id: string,
  body: { body: string; at_ms?: number | null },
): Promise<Note> {
  return required(
    (await apiClient().POST("/api/v1/interviews/{interview_id}/notes", { ...interview(id), body }))
      .data,
  );
}

export async function getScores(id: string): Promise<Scores> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}/scores", interview(id))).data,
  );
}

export async function changeScore(
  id: string,
  body: { scope: ScoreScope; target: string | null; new_score: number; reason: string },
): Promise<Scores> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/score-changes", {
        ...interview(id),
        body,
      })
    ).data,
  );
}

export async function changeHiringStatus(
  applicationId: string,
  body: {
    status: HiringStatus;
    reason: string | null;
    email?: Schemas["EmailText"] | null;
  },
): Promise<HiringState> {
  return required(
    (
      await apiClient().POST("/api/v1/applications/{application_id}/hiring-status", {
        ...application(applicationId),
        body,
      })
    ).data,
  );
}

export type WorkOutcome = NonNullable<HiringState["outcome"]>;

export async function getHiringState(applicationId: string): Promise<HiringState> {
  return required(
    (
      await apiClient().GET(
        "/api/v1/applications/{application_id}/hiring",
        application(applicationId),
      )
    ).data,
  );
}

/** How the job went for somebody selected; null takes it back (ADR-0133). */
export async function recordOutcome(
  applicationId: string,
  outcome: WorkOutcome | null,
): Promise<HiringState> {
  return required(
    (
      await apiClient().PUT("/api/v1/applications/{application_id}/outcome", {
        ...application(applicationId),
        body: { outcome },
      })
    ).data,
  );
}

export type ProctoringEvents = Schemas["ProctoringReport"];

/** A hundred proctoring events with their review outcomes, from the page `cursor` names (the
 * previous page's `next_cursor`; the first page without one). */
export type AppCheckOutcome = NonNullable<ProctoringEvents["app_check"]>["outcome"];

export async function getProctoringEvents(id: string, cursor?: string): Promise<ProctoringEvents> {
  return required(
    (
      await apiClient().GET("/api/v1/proctoring/{interview_id}", {
        params: {
          path: { interview_id: id },
          query: { limit: 100, ...(cursor ? { cursor } : {}) },
        },
      })
    ).data,
  );
}

export const reviewKeys = {
  hiring: (applicationId: string) => ["review", "hiring", applicationId] as const,
  events: (id: string) => ["review", "events", id] as const,
  media: (id: string) => ["review", "media", id] as const,
  notes: (id: string) => ["review", "notes", id] as const,
  scores: (id: string) => ["review", "scores", id] as const,
};
