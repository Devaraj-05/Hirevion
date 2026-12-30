"use client";

import { Label, NativeSelect, Skeleton, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useLanguageName } from "@/candidates/resume-language";
import { QueryFailed } from "@/data/query-failed";
import {
  defaultsKey,
  getInterviewDefaults,
  type InterviewDefaults,
  saveInterviewDefaults,
} from "@/interviews/api";
import { INTERVIEW_LANGUAGES } from "@/interviews/assigned-api";
import { DIMENSIONS } from "@/interviews/evaluation-model";
import { CODING_LANGUAGES, DIFFICULTIES } from "@/questions/api";
import { CheckboxSet, FieldGroup, NumberField, SwitchField } from "./fields";
import {
  allowing,
  changesOf,
  type Draft,
  draftOf,
  type Field,
  PROCTORING_LEVELS,
  problemsOf,
  SPOKEN_TYPES,
  THIRD_EYE_MODES,
  TRACKS,
  total,
} from "./interview-settings-model";
import { SaveBar } from "./save-bar";
import { SettingsSection } from "./settings-section";

/**
 * Settings > Interviews (C9): what new interviews start with, the coding languages recruiters
 * may choose from (Q11), coding's usual share of the score (Q77) and whether someone approves
 * the questions before the candidate is invited (Q64).
 */
export function InterviewSettings() {
  const t = useTranslations("settings.interviews");
  const defaults = useQuery({ queryKey: defaultsKey, queryFn: getInterviewDefaults });
  return (
    <div className="grid gap-6">
      <p className="text-muted-foreground text-sm">{t("intro")}</p>
      {defaults.data ? (
        <SettingsForm value={defaults.data} />
      ) : defaults.isError ? (
        <QueryFailed onRetry={() => void defaults.refetch()} />
      ) : (
        <div className="grid gap-4" aria-hidden>
          <Skeleton className="h-56 w-full" />
          <Skeleton className="h-56 w-full" />
        </div>
      )}
    </div>
  );
}

function SettingsForm({ value }: { value: InterviewDefaults }) {
  const t = useTranslations("settings.interviews");
  const questions = useTranslations("questions");
  const dimensions = useTranslations("interviews.evaluation.dimensions");
  const languageName = useLanguageName();
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [saved, setSaved] = useState(() => draftOf(value));
  const [draft, setDraft] = useState(saved);
  const [tried, setTried] = useState(false);
  const found = problemsOf(draft);
  const blocked = Object.keys(found).length > 0;
  const changes = changesOf(saved, draft);
  const changed = Object.keys(changes).length > 0;

  const save = useMutation({
    mutationFn: () => saveInterviewDefaults(changes),
    onSuccess: (next) => {
      queryClient.setQueryData(defaultsKey, next);
      setSaved(draftOf(next));
      setDraft(draftOf(next));
      setTried(false);
      toast.success(t("saved"), {});
    },
    onError: problems.show,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setTried(true);
    if (!blocked && changed) save.mutate();
  }

  const set = (next: Partial<Draft>) => setDraft((now) => ({ ...now, ...next }));
  // A field says what's wrong once it was changed, or after a try to save.
  const error = (field: Field, totalNow = 0): string | undefined => {
    const problem = found[field];
    if (!problem || !(tried || changed)) return undefined;
    return t(`problems.${problem}`, { total: totalNow });
  };
  const checks = value.proctoring_presets[draft.proctoring];
  const weight = Number(draft.codingWeight);
  const languageOptions = (languages: readonly (typeof CODING_LANGUAGES)[number][]) =>
    languages.map((one) => ({ value: one, label: questions(`languages.${one}`) }));

  return (
    <form method="post" noValidate onSubmit={submit} className="grid gap-4">
      <SettingsSection title={t("standard")}>
        <div className="flex flex-wrap gap-x-8 gap-y-4">
          <NumberField
            label={t("duration")}
            min={15}
            max={180}
            step={5}
            value={draft.duration}
            onChange={(duration) => set({ duration })}
            error={error("duration")}
          />
          <NumberField
            label={t("questionCount")}
            min={1}
            max={50}
            value={draft.count}
            onChange={(count) => set({ count })}
            error={error("count")}
          />
        </div>
        <FieldGroup
          id={`${id}-difficulty`}
          legend={t("difficulty")}
          hint={t("totalNow", { total: total(draft.difficulty) })}
          error={error("difficulty", total(draft.difficulty))}
        >
          <div className="flex flex-wrap gap-4">
            {DIFFICULTIES.map((level) => (
              <NumberField
                key={level}
                label={questions(`difficulties.${level}`)}
                min={0}
                max={100}
                step={5}
                value={draft.difficulty[level]}
                onChange={(next) => set({ difficulty: { ...draft.difficulty, [level]: next } })}
              />
            ))}
          </div>
        </FieldGroup>
        <CheckboxSet
          legend={t("questionTypes")}
          options={SPOKEN_TYPES.map((type) => ({ value: type, label: questions(`types.${type}`) }))}
          value={draft.types}
          onChange={(types) =>
            set({ types: draft.types.includes("coding") ? [...types, "coding"] : types })
          }
          error={error("types")}
        />
        <SwitchField
          label={t("useResume")}
          checked={draft.useResume}
          onChange={(useResume) => set({ useResume })}
        />
        <SwitchField
          label={t("adaptive")}
          checked={draft.adaptive}
          onChange={(adaptive) => set({ adaptive })}
        />
      </SettingsSection>

      <SettingsSection title={t("coding")}>
        <CheckboxSet
          legend={t("allowed")}
          hint={t("allowedHint")}
          options={languageOptions(CODING_LANGUAGES)}
          value={draft.allowed}
          onChange={(allowed) => setDraft((now) => allowing(now, allowed))}
          error={error("allowed")}
        />
        <SwitchField
          label={t("codingEnabled")}
          checked={draft.coding}
          onChange={(coding) => set({ coding })}
        />
        {draft.allowed.length > 0 ? (
          <CheckboxSet
            legend={t("codingLanguages")}
            options={languageOptions(draft.allowed)}
            value={draft.languages}
            onChange={(languages) => set({ languages })}
            error={error("languages")}
          />
        ) : null}
        <NumberField
          label={t("codingMinutes")}
          min={5}
          max={90}
          step={5}
          value={draft.codingMinutes}
          onChange={(codingMinutes) => set({ codingMinutes })}
          error={error("codingMinutes")}
        />
        <NumberField
          label={t("codingWeight")}
          min={0}
          max={50}
          step={5}
          value={draft.codingWeight}
          onChange={(codingWeight) => set({ codingWeight })}
          hint={weight > 0 ? t("weightHint", { weight, rest: 100 - weight }) : t("weightNone")}
          error={error("codingWeight")}
        />
      </SettingsSection>

      <SettingsSection title={t("language")} hint={t("languageHint")}>
        <div className="grid w-60 gap-1.5">
          <Label htmlFor={`${id}-language`}>{t("languageUsual")}</Label>
          <NativeSelect
            id={`${id}-language`}
            value={draft.language}
            onChange={(event) => set({ language: event.target.value as Draft["language"] })}
            options={INTERVIEW_LANGUAGES.map((one) => ({ value: one, label: languageName(one) }))}
          />
        </div>
        <SwitchField
          label={t("languageChoice")}
          hint={t("languageChoiceHint")}
          checked={draft.languageChoice}
          onChange={(languageChoice) => set({ languageChoice })}
        />
      </SettingsSection>

      <SettingsSection title={t("approval")}>
        <SwitchField
          label={t("planApproval")}
          hint={draft.planApproval ? t("planApprovalOn") : t("planApprovalOff")}
          checked={draft.planApproval}
          onChange={(planApproval) => set({ planApproval })}
        />
      </SettingsSection>

      <SettingsSection title={t("proctoring")}>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="grid content-start gap-1.5">
            <Label htmlFor={`${id}-level`}>{t("level")}</Label>
            <NativeSelect
              id={`${id}-level`}
              aria-describedby={`${id}-level-hint`}
              value={draft.proctoring}
              onChange={(event) => set({ proctoring: event.target.value as Draft["proctoring"] })}
              options={PROCTORING_LEVELS.map((one) => ({ value: one, label: t(`levels.${one}`) }))}
            />
            <p id={`${id}-level-hint`} className="text-muted-foreground text-xs">
              {checks?.length
                ? t("presetChecks", {
                    checks: checks
                      .map((check) => {
                        const key = `checks.${check}` as "checks.face";
                        return t.has(key) ? t(key) : check;
                      })
                      .join(", "),
                  })
                : t("presetNone")}
            </p>
          </div>
          <div className="grid content-start gap-1.5">
            <Label htmlFor={`${id}-third-eye`}>{t("thirdEye")}</Label>
            <NativeSelect
              id={`${id}-third-eye`}
              value={draft.thirdEye}
              onChange={(event) => set({ thirdEye: event.target.value as Draft["thirdEye"] })}
              options={THIRD_EYE_MODES.map((one) => ({
                value: one,
                label: t(`thirdEyeModes.${one}`),
              }))}
            />
          </div>
        </div>
        <CheckboxSet
          legend={t("recording")}
          options={TRACKS.map((track) => ({ value: track, label: t(`tracks.${track}`) }))}
          value={TRACKS.filter((track) => draft.recording[track])}
          onChange={(tracks) =>
            set({
              recording: {
                screen: tracks.includes("screen"),
                camera: tracks.includes("camera"),
                audio: tracks.includes("audio"),
              },
            })
          }
        />
      </SettingsSection>

      <SettingsSection title={t("rubric")} hint={t("rubricHint")}>
        <FieldGroup
          id={`${id}-rubric`}
          legend={t("totalNow", { total: total(draft.rubric) })}
          error={error("rubric", total(draft.rubric))}
        >
          <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
            {DIMENSIONS.map((dimension) => (
              <NumberField
                key={dimension}
                label={dimensions(dimension)}
                min={0}
                max={100}
                value={draft.rubric[dimension]}
                onChange={(next) => set({ rubric: { ...draft.rubric, [dimension]: next } })}
              />
            ))}
          </div>
        </FieldGroup>
      </SettingsSection>

      <SaveBar changed={changed} pending={save.isPending} problem={tried && blocked} />
    </form>
  );
}
