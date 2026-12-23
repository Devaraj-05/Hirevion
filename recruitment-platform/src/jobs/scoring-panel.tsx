"use client";

import {
  Button,
  Input,
  Label,
  NativeSelect,
  Sheet,
  SheetContent,
  Skeleton,
  toast,
} from "@hirevion/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { type FormEvent, useId, useState } from "react";
import { useAdminProblem } from "@/admin/problems";
import { QueryFailed } from "@/data/query-failed";
import {
  getScreeningConfig,
  getScreeningDefaults,
  resetScreeningConfig,
  type ScreeningConfig,
  saveScreeningConfig,
  saveScreeningDefaults,
} from "@/screening/api";
import { keys } from "@/screening/keys";

/** The scoring categories (C8-39), in the order the score is explained. */
const CATEGORIES = [
  "must_have",
  "experience",
  "responsibilities",
  "projects",
  "education",
  "preferred",
] as const;
/** The match categories that start at a score; below them all is Limited. */
const THRESHOLDS = ["strong", "good", "partial"] as const;
const CREDITS = [
  "professional",
  "internship",
  "project",
  "mentioned",
  "related",
  "implies",
  "partial",
  "below_minimum",
  "stale",
] as const;
const POLICIES = ["not_eligible", "review", "flag"] as const;
type Policy = (typeof POLICIES)[number];

const policyOf = (config: ScreeningConfig): Policy =>
  (POLICIES as readonly string[]).includes(config.policies.gate_skills ?? "")
    ? (config.policies.gate_skills as Policy)
    : "not_eligible";

/**
 * How a job's matches are scored (scheme 2, C8-39, C8-40): the weight of each category, the
 * scores the match categories start at, what a gate skill not shown does, and whether the AI
 * screens blind; whether these are the job's own or inherited. `canEdit` is `jobs.create`,
 * which edits them in a sheet or goes back to the organisation's default; the API checks it
 * again. Without a job these are the organisation's defaults (Settings > Resume ranking), where
 * blind screening is turned on and off; a job only shows it.
 */
export function ScoringPanel({ jobId, canEdit }: { jobId: string | null; canEdit: boolean }) {
  const t = useTranslations("jobs.scoring");
  const headingId = useId();
  const weightsId = useId();
  const thresholdsId = useId();
  const [editing, setEditing] = useState(false);
  const config = useQuery({
    queryKey: keys.config(jobId),
    queryFn: () => (jobId ? getScreeningConfig(jobId) : getScreeningDefaults()),
  });
  const data = config.data;

  return (
    <section aria-labelledby={headingId} className="grid gap-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="grid gap-0.5">
          <h2 id={headingId} className="font-semibold text-[0.9375rem]">
            {t("title")}
          </h2>
          <p className="text-muted-foreground text-xs">{t(jobId ? "lead" : "leadDefaults")}</p>
        </div>
        {canEdit && data ? (
          <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>
            {t("edit")}
          </Button>
        ) : null}
      </div>
      {config.isPending ? (
        <Skeleton className="h-32 w-full" />
      ) : config.isError ? (
        <QueryFailed onRetry={() => void config.refetch()} />
      ) : data ? (
        <div className="surface-card divide-y divide-separator text-sm">
          <p className="px-5 py-3 text-muted-foreground text-xs">{t(`source.${data.source}`)}</p>
          <div className="grid gap-2 px-5 py-4">
            <h3 id={weightsId} className="text-muted-foreground text-xs">
              {t("weights")}
            </h3>
            <ul aria-labelledby={weightsId} className="grid gap-x-8 gap-y-1.5 sm:grid-cols-2">
              {CATEGORIES.map((name) => (
                <li key={name} className="flex items-baseline justify-between gap-3">
                  <span>{t(`categories.${name}`)}</span>
                  <span className="font-medium tabular-nums">
                    {t("weight", { weight: data.weights[name] ?? 0 })}
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div className="grid gap-2 px-5 py-4">
            <h3 id={thresholdsId} className="text-muted-foreground text-xs">
              {t("thresholds")}
            </h3>
            <ul aria-labelledby={thresholdsId} className="flex flex-wrap gap-x-5 gap-y-1">
              {THRESHOLDS.map((name) => (
                <li key={name} className="tabular-nums">
                  {t("threshold", {
                    category: t(`categoryNames.${name}`),
                    score: data.thresholds[name] ?? 0,
                  })}
                </li>
              ))}
              <li className="tabular-nums">
                {t("coverage", { share: Math.round((data.thresholds.coverage ?? 0) * 100) })}
              </li>
            </ul>
          </div>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 px-5 py-3">
            <span className="text-muted-foreground">{t("gatePolicy")}</span>
            <span className="font-medium">{t(`policy.${policyOf(data)}`)}</span>
          </div>
          {jobId ? (
            <p className="px-5 py-3">{data.blind ? t("blind.on") : t("blind.off")}</p>
          ) : null}
        </div>
      ) : null}
      {editing && data ? (
        <ScoringSheet jobId={jobId} config={data} onClose={() => setEditing(false)} />
      ) : null}
    </section>
  );
}

/** A whole number from `low` to `high`, or a number in that range when `whole` is false. */
function valid(text: string, low: number, high: number, whole = true): boolean {
  if (text.trim() === "") return false;
  const value = Number(text);
  return (
    Number.isFinite(value) && value >= low && value <= high && (!whole || Number.isInteger(value))
  );
}

/** Edits the job's scoring; its first save gives the job settings of its own. */
function ScoringSheet({
  jobId,
  config,
  onClose,
}: {
  jobId: string | null;
  config: ScreeningConfig;
  onClose: () => void;
}) {
  const t = useTranslations("jobs.scoring");
  const form = useTranslations("jobs.form");
  const problems = useAdminProblem();
  const queryClient = useQueryClient();
  const id = useId();
  const [weights, setWeights] = useState<Record<string, string>>(() =>
    Object.fromEntries(CATEGORIES.map((name) => [name, String(config.weights[name] ?? 0)])),
  );
  const [thresholds, setThresholds] = useState<Record<string, string>>(() =>
    Object.fromEntries(THRESHOLDS.map((name) => [name, String(config.thresholds[name] ?? 0)])),
  );
  const [coverage, setCoverage] = useState(() =>
    String(Math.round((config.thresholds.coverage ?? 0) * 100)),
  );
  const [credits, setCredits] = useState<Record<string, string>>(() =>
    Object.fromEntries(CREDITS.map((name) => [name, String(config.credits[name] ?? 0)])),
  );
  const [policy, setPolicy] = useState<Policy>(policyOf(config));

  const total = CATEGORIES.reduce((sum, name) => sum + (Number(weights[name]) || 0), 0);
  const numbers =
    CATEGORIES.every((name) => valid(weights[name] ?? "", 0, 100)) &&
    THRESHOLDS.every((name) => valid(thresholds[name] ?? "", 0, 100)) &&
    valid(coverage, 0, 100) &&
    CREDITS.every((name) => valid(credits[name] ?? "", 0, 1, false));

  const settle = (saved: ScreeningConfig, message: string) => {
    queryClient.setQueryData(keys.config(jobId), saved);
    toast.success(message, {});
    onClose();
  };
  const save = useMutation({
    mutationFn: () => {
      const body = {
        weights: Object.fromEntries(CATEGORIES.map((name) => [name, Number(weights[name])])),
        credits: Object.fromEntries(CREDITS.map((name) => [name, Number(credits[name])])),
        thresholds: {
          ...Object.fromEntries(THRESHOLDS.map((name) => [name, Number(thresholds[name])])),
          coverage: Number(coverage) / 100,
        },
        policies: { gate_skills: policy },
      };
      return jobId ? saveScreeningConfig(jobId, body) : saveScreeningDefaults(body);
    },
    onSuccess: (saved) => settle(saved, t("sheet.saved")),
    onError: problems.show,
  });
  const reset = useMutation({
    mutationFn: () => resetScreeningConfig(jobId ?? ""),
    onSuccess: (saved) => settle(saved, t("sheet.resetDone")),
    onError: problems.show,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (total === 100 && numbers) save.mutate();
  }

  return (
    <Sheet open onOpenChange={(open) => (open ? undefined : onClose())}>
      <SheetContent
        title={t("sheet.title")}
        closeLabel={t("sheet.close")}
        className="w-[min(36rem,100vw)]"
      >
        <form method="post" noValidate onSubmit={submit} className="grid gap-6 text-sm">
          <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0">
            <legend className="mb-2 font-semibold text-[0.9375rem]">{t("weights")}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {CATEGORIES.map((name) => (
                <div key={name} className="grid content-start gap-1.5">
                  <Label htmlFor={`${id}-weight-${name}`}>{t(`categories.${name}`)}</Label>
                  <Input
                    id={`${id}-weight-${name}`}
                    aria-label={t("sheet.weight", { category: t(`categories.${name}`) })}
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={100}
                    step={1}
                    className="tabular-nums"
                    value={weights[name] ?? ""}
                    onChange={(event) =>
                      setWeights((previous) => ({ ...previous, [name]: event.target.value }))
                    }
                  />
                </div>
              ))}
            </div>
            <p aria-live="polite" className="flex flex-wrap gap-x-2 text-xs">
              <span
                className={total === 100 ? "text-muted-foreground tabular-nums" : "tabular-nums"}
              >
                {t("sheet.total", { total })}
              </span>
              {total === 100 ? null : <span className="text-danger">{t("sheet.totalWrong")}</span>}
            </p>
          </fieldset>

          <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0">
            <legend className="mb-2 font-semibold text-[0.9375rem]">{t("thresholds")}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {THRESHOLDS.map((name) => (
                <div key={name} className="grid content-start gap-1.5">
                  <Label htmlFor={`${id}-threshold-${name}`}>
                    {t("sheet.threshold", { category: t(`categoryNames.${name}`) })}
                  </Label>
                  <Input
                    id={`${id}-threshold-${name}`}
                    type="number"
                    inputMode="numeric"
                    min={0}
                    max={100}
                    step={1}
                    className="tabular-nums"
                    value={thresholds[name] ?? ""}
                    onChange={(event) =>
                      setThresholds((previous) => ({ ...previous, [name]: event.target.value }))
                    }
                  />
                </div>
              ))}
              <div className="grid content-start gap-1.5">
                <Label htmlFor={`${id}-coverage`}>{t("sheet.coverage")}</Label>
                <Input
                  id={`${id}-coverage`}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={100}
                  step={1}
                  className="tabular-nums"
                  aria-describedby={`${id}-coverage-hint`}
                  value={coverage}
                  onChange={(event) => setCoverage(event.target.value)}
                />
                <p id={`${id}-coverage-hint`} className="text-muted-foreground text-xs">
                  {t("sheet.coverageHint")}
                </p>
              </div>
            </div>
          </fieldset>

          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-policy`}>{t("gatePolicy")}</Label>
            <NativeSelect
              id={`${id}-policy`}
              value={policy}
              onChange={(event) => setPolicy(event.target.value as Policy)}
              options={POLICIES.map((name) => ({ value: name, label: t(`policy.${name}`) }))}
            />
          </div>

          <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0">
            <legend className="mb-1 font-semibold text-[0.9375rem]">{t("sheet.credits")}</legend>
            <p className="text-muted-foreground text-xs">{t("sheet.creditsLead")}</p>
            <div className="grid gap-3 sm:grid-cols-2">
              {CREDITS.map((name) => (
                <div key={name} className="grid content-start gap-1.5">
                  <Label htmlFor={`${id}-credit-${name}`}>{t(`sheet.creditNames.${name}`)}</Label>
                  <Input
                    id={`${id}-credit-${name}`}
                    type="number"
                    inputMode="decimal"
                    min={0}
                    max={1}
                    step={0.05}
                    className="tabular-nums"
                    value={credits[name] ?? ""}
                    onChange={(event) =>
                      setCredits((previous) => ({ ...previous, [name]: event.target.value }))
                    }
                  />
                </div>
              ))}
            </div>
          </fieldset>

          {numbers ? null : (
            <p role="alert" className="text-danger text-xs">
              {t("sheet.invalidNumber")}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2">
            {jobId && config.source === "job" ? (
              <Button
                type="button"
                variant="ghost"
                disabled={reset.isPending || save.isPending}
                onClick={() => reset.mutate()}
              >
                {t("sheet.reset")}
              </Button>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                {form("cancel")}
              </Button>
              <Button
                type="submit"
                disabled={total !== 100 || !numbers || save.isPending || reset.isPending}
              >
                {t("sheet.save")}
              </Button>
            </div>
          </div>
        </form>
      </SheetContent>
    </Sheet>
  );
}
