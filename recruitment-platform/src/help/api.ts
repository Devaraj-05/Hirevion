import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Live help (ADR-0116): candidates who ask for a person before or during their interview, and
 * the conversation with them. */

type Schemas = components["schemas"];
export type WaitingHelp = Schemas["WaitingHelp"];
export type TeamHelp = Schemas["TeamHelp"];
export type HelpWords = Schemas["HelpWords"];

/** The page reads by itself: this doesn't count as somebody using the app, so an unattended
 * browser is still signed out. */
const BY_ITSELF = { "X-Hirevion-Background": "1" };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ path: { request_id: id } });

export async function listWaitingHelp(): Promise<WaitingHelp[]> {
  const answer = await apiClient().GET("/api/v1/help-requests/waiting", { headers: BY_ITSELF });
  return required(answer.data).items;
}

export async function getHelpRequest(id: string): Promise<TeamHelp> {
  return required(
    (
      await apiClient().GET("/api/v1/help-requests/{request_id}", {
        params: one(id),
        headers: BY_ITSELF,
      })
    ).data,
  );
}

export async function listInterviewHelp(interviewId: string): Promise<TeamHelp[]> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/help-requests", {
        params: { path: { interview_id: interviewId } },
      })
    ).data,
  );
}

/** Tells the candidate that someone is looking at it. */
export async function seeHelpRequest(id: string): Promise<TeamHelp> {
  return required(
    (await apiClient().POST("/api/v1/help-requests/{request_id}/seen", { params: one(id) })).data,
  );
}

export async function replyToHelp(id: string, text: string): Promise<TeamHelp> {
  return required(
    (
      await apiClient().POST("/api/v1/help-requests/{request_id}/messages", {
        params: one(id),
        body: { text },
      })
    ).data,
  );
}

/** The waiting interview waits five minutes longer. */
export async function giveMoreTime(id: string): Promise<TeamHelp> {
  return required(
    (await apiClient().POST("/api/v1/help-requests/{request_id}/more-time", { params: one(id) }))
      .data,
  );
}

export async function closeHelpRequest(id: string): Promise<TeamHelp> {
  return required(
    (await apiClient().POST("/api/v1/help-requests/{request_id}/close", { params: one(id) })).data,
  );
}

export const helpKeys = {
  waiting: ["help", "waiting"] as const,
  request: (id: string) => ["help", "request", id] as const,
  interview: (id: string) => ["help", "interview", id] as const,
};
