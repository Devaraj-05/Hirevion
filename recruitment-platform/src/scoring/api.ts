import type { components } from "@hirevion/api-client";
import { isApiProblem } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Blind scoring (Q73, ADR-0107): two people score an interview by themselves, without the
 * automated scores or each other's, and the organisation sees how closely everyone agrees. A
 * score is saved question by question with `saveMyScores` (interviews/evaluation-api). */

type Schemas = components["schemas"];
export type SheetStatus = Schemas["SheetStatus"];
export type SheetList = Schemas["SheetList"];
export type ScoreSheet = Schemas["ScoreSheet"];
export type SheetQuestion = Schemas["SheetQuestion"];
export type WaitingSheet = Schemas["WaitingSheet"];
export type AgreementReport = Schemas["HumanAgreementResponse"];
export type AgreementComparison = Schemas["AgreementComparison"];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ path: { interview_id: id } });

/** Whether an answer was refused because the reader is still scoring the interview blind. */
export function isScoringOpen(error: unknown): boolean {
  return isApiProblem(error) && error.code === "scoring-open";
}

export async function listScoreSheets(id: string): Promise<SheetList> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}/score-sheets", { params: one(id) }))
      .data,
  );
}

/** Starts scoring blind, or asks `reviewerId` to. */
export async function openScoreSheet(id: string, reviewerId?: string): Promise<SheetStatus> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/score-sheets", {
        params: one(id),
        body: { reviewer_id: reviewerId ?? null },
      })
    ).data,
  );
}

export async function getMyScoreSheet(id: string): Promise<ScoreSheet> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/score-sheets/mine", {
        params: one(id),
      })
    ).data,
  );
}

export async function submitMyScoreSheet(id: string): Promise<ScoreSheet> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/score-sheets/mine/submit", {
        params: one(id),
      })
    ).data,
  );
}

export async function cancelScoreSheet(id: string, sheetId: string): Promise<void> {
  await apiClient().DELETE("/api/v1/interviews/{interview_id}/score-sheets/{sheet_id}", {
    params: { path: { interview_id: id, sheet_id: sheetId } },
  });
}

/** The interviews the reader was asked to score and hasn't finished, longest waiting first. */
export async function listWaitingSheets(): Promise<WaitingSheet[]> {
  return required((await apiClient().GET("/api/v1/evaluation/score-sheets")).data).items;
}

export async function getAgreement(): Promise<AgreementReport> {
  return required((await apiClient().GET("/api/v1/evaluation/agreement")).data);
}

export const scoringKeys = {
  waiting: ["scoring", "waiting"] as const,
  sheets: (id: string) => ["scoring", "sheets", id] as const,
  mine: (id: string) => ["scoring", "mine", id] as const,
  agreement: ["scoring", "agreement"] as const,
};
