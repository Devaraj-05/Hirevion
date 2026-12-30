import type { components } from "@hirevion/api-client";
import { apiClient } from "@/data/api";
import type { Difficulty } from "@/questions/api";

/** An interview's questions before it starts (C9, Q64): read, change and approve them. Every
 * change names the version it was made against and answers with the questions as they are now;
 * failures are thrown as `ApiProblem`s. */

type Schemas = components["schemas"];
export type QuestionPlan = Schemas["QuestionPlanResponse"];
export type PlannedQuestion = Schemas["PlannedQuestionBody"];
export type FollowUps = Schemas["FollowUpsBody"];
export type NewQuestion = Omit<Schemas["QuestionAddBody"], "version">;
/** The kinds of question a person may write; a coding question comes from the job's setup. */
export const WRITABLE_TYPES = [
  "technical",
  "conceptual",
  "scenario",
  "problem_solving",
  "system_design",
] as const satisfies readonly NonNullable<NewQuestion["type"]>[];
export const ANSWER_KINDS = ["strong", "partial", "weak"] as const;
export type AnswerKind = (typeof ANSWER_KINDS)[number];

function required<T>(data: T | undefined): T {
  if (data === undefined) throw new Error("The API answered without a body");
  return data;
}

const one = (id: string) => ({ path: { interview_id: id } });
const question = (id: string, key: string) => ({ path: { interview_id: id, key } });

export async function getQuestionPlan(id: string): Promise<QuestionPlan> {
  return required(
    (await apiClient().GET("/api/v1/interviews/{interview_id}/question-plan", { params: one(id) }))
      .data,
  );
}

export async function editQuestion(
  id: string,
  key: string,
  body: Schemas["QuestionEditBody"],
): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().PATCH("/api/v1/interviews/{interview_id}/question-plan/questions/{key}", {
        params: question(id, key),
        body,
      })
    ).data,
  );
}

/** Swaps a question for an approved one, or without `libraryQuestionId` for a newly written one
 * of the same skill and level. */
export async function replaceQuestion(
  id: string,
  key: string,
  version: number,
  libraryQuestionId: string | null = null,
): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().POST(
        "/api/v1/interviews/{interview_id}/question-plan/questions/{key}/replacement",
        { params: question(id, key), body: { version, library_question_id: libraryQuestionId } },
      )
    ).data,
  );
}

export async function removeQuestion(
  id: string,
  key: string,
  version: number,
): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().DELETE("/api/v1/interviews/{interview_id}/question-plan/questions/{key}", {
        params: { ...question(id, key), query: { version } },
      })
    ).data,
  );
}

export async function addQuestion(
  id: string,
  body: Schemas["QuestionAddBody"],
  key: string,
): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/question-plan/questions", {
        params: { ...one(id), header: { "Idempotency-Key": key } },
        body,
      })
    ).data,
  );
}

export async function orderQuestions(
  id: string,
  body: { version: number; skill: string; keys: string[] },
): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().PUT("/api/v1/interviews/{interview_id}/question-plan/order", {
        params: one(id),
        body,
      })
    ).data,
  );
}

export async function approveQuestions(id: string, version: number): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/question-plan/approval", {
        params: one(id),
        body: { version },
      })
    ).data,
  );
}

export async function askForQuestionsAgain(id: string): Promise<QuestionPlan> {
  return required(
    (
      await apiClient().POST("/api/v1/interviews/{interview_id}/question-plan/retry", {
        params: one(id),
      })
    ).data,
  );
}

export const planKey = (id: string) => ["interviews", "plan", id] as const;

/** The page of an interview's questions. */
export function questionsHref(id: string): string {
  return `/interviews/${encodeURIComponent(id)}/questions`;
}

/** The questions under their skills, in the order the interview has them. */
export function bySkill(
  questions: readonly PlannedQuestion[],
): { skill: string; questions: PlannedQuestion[] }[] {
  const groups = new Map<string, PlannedQuestion[]>();
  for (const one of questions) groups.set(one.skill, [...(groups.get(one.skill) ?? []), one]);
  return [...groups].map(([skill, list]) => ({ skill, questions: list }));
}

/** What the interview's coding question is judged with (Q13, Q79): its tests, each run in the
 * sandbox, and the approaches that solve it. One set for everyone who is asked the same words. */
export type CodingTests = Schemas["CodingTestsResponse"];
export type CodingApproach = Schemas["CodingApproach"];
export type CodingTest = Schemas["CodingTest"];
export const TEST_KINDS = ["visible", "hidden", "edge", "large"] as const;
export const codingTestsKey = (id: string) => [...planKey(id), "coding-tests"] as const;

export async function getCodingTests(id: string): Promise<CodingTests> {
  return required(
    (
      await apiClient().GET("/api/v1/interviews/{interview_id}/question-plan/coding-tests", {
        params: one(id),
      })
    ).data,
  );
}

export async function saveCodingTests(
  kitId: string,
  body: Schemas["CodingTestsBody"],
): Promise<CodingTests> {
  return required(
    (
      await apiClient().PUT("/api/v1/coding-tests/{kit_id}", {
        params: { path: { kit_id: kitId } },
        body,
      })
    ).data,
  );
}

/** A skill's keys with one question moved a place up or down, or null at the end. */
export function moved(
  questions: readonly PlannedQuestion[],
  key: string,
  by: -1 | 1,
): string[] | null {
  const keys = questions.map((one) => one.key);
  const from = keys.indexOf(key);
  const to = from + by;
  if (from === -1 || to < 0 || to >= keys.length) return null;
  [keys[from], keys[to]] = [keys[to] as string, keys[from] as string];
  return keys;
}

/** A plan's difficulty as the catalogue names it, or null for one it doesn't. */
export function levelOf(question: PlannedQuestion): Difficulty | null {
  const level = question.difficulty;
  return level === "easy" || level === "medium" || level === "hard" ? level : null;
}
