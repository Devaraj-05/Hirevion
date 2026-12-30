"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Checkbox, Input, Label, NativeSelect, toast } from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import {
  fairnessKeys,
  getProtectedSettings,
  type ProtectedSettings,
  type QuestionKey,
  saveProtectedSettings,
} from "@/fairness/api";
import { CheckboxSet, NumberField, SwitchField } from "./fields";
import { SaveBar } from "./save-bar";
import { SettingsPage } from "./settings-page";
import { SettingsSection } from "./settings-section";

const GROUP = { low: 5, high: 100 };
const DAYS = { low: 30, high: 3650 };

/** Settings > Fairness details (audit Q95; ADR-0143): whether candidates are asked, of their own
 * free will, for details the law protects. Off until an admin confirms that legal advice was
 * taken; nobody can ever read a person's answers. */
export function ProtectedDetailsSettings() {
  const t = useTranslations("settings.protectedDetails");
  const settings = useQuery({ queryKey: fairnessKeys.settings, queryFn: getProtectedSettings });
  return (
    <SettingsPage intro={t("lead")} query={settings}>
      {(value) => <Form settings={value} />}
    </SettingsPage>
  );
}

function Form({ settings }: { settings: ProtectedSettings }) {
  const t = useTranslations("settings.protectedDetails");
  const questionNames = useTranslations("fairness.questions");
  const format = useFormatter();
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const queryClient = useQueryClient();
  const id = useId();
  const [saved, setSaved] = useState(settings);
  const [enabled, setEnabled] = useState(settings.enabled);
  const [country, setCountry] = useState(settings.country);
  const [questions, setQuestions] = useState<QuestionKey[]>(settings.questions);
  const [least, setLeast] = useState(String(settings.least_group));
  const [days, setDays] = useState(String(settings.keep_days));
  const [advice, setAdvice] = useState(false);
  const [note, setNote] = useState("");
  const [tried, setTried] = useState(false);

  const possible = saved.countries.find((one) => one.country === country)?.questions ?? [];
  const adviceNeeded = enabled && (saved.advice_confirmed_at === null || country !== saved.country);
  const outside = (value: string, { low, high }: typeof GROUP) =>
    !/^\d+$/.test(value.trim()) || Number(value) < low || Number(value) > high;
  const wrong = {
    questions: enabled && questions.length === 0,
    least: outside(least, GROUP),
    days: outside(days, DAYS),
    advice: adviceNeeded && !advice,
  };
  const changed =
    enabled !== saved.enabled ||
    country !== saved.country ||
    questions.join() !== saved.questions.join() ||
    least.trim() !== String(saved.least_group) ||
    days.trim() !== String(saved.keep_days) ||
    advice;
  const save = useMutation({
    mutationFn: () =>
      withStepUp(() =>
        saveProtectedSettings({
          enabled,
          country,
          questions,
          least_group: Number(least),
          keep_days: Number(days),
          advice_taken: advice,
          advice_note: advice && note.trim() ? note.trim() : null,
        }),
      ),
    onSuccess: (now) => {
      queryClient.setQueryData(fairnessKeys.settings, now);
      setSaved(now);
      setQuestions(now.questions);
      setAdvice(false);
      setNote("");
      setTried(false);
      toast.success(t("saved"), {});
    },
    onError: (error) => {
      if (isApiProblem(error) && error.code === "protected-details-key-missing") {
        toast.error(t("noKey"), {});
      } else problems.show(error);
    },
  });
  return (
    <form
      method="post"
      noValidate
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (changed && !Object.values(wrong).some(Boolean)) save.mutate();
      }}
    >
      {saved.ready ? null : (
        <p role="alert" className="rounded-lg bg-warning-subtle p-3 text-sm text-warning">
          {t("noKey")}
        </p>
      )}
      <SettingsSection title={t("askTitle")} hint={t("askHint")}>
        <SwitchField
          label={t("enabled")}
          hint={t("enabledHint")}
          checked={enabled}
          disabled={!saved.ready && !enabled}
          onChange={setEnabled}
        />
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-country`}>{t("country")}</Label>
          <NativeSelect
            id={`${id}-country`}
            value={country}
            className="max-w-xs"
            onChange={(event) => {
              const next = saved.countries.find((one) => one.country === event.target.value);
              if (!next) return;
              setCountry(next.country);
              setQuestions(questions.filter((one) => next.questions.includes(one)));
              setAdvice(false);
            }}
            options={saved.countries.map((one) => ({
              value: one.country,
              label: t(`countries.${one.country}`),
            }))}
          />
        </div>
        <CheckboxSet
          legend={t("questions")}
          options={possible.map((question) => ({
            value: question,
            label: questionNames(question),
          }))}
          value={questions}
          onChange={setQuestions}
          hint={t("questionsHint")}
          error={tried && wrong.questions ? t("questionsMissing") : undefined}
        />
      </SettingsSection>
      <SettingsSection title={t("adviceTitle")} hint={t("adviceHint")}>
        {saved.advice_confirmed_at ? (
          <p className="text-sm">
            {t("adviceGiven", {
              name: saved.advice_confirmed_by ?? t("someone"),
              date: format.dateTime(new Date(saved.advice_confirmed_at), { dateStyle: "long" }),
              country: t(`countries.${saved.country}`),
            })}
            {saved.advice_note ? (
              <span className="block text-muted-foreground">{saved.advice_note}</span>
            ) : null}
          </p>
        ) : null}
        {adviceNeeded || advice ? (
          <>
            <div className="grid gap-1.5">
              <div className="flex items-start gap-2">
                <Checkbox
                  id={`${id}-advice`}
                  checked={advice}
                  aria-invalid={tried && wrong.advice ? true : undefined}
                  aria-describedby={tried && wrong.advice ? `${id}-advice-error` : undefined}
                  onCheckedChange={(checked) => setAdvice(checked === true)}
                />
                <Label htmlFor={`${id}-advice`} className="max-w-[65ch] font-normal leading-snug">
                  {t("adviceConfirm", { country: t(`countries.${country}`) })}
                </Label>
              </div>
              {tried && wrong.advice ? (
                <p id={`${id}-advice-error`} className="text-danger text-xs">
                  {t("adviceMissing")}
                </p>
              ) : null}
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor={`${id}-note`}>{t("adviceNote")}</Label>
              <Input
                id={`${id}-note`}
                value={note}
                maxLength={1000}
                className="max-w-lg"
                onChange={(event) => setNote(event.target.value)}
              />
            </div>
          </>
        ) : null}
      </SettingsSection>
      <SettingsSection title={t("rulesTitle")}>
        <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2">
          <NumberField
            label={t("least")}
            hint={t("leastHint")}
            min={GROUP.low}
            max={GROUP.high}
            value={least}
            error={wrong.least ? t("range", GROUP) : undefined}
            onChange={setLeast}
          />
          <NumberField
            label={t("days")}
            hint={t("daysHint")}
            min={DAYS.low}
            max={DAYS.high}
            value={days}
            error={wrong.days ? t("range", DAYS) : undefined}
            onChange={setDays}
          />
        </div>
        {saved.enabled ? (
          <Link
            href="/analytics#group-figures"
            className="w-fit text-accent text-sm hover:underline"
          >
            {t("figures")}
          </Link>
        ) : null}
      </SettingsSection>
      <SaveBar
        changed={changed}
        pending={save.isPending}
        problem={tried && Object.values(wrong).some(Boolean)}
      />
    </form>
  );
}
