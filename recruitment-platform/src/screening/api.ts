import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Screening (PRD §15–18): ranking a job's resumes and reading the results. */

type Schemas = components["schemas"];
export type ScreeningSummary = Schemas["ScreeningSummary"];
export type RankedApplication = Schemas["RankedApplication"];
export type ApplicationScreening = Schemas["ApplicationScreening"];
export type ScreeningResult = Schemas["ScreeningResultResponse"];
/** A read resume of the job that isn't ranked yet: its application, to choose for ranking. */
export type UnrankedApplication = Schemas["ApplicationResponse"];
/** Whether the candidate meets the job's requirements (C8-37), with any verifications. */
export type Eligibility = Schemas["Eligibility"];
export type EligibilityItem = Schemas["EligibilityItem"];
export type Bucket = NonNullable<RankedApplication["bucket"]>;
export type MatchCategory = NonNullable<RankedApplication["match_category"]>;
/** The orders the ranked list can be read in (C8-39), each highest first. */
export type ResultSort =
  | "rank"
  | "score"
  | "must_have"
  | "relevant_experience"
  | "responsibilities"
  | "required_coverage";
export type ApplicationAction = Schemas["ActionRequest"]["action"];
export type ScreeningConfig = Schemas["ScreeningConfigResponse"];
export type ScreeningConfigUpdate = Schemas["ScreeningConfigUpdate"];
export type CandidateNote = Schemas["NoteResponse"];

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const job = (id: string) => ({ path: { job_id: id } });

/** Ranks the resumes chosen (C8-33: nothing is ranked until someone chooses it); answers how
 * many it queued. */
export async function rankResumes(jobId: string, applicationIds: string[]): Promise<number> {
  const { data } = await apiClient().POST("/api/v1/jobs/{job_id}/screen", {
    params: job(jobId),
    body: { application_ids: applicationIds },
  });
  return required(data).queued;
}

/** Ranks the next `count` of the job's unranked resumes, oldest first (C8-44): hundreds aren't
 * ticked one by one. Answers how many it queued. */
export async function rankNext(jobId: string, count: number): Promise<number> {
  const { data } = await apiClient().POST("/api/v1/jobs/{job_id}/screen", {
    params: job(jobId),
    body: { count },
  });
  return required(data).queued;
}

/** The job's read resumes that aren't ranked yet, newest first, a page at a time. */
export async function listUnranked(
  jobId: string,
  query: { cursor?: string | null | undefined; limit?: number } = {},
): Promise<Page<UnrankedApplication>> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/applications", {
        params: {
          path: { job_id: jobId },
          query: {
            stage: "parsed",
            ...(query.limit ? { limit: query.limit } : {}),
            ...(query.cursor ? { cursor: query.cursor } : {}),
          },
        },
      })
    ).data,
  );
}

export async function getScreeningSummary(jobId: string): Promise<ScreeningSummary> {
  return required(
    (await apiClient().GET("/api/v1/jobs/{job_id}/screening-summary", { params: job(jobId) })).data,
  );
}

export interface ResultQuery {
  stage?: string | undefined;
  bucket?: Bucket | undefined;
  category?: MatchCategory | undefined;
  suggested?: boolean | undefined;
  sort?: ResultSort | undefined;
  /** Part of the candidate's name or email. */
  q?: string | undefined;
  /** One of the job's rounds, or "none" for those in no round. */
  round?: string | undefined;
  cursor?: string | null | undefined;
  limit?: number;
}

export async function listScreeningResults(
  jobId: string,
  query: ResultQuery = {},
): Promise<Page<RankedApplication>> {
  const clean = Object.fromEntries(
    Object.entries(query).filter(
      ([, value]) => value !== undefined && value !== null && value !== "",
    ),
  );
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/screening-results", {
        params: { path: { job_id: jobId }, query: clean },
      })
    ).data,
  );
}

export async function getApplicationScreening(
  applicationId: string,
): Promise<ApplicationScreening> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/screening", {
        params: { path: { application_id: applicationId } },
      })
    ).data,
  );
}

const application = (id: string) => ({ application_id: id });

/** Records a recruiter's word on one requirement or gate skill (C8-37): met or not, and why. The
 * job is re-ranked; the answer is the eligibility as it now stands. */
export async function verifyRequirement(
  applicationId: string,
  key: string,
  body: { status: "pass" | "fail"; reason: string },
): Promise<Eligibility> {
  return required(
    (
      await apiClient().POST("/api/v1/applications/{application_id}/screening/requirements/{key}", {
        params: { path: { ...application(applicationId), key } },
        body,
      })
    ).data,
  );
}

/** Removes a recruiter's word on a requirement, so the resume's stands again. */
export async function clearRequirement(applicationId: string, key: string): Promise<Eligibility> {
  return required(
    (
      await apiClient().DELETE(
        "/api/v1/applications/{application_id}/screening/requirements/{key}",
        { params: { path: { ...application(applicationId), key } } },
      )
    ).data,
  );
}

/** Shortlist, reject, hold or review (PRD §18); a rejection, or a decision against the
 * ranking, needs a reason. */
export async function actOnApplications(
  jobId: string,
  body: {
    application_ids: string[];
    action: ApplicationAction;
    reason?: string | null;
    /** The email that tells them, when the person deciding chose to send one (ADR-0121). */
    email?: components["schemas"]["EmailText"] | null;
  },
): Promise<components["schemas"]["ActionResult"]> {
  return required(
    (
      await apiClient().POST("/api/v1/jobs/{job_id}/applications/actions", {
        params: job(jobId),
        body,
      })
    ).data,
  );
}

export async function listCandidateNotes(candidateId: string): Promise<CandidateNote[]> {
  return required(
    (
      await apiClient().GET("/api/v1/candidates/{candidate_id}/notes", {
        params: { path: { candidate_id: candidateId } },
      })
    ).data,
  ).items;
}

export async function addCandidateNote(candidateId: string, body: string): Promise<CandidateNote> {
  return required(
    (
      await apiClient().POST("/api/v1/candidates/{candidate_id}/notes", {
        params: { path: { candidate_id: candidateId } },
        body: { body },
      })
    ).data,
  );
}

/** How the job's candidates are scored (scheme 2, C8-39): its own settings, else the defaults. */
export async function getScreeningConfig(jobId: string): Promise<ScreeningConfig> {
  return required(
    (await apiClient().GET("/api/v1/jobs/{job_id}/screening-config", { params: job(jobId) })).data,
  );
}

export async function saveScreeningConfig(
  jobId: string,
  body: ScreeningConfigUpdate,
): Promise<ScreeningConfig> {
  return required(
    (await apiClient().PUT("/api/v1/jobs/{job_id}/screening-config", { params: job(jobId), body }))
      .data,
  );
}

/** The organisation's default scoring, which jobs without settings of their own use. */
export async function getScreeningDefaults(): Promise<ScreeningConfig> {
  return required((await apiClient().GET("/api/v1/screening-config")).data);
}

export async function saveScreeningDefaults(body: ScreeningConfigUpdate): Promise<ScreeningConfig> {
  return required((await apiClient().PUT("/api/v1/screening-config", { body })).data);
}

/** Drops the job's own settings: it uses the organisation's default again. */
export async function resetScreeningConfig(jobId: string): Promise<ScreeningConfig> {
  return required(
    (await apiClient().DELETE("/api/v1/jobs/{job_id}/screening-config", { params: job(jobId) }))
      .data,
  );
}
