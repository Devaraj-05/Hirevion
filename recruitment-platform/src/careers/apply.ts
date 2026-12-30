import type { CareersJob } from "./server";

export type ApplyForm = NonNullable<CareersJob["form"]>;

/** What the page can say about a refusal; anything else is `unknown`. */
export const PROBLEMS = [
  "name-required",
  "too-long",
  "email-invalid",
  "phone-invalid",
  "resume-empty",
  "resume-too-large",
  "resume-unsupported-type",
  "resume-unreadable",
  "answer-required",
  "answer-number",
  "answer-choice",
  "consent-required",
  "form-stale",
  "form-too-fast",
  "job-closed",
  "rate-limited",
] as const;
export type ProblemCode = (typeof PROBLEMS)[number] | "unknown";

export interface Problem {
  code: ProblemCode;
  /** The field to change, as the API names it (`email`, `answers/notice`, `agree/application`). */
  field: string | null;
}

export function problemOf(code: string, field: string | null | undefined): Problem {
  if (code === "resume-archive-bomb") return { code: "resume-unreadable", field: field ?? null };
  return { code: PROBLEMS.find((known) => known === code) ?? "unknown", field: field ?? null };
}

/** The first field a refusal names: `#/answers/notice` is `answers/notice`. */
function fieldOf(body: { errors?: { pointer?: string | null }[] }): string | null {
  const pointer = body.errors?.[0]?.pointer;
  return pointer?.startsWith("#/") ? pointer.slice(2) : null;
}

function address(slug: string, jobId: string): string {
  return `/api/v1/careers/${encodeURIComponent(slug)}/jobs/${encodeURIComponent(jobId)}`;
}

/** Sends the form; null when it was taken. */
export async function sendApplication(
  slug: string,
  jobId: string,
  body: FormData,
): Promise<Problem | null> {
  try {
    const response = await fetch(`${address(slug, jobId)}/applications`, {
      method: "POST",
      headers: { accept: "application/json" },
      body,
    });
    if (response.ok) return null;
    const problem = await response.json();
    return problemOf(String(problem.code), fieldOf(problem));
  } catch {
    return problemOf("unknown", null);
  }
}

/** A new form for a page that was open too long, or whose form was already used. */
export async function renewForm(
  slug: string,
  jobId: string,
  locale: string,
): Promise<ApplyForm | null> {
  try {
    const response = await fetch(`${address(slug, jobId)}?locale=${encodeURIComponent(locale)}`, {
      headers: { accept: "application/json" },
      cache: "no-store",
    });
    return response.ok ? ((await response.json()) as CareersJob).form : null;
  } catch {
    return null;
  }
}
