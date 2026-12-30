import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";

/** Emails to candidates (ADR-0121): the organisation's texts, sending, and what became of each.
 * Failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type Purpose = Schemas["TemplateItem"]["purpose"];
/** A decision a candidate can be told of. */
export type Decision = Exclude<Purpose, "general">;
export type TemplateList = Schemas["TemplateList"];
export type TemplateItem = Schemas["TemplateItem"];
export type TemplateVersion = Schemas["TemplateVersion"];
export type EmailText = Schemas["EmailText"];
export type EmailOutcome = Schemas["EmailOutcome"];
export type MessageBody = Schemas["MessageBody"];
export type MessagePreview = Schemas["MessagePreview"];
export type SkipCode = NonNullable<Schemas["PreviewRecipient"]["skip"]>;
export type BatchDetail = Schemas["BatchDetail"];
export type BatchSummary = Schemas["BatchSummary"];
export type MessageItem = Schemas["MessageItem"];
export type MessageStatus = MessageItem["status"];
export type NotToldYet = Schemas["NotToldYet"];
export type CandidateEmails = Schemas["CandidateEmails"];
export type CandidateEmail = Schemas["CandidateEmail"];
export type CandidateTexts = Schemas["CandidateTexts"];
export type CandidateText = Schemas["CandidateText"];

export const PURPOSES = ["general", "shortlisted", "selected", "rejected"] as const;
export const DECISIONS = ["shortlisted", "selected", "rejected"] as const;
/** The most people one send takes: what the API accepts at once. */
export const SEND_MAX = 200;
export const SUBJECT_MAX = 200;
export const BODY_MAX = 10_000;

/** A page that reads by itself doesn't count as somebody using the app. */
const BY_ITSELF = { "X-Hirevion-Background": "1" };

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

export async function listTemplates(): Promise<TemplateList> {
  return required((await apiClient().GET("/api/v1/message-templates")).data);
}

export async function createTemplate(
  body: Schemas["EmailTemplateBody"],
  key: string,
): Promise<TemplateItem> {
  return required(
    (
      await apiClient().POST("/api/v1/message-templates", {
        params: { header: { "Idempotency-Key": key } },
        body,
      })
    ).data,
  );
}

export async function updateTemplate(
  id: string,
  body: Schemas["TemplateText"],
): Promise<TemplateItem> {
  return required(
    (
      await apiClient().PUT("/api/v1/message-templates/{template_id}", {
        params: { path: { template_id: id } },
        body,
      })
    ).data,
  );
}

export async function archiveTemplate(id: string): Promise<void> {
  await apiClient().DELETE("/api/v1/message-templates/{template_id}", {
    params: { path: { template_id: id } },
  });
}

export async function listTemplateVersions(id: string): Promise<TemplateVersion[]> {
  return required(
    (
      await apiClient().GET("/api/v1/message-templates/{template_id}/versions", {
        params: { path: { template_id: id } },
      })
    ).data,
  );
}

export async function previewMessage(body: Schemas["PreviewBody"]): Promise<MessagePreview> {
  return required((await apiClient().POST("/api/v1/messages/preview", { body })).data);
}

/** `key` keeps a repeated send from writing to anyone twice. */
export async function sendMessage(body: MessageBody, key: string): Promise<BatchDetail> {
  return required(
    (
      await apiClient().POST("/api/v1/messages", {
        params: { header: { "Idempotency-Key": key } },
        body,
      })
    ).data,
  );
}

export async function getMessage(id: string): Promise<BatchDetail> {
  return required(
    (
      await apiClient().GET("/api/v1/messages/{batch_id}", {
        params: { path: { batch_id: id } },
        headers: BY_ITSELF,
      })
    ).data,
  );
}

export async function cancelMessage(id: string): Promise<BatchDetail> {
  return required(
    (
      await apiClient().POST("/api/v1/messages/{batch_id}/cancel", {
        params: { path: { batch_id: id } },
      })
    ).data,
  );
}

export async function listJobMessages(
  jobId: string,
  cursor: string | null,
  limit: number,
): Promise<{ items: BatchSummary[]; next_cursor: string | null }> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/messages", {
        params: { path: { job_id: jobId }, query: { limit, ...(cursor ? { cursor } : {}) } },
        headers: BY_ITSELF,
      })
    ).data,
  );
}

export async function getNotTold(jobId: string): Promise<NotToldYet> {
  return required(
    (
      await apiClient().GET("/api/v1/jobs/{job_id}/not-told", {
        params: { path: { job_id: jobId } },
      })
    ).data,
  );
}

const application = (id: string) => ({ params: { path: { application_id: id } } });

export async function getCandidateEmails(applicationId: string): Promise<CandidateEmails> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/emails", {
        ...application(applicationId),
        headers: BY_ITSELF,
      })
    ).data,
  );
}

export async function changeAddress(applicationId: string, email: string) {
  return required(
    (
      await apiClient().PUT("/api/v1/applications/{application_id}/emails/address", {
        ...application(applicationId),
        body: { email },
      })
    ).data,
  );
}

export async function retryAddress(applicationId: string): Promise<CandidateEmails> {
  return required(
    (
      await apiClient().POST(
        "/api/v1/applications/{application_id}/emails/retry-address",
        application(applicationId),
      )
    ).data,
  );
}

/** The texts beside the emails (ADR-0153), and whether the candidate agreed to them. */
export async function getCandidateTexts(applicationId: string): Promise<CandidateTexts> {
  return required(
    (
      await apiClient().GET("/api/v1/applications/{application_id}/texts", {
        ...application(applicationId),
        headers: BY_ITSELF,
      })
    ).data,
  );
}

/** Whether the domain emails come from is protected; null when that isn't known. */
export async function getDomainProtection(): Promise<Schemas["DomainProtection"]> {
  return required((await apiClient().GET("/api/v1/mail/domain-check/summary")).data);
}

export const messageKeys = {
  templates: ["message-templates"] as const,
  versions: (id: string) => ["message-templates", id, "versions"] as const,
  preview: ["message-preview"] as const,
  batch: (id: string) => ["messages", "batch", id] as const,
  job: (jobId: string) => ["messages", "job", jobId] as const,
  notTold: (jobId: string) => ["messages", "not-told", jobId] as const,
  candidate: (applicationId: string) => ["messages", "candidate", applicationId] as const,
  texts: (applicationId: string) => ["messages", "texts", applicationId] as const,
  /** Everything that a send or a decision can change. */
  all: ["messages"] as const,
};
