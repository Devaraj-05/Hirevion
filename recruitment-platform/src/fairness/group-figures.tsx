"use client";

import { isApiProblem } from "@hirevion/api-client";
import { Badge, Button, Label, NativeSelect, TableScroll } from "@hirevion/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import Link from "next/link";
import { useFormatter, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { saveBlob } from "@/admin/audit/api";
import { useAdminProblem } from "@/admin/problems";
import { useStepUp } from "@/admin/step-up";
import { QueryFailed } from "@/data/query-failed";
import {
  exportAuditFigures,
  type FairnessGroup,
  type FairnessQuestion,
  type FairnessStep,
  type GroupFigures as Figures,
  fairnessKeys,
  getGroupFigures,
  getProtectedSettings,
} from "./api";

const YEARS = 4;

/**
 * Whether hiring treats groups alike (audit Q95; ADR-0143), for organisation admins: selection
 * rates and impact ratios at each step by what candidates chose to say of themselves. Only groups;
 * whatever is about too few people, or would give a small group away, is hidden and says so.
 */
export function GroupFigures({ thisYear }: { thisYear: number }) {
  const t = useTranslations("fairness");
  const id = useId();
  const [year, setYear] = useState(thisYear);
  const problems = useAdminProblem();
  const withStepUp = useStepUp();
  const settings = useQuery({ queryKey: fairnessKeys.settings, queryFn: getProtectedSettings });
  const on = settings.data?.enabled === true;
  const figures = useQuery({
    queryKey: fairnessKeys.figures(year),
    queryFn: () => getGroupFigures(year),
    enabled: on,
    // Each look is written in the audit log.
    refetchOnWindowFocus: false,
    staleTime: 300_000,
    retry: (count, error) => count < 2 && !isApiProblem(error),
  });
  const download = useMutation({
    mutationFn: () => withStepUp(() => exportAuditFigures(year)),
    onSuccess: (file) => saveBlob(file, `bias-audit-figures-${year}.csv`),
    onError: problems.show,
  });
  if (settings.isError) return null;
  return (
    <section
      id="group-figures"
      aria-labelledby={`${id}-title`}
      className="grid gap-4 rounded-lg border border-border bg-surface p-4 text-sm shadow-sm"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="grid gap-1">
          <h2 id={`${id}-title`} className="font-semibold text-sm">
            {t("title")}
          </h2>
          <p className="max-w-[75ch] text-muted-foreground">{t("lead")}</p>
        </div>
        {on ? (
          <div className="flex flex-wrap items-end gap-2">
            <div className="grid gap-1">
              <Label htmlFor={`${id}-year`}>{t("year")}</Label>
              <NativeSelect
                id={`${id}-year`}
                value={String(year)}
                onChange={(event) => setYear(Number(event.target.value))}
                options={Array.from({ length: YEARS }, (_, back) => ({
                  value: String(thisYear - back),
                  label: String(thisYear - back),
                }))}
              />
            </div>
            <Button
              variant="secondary"
              disabled={download.isPending || !figures.data?.as_of}
              onClick={() => download.mutate()}
            >
              <Download className="size-4" aria-hidden />
              {t("export")}
            </Button>
          </div>
        ) : null}
      </div>
      {settings.isPending ? (
        <p role="status" className="text-muted-foreground">
          {t("loading")}
        </p>
      ) : !on ? (
        <p>
          {t("off")}{" "}
          <Link
            href="/settings/protected-details"
            className="text-accent underline underline-offset-4"
          >
            {t("offLink")}
          </Link>
        </p>
      ) : figures.isError ? (
        <QueryFailed onRetry={() => void figures.refetch()} />
      ) : !figures.data ? (
        <p role="status" className="text-muted-foreground">
          {t("loading")}
        </p>
      ) : (
        <GroupFiguresView data={figures.data} />
      )}
    </section>
  );
}

export function GroupFiguresView({ data }: { data: Figures }) {
  const t = useTranslations("fairness");
  const format = useFormatter();
  if (data.as_of === null) {
    return <p>{t("tooFew", { least: data.least_group })}</p>;
  }
  return (
    <div className="grid gap-6">
      <p>
        {t("standAt", {
          date: format.dateTime(new Date(`${data.as_of}T12:00:00Z`), {
            dateStyle: "long",
            timeZone: "UTC",
          }),
          people: data.people,
        })}{" "}
        {data.answered === null ? t("answeredHidden") : t("answered", { count: data.answered })}
      </p>
      {data.questions.map((question) => (
        <Question key={question.question} question={question} least={data.least_group} />
      ))}
      <details>
        <summary className="cursor-pointer font-medium">{t("how")}</summary>
        <div className="mt-2 grid max-w-[75ch] gap-2 text-muted-foreground">
          <p>{t("howRates")}</p>
          <p>{t("howHidden", { least: data.least_group })}</p>
          <p>{t("howAudit")}</p>
        </div>
      </details>
    </div>
  );
}

function useGroupName() {
  const t = useTranslations("fairness.groups");
  return (question: string, group: string): string => {
    const one = (kind: string, name: string) => {
      const key = `${kind}.${name}` as "sex.female";
      return t.has(key) ? t(key) : name;
    };
    if (question !== "sex_and_race") return one(question, group);
    const [sex = "", race = ""] = group.split("+");
    return `${one("race_ethnicity", race)}, ${one("sex", sex)}`;
  };
}

function Question({ question, least }: { question: FairnessQuestion; least: number }) {
  const t = useTranslations("fairness");
  const id = useId();
  return (
    <section aria-labelledby={id} className="grid gap-4 border-separator border-t pt-5">
      <h3 id={id} className="font-semibold text-[0.9375rem]">
        {t(`questions.${question.question}` as "questions.sex")}
      </h3>
      <div className="grid gap-5">
        {question.steps
          .filter((step) => step.people > 0)
          .map((step) => (
            <Step key={step.step} step={step} question={question.question} least={least} />
          ))}
      </div>
      <Gaps question={question} />
    </section>
  );
}

function Step({ step, question, least }: { step: FairnessStep; question: string; least: number }) {
  const t = useTranslations("fairness");
  const format = useFormatter();
  const nameOf = useGroupName();
  const percent = (value: number) =>
    format.number(value, { style: "percent", maximumFractionDigits: 1 });
  const two = (value: number) => format.number(value, { maximumFractionDigits: 2 });
  // A group nobody in is left out of the long table of sex and race together.
  const groups = step.groups.filter((group) => question !== "sex_and_race" || group.people !== 0);
  const rate = (group: FairnessGroup) => {
    if (group.rate === null) return t("hidden");
    const text = percent(group.rate);
    return group.shown === "at_most"
      ? t("atMost", { value: text })
      : group.shown === "at_least"
        ? t("atLeast", { value: text })
        : text;
  };
  return (
    <div className="grid gap-1.5">
      <TableScroll label={t(`steps.${step.step}`)}>
        <table className="w-full text-left">
          <caption className="pb-1.5 text-left font-medium">
            {t(`steps.${step.step}`)}{" "}
            <span className="font-normal text-muted-foreground">
              {t("stepPeople", { people: step.people, went: step.went_on })}
              {step.median === null ? null : ` ${t("median", { value: two(step.median) })}`}
            </span>
          </caption>
          <thead>
            <tr className="border-separator border-b text-muted-foreground text-xs">
              <th scope="col" className="py-2 pr-4 font-medium">
                {t("columns.group")}
              </th>
              <th scope="col" className="py-2 pr-4 text-right font-medium">
                {t("columns.people")}
              </th>
              <th scope="col" className="py-2 pr-4 text-right font-medium">
                {t("columns.rate")}
              </th>
              <th scope="col" className="py-2 pr-4 text-right font-medium">
                {t("columns.ratio")}
              </th>
              <th scope="col" className="py-2 font-medium">
                {t("columns.finding")}
              </th>
            </tr>
          </thead>
          <tbody>
            {groups.map((group) => (
              <tr key={group.group} className="border-separator border-b last:border-b-0">
                <th scope="row" className="py-2 pr-4 font-normal">
                  {nameOf(question, group.group)}
                </th>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {group.people === null ? t("under", { least }) : format.number(group.people)}
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {rate(group)}
                  {group.low !== null && group.high !== null ? (
                    <span className="block text-muted-foreground text-xs">
                      {t("range", { low: percent(group.low), high: percent(group.high) })}
                    </span>
                  ) : null}
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {group.impact_ratio === null
                    ? null
                    : group.ratio_exact
                      ? two(group.impact_ratio)
                      : t("atMost", { value: two(group.impact_ratio) })}
                </td>
                <td className="py-2">
                  {group.flagged ? (
                    <Badge tone="warning">{t("lookInto")}</Badge>
                  ) : group.flagged === false ? (
                    <span className="text-muted-foreground">{t("within")}</span>
                  ) : (
                    <span className="text-muted-foreground">{t("cantTell")}</span>
                  )}
                  {group.p_value !== null ? (
                    <span className="block text-muted-foreground text-xs">
                      {group.p_value < 0.05
                        ? t("notChance", { p: pValue(group.p_value, format) })
                        : t("maybeChance", { p: pValue(group.p_value, format) })}
                    </span>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
      <p className="text-muted-foreground text-xs">
        {step.unknown === null
          ? t("unknownHidden", { least })
          : t("unknown", { count: step.unknown })}
      </p>
    </div>
  );
}

function pValue(p: number, format: ReturnType<typeof useFormatter>): string {
  return p < 0.001 ? "< 0.001" : format.number(p, { maximumFractionDigits: 3 });
}

function Gaps({ question }: { question: FairnessQuestion }) {
  const t = useTranslations("fairness");
  const format = useFormatter();
  const nameOf = useGroupName();
  const signed = (value: number) =>
    format.number(value, { maximumFractionDigits: 1, signDisplay: "exceptZero" });
  const kinds = (["resume_score", "interview_score"] as const).filter(
    (kind) => (question.gaps[kind] ?? []).length > 0,
  );
  if (kinds.length === 0) return null;
  return (
    <div className="grid gap-3">
      {kinds.map((kind) => (
        <div key={kind} className="grid gap-1">
          <h4 className="font-medium">{t(`gaps.${kind}`)}</h4>
          <ul className="grid gap-1">
            {(question.gaps[kind] ?? []).map((gap) => (
              <li key={gap.group}>
                {t("gaps.line", {
                  group: nameOf(question.question, gap.group),
                  average: format.number(gap.average, { maximumFractionDigits: 1 }),
                  difference: signed(gap.difference),
                  low: signed(gap.low),
                  high: signed(gap.high),
                })}{" "}
                <span className="text-muted-foreground">
                  {gap.low <= 0 && gap.high >= 0 ? t("gaps.maybeNone") : t("gaps.real")}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
