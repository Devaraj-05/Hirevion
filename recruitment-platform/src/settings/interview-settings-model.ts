import type { InterviewDefaults, InterviewDefaultsUpdate } from "@/interviews/api";
import { DIMENSIONS, type Dimension } from "@/interviews/evaluation-model";
import {
  CODING_LANGUAGES,
  type CodingLanguage,
  DIFFICULTIES,
  type Difficulty,
  QUESTION_TYPES,
  type QuestionType,
} from "@/questions/api";

/** Settings > Interviews as the form holds it: numbers stay text until they're saved. */

export const SPOKEN_TYPES = QUESTION_TYPES.filter((type) => type !== "coding");
export const PROCTORING_LEVELS = ["off", "basic", "standard", "strict"] as const;
export const THIRD_EYE_MODES = ["off", "optional", "required"] as const;
export const TRACKS = ["screen", "camera", "audio"] as const;

export interface Draft {
  language: InterviewDefaults["language"];
  languageChoice: boolean;
  duration: string;
  count: string;
  difficulty: Record<Difficulty, string>;
  types: QuestionType[];
  useResume: boolean;
  adaptive: boolean;
  allowed: CodingLanguage[];
  coding: boolean;
  languages: CodingLanguage[];
  codingMinutes: string;
  codingWeight: string;
  planApproval: boolean;
  proctoring: InterviewDefaults["proctoring_level"];
  thirdEye: InterviewDefaults["third_eye"];
  recording: Record<(typeof TRACKS)[number], boolean>;
  rubric: Record<Dimension, string>;
}

const inOrder = (chosen: readonly string[]) =>
  CODING_LANGUAGES.filter((one) => chosen.includes(one));

export function draftOf(defaults: InterviewDefaults): Draft {
  const coding = defaults.coding as {
    enabled?: boolean;
    languages?: string[];
    minutes?: number;
    weight?: number | null;
  };
  const weights = new Map(
    defaults.rubric.map((item) => [String(item.dimension), String(item.weight ?? 0)]),
  );
  const allowed = inOrder(defaults.allowed_coding_languages);
  return {
    language: defaults.language,
    languageChoice: defaults.language_choice,
    duration: String(defaults.duration_minutes),
    count: String(defaults.question_count),
    difficulty: Object.fromEntries(
      DIFFICULTIES.map((level) => [level, String(defaults.difficulty[level] ?? 0)]),
    ) as Draft["difficulty"],
    types: QUESTION_TYPES.filter((type) => defaults.question_types.includes(type)),
    useResume: defaults.use_resume,
    adaptive: defaults.adaptive_follow_ups,
    allowed,
    coding: Boolean(coding.enabled),
    languages: inOrder(coding.languages ?? []).filter((one) => allowed.includes(one)),
    codingMinutes: String(coding.minutes ?? 20),
    codingWeight: String(coding.weight ?? 0),
    planApproval: defaults.plan_approval,
    proctoring: defaults.proctoring_level,
    thirdEye: defaults.third_eye,
    recording: {
      screen: defaults.recording.screen ?? true,
      camera: defaults.recording.camera ?? true,
      audio: defaults.recording.audio ?? true,
    },
    rubric: Object.fromEntries(
      DIMENSIONS.map((dimension) => [dimension, weights.get(dimension) ?? "0"]),
    ) as Draft["rubric"],
  };
}

/** A language taken off the allowed list can't stay ticked for new interviews either. */
export function allowing(draft: Draft, allowed: readonly string[]): Draft {
  return {
    ...draft,
    allowed: inOrder(allowed),
    languages: draft.languages.filter((one) => allowed.includes(one)),
  };
}

const whole = (text: string, low: number, high: number) => {
  const value = Number(text);
  return text.trim() !== "" && Number.isInteger(value) && value >= low && value <= high;
};
const shares = (values: Record<string, string>) =>
  Object.values(values).every((text) => whole(text, 0, 100));

export function total(values: Record<string, string>): number {
  return Object.values(values).reduce((sum, text) => sum + (Number(text) || 0), 0);
}

export type Field =
  | "duration"
  | "count"
  | "difficulty"
  | "types"
  | "allowed"
  | "languages"
  | "codingMinutes"
  | "codingWeight"
  | "rubric";

/** What stops the settings from being saved, by field: a message under `settings.interviews.problems`. */
export type Problem =
  | "duration"
  | "count"
  | "difficultyRange"
  | "difficulty"
  | "types"
  | "allowed"
  | "codingLanguages"
  | "codingMinutes"
  | "codingWeight"
  | "rubricRange"
  | "rubric";

export function problemsOf(draft: Draft): Partial<Record<Field, Problem>> {
  const found: Partial<Record<Field, Problem>> = {};
  if (!whole(draft.duration, 15, 180)) found.duration = "duration";
  if (!whole(draft.count, 1, 50)) found.count = "count";
  if (!shares(draft.difficulty)) found.difficulty = "difficultyRange";
  else if (total(draft.difficulty) !== 100) found.difficulty = "difficulty";
  if (!draft.types.some((type) => type !== "coding")) found.types = "types";
  if (draft.allowed.length === 0) found.allowed = "allowed";
  else if (draft.languages.length === 0) found.languages = "codingLanguages";
  if (
    !whole(draft.codingMinutes, 5, 90) ||
    (draft.coding && Number(draft.codingMinutes) > Number(draft.duration))
  ) {
    found.codingMinutes = "codingMinutes";
  }
  if (!whole(draft.codingWeight, 0, 50)) found.codingWeight = "codingWeight";
  if (!shares(draft.rubric)) found.rubric = "rubricRange";
  else if (total(draft.rubric) !== 100) found.rubric = "rubric";
  return found;
}

function bodyOf(draft: Draft): Required<Omit<InterviewDefaultsUpdate, "use_jd">> {
  return {
    language: draft.language,
    language_choice: draft.languageChoice,
    duration_minutes: Number(draft.duration),
    question_count: Number(draft.count),
    difficulty: Object.fromEntries(
      DIFFICULTIES.map((level) => [level, Number(draft.difficulty[level])]),
    ),
    question_types: draft.types,
    use_resume: draft.useResume,
    adaptive_follow_ups: draft.adaptive,
    allowed_coding_languages: draft.allowed,
    coding: {
      enabled: draft.coding,
      languages: draft.languages,
      minutes: Number(draft.codingMinutes),
      weight: Number(draft.codingWeight),
    },
    plan_approval: draft.planApproval,
    proctoring_level: draft.proctoring,
    third_eye: draft.thirdEye,
    recording: draft.recording,
    rubric: DIMENSIONS.map((dimension) => ({
      dimension,
      weight: Number(draft.rubric[dimension]),
    })),
  };
}

/** What the reader changed, as the API takes it: a setting someone else changed meanwhile isn't
 * put back by saving another. */
export function changesOf(before: Draft, after: Draft): InterviewDefaultsUpdate {
  const old = bodyOf(before);
  return Object.fromEntries(
    Object.entries(bodyOf(after)).filter(
      ([key, value]) => JSON.stringify(value) !== JSON.stringify(old[key as keyof typeof old]),
    ),
  ) as InterviewDefaultsUpdate;
}
